"""Pass 3 — LLM-based individual extraction and class linking."""

from __future__ import annotations

import logging
from functools import partial
from uuid import uuid4

from app.models.annotation import (
    Annotation,
    Individual,
    IndividualClassLink,
    Span,
    StageEvent,
)
from app.models.document import TextChunk
from app.services.llm.base import LLMProvider
from app.services.llm.batch import (
    gather_bounded,
    result_rows,
    row_confidence,
    row_strings,
    row_text,
)
from app.services.llm.prompts.individual_extraction import (
    build_individual_extraction_prompt,
)
from app.services.matching.casefold import lower_same_length

logger = logging.getLogger(__name__)


class LLMIndividualIdentifier:
    """Uses LLM to extract individuals and link them to OWL class annotations."""

    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def identify_individuals(
        self,
        chunk: TextChunk,
        annotations: list[Annotation],
        existing_individuals: list[Individual],
        *,
        document_type: str = "",
    ) -> list[Individual]:
        """Extract individuals from a single chunk, or none if the request fails."""
        return await self.identify_batch(
            [chunk], annotations, existing_individuals, document_type=document_type
        )

    async def _request(
        self,
        chunk: TextChunk,
        annotations: list[Annotation],
        existing_individuals: list[Individual],
        *,
        document_type: str = "",
    ) -> list[Individual]:
        """Send one chunk to the LLM and read its reply."""
        # Build class annotation context for this chunk
        chunk_start = chunk.start_offset
        chunk_end = chunk.end_offset

        class_annotations = []
        for ann in annotations:
            # Include annotations whose spans overlap this chunk
            if ann.span.end > chunk_start and ann.span.start < chunk_end:
                if ann.concepts:
                    top = ann.concepts[0]
                    class_annotations.append({
                        "id": ann.id,
                        "label": top.folio_label or top.concept_text,
                        "span_text": ann.span.text,
                        "branch": top.branches[0] if top.branches else "",
                    })

        # Build existing individual context for this chunk
        existing_ind_context = []
        for ind in existing_individuals:
            if ind.span.end > chunk_start and ind.span.start < chunk_end:
                existing_ind_context.append({
                    "name": ind.name,
                    "type": ind.individual_type,
                    "source": ind.source,
                })

        prompt = build_individual_extraction_prompt(
            chunk.text, class_annotations, existing_ind_context,
            document_type=document_type,
        )

        result = await self.llm.structured(
            prompt,
            schema={
                "type": "object",
                "properties": {
                    "individuals": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "mention_text": {"type": "string"},
                                "individual_type": {"type": "string"},
                                "class_annotation_ids": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "class_labels": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "confidence": {"type": "number"},
                                "is_new": {"type": "boolean"},
                            },
                        },
                    }
                },
            },
        )

        new_individuals: list[Individual] = []
        ann_by_id = {a.id: a for a in annotations}

        for item in result_rows(result, "individuals"):
            is_new = item.get("is_new", True)

            if not is_new:
                # This is a class-linking update for an existing individual
                # We return a "link instruction" that the deduplicator merges
                self._apply_class_links(
                    existing_individuals,
                    item,
                    ann_by_id,
                    chunk_start,
                    chunk_end,
                )
                continue

            # New individual from LLM
            mention_text = row_text(item, "mention_text")
            if not mention_text:
                continue

            # Find span in chunk text, then offset to document coordinates
            pos = chunk.text.find(mention_text)
            if pos < 0:
                # Try case-insensitive
                pos = lower_same_length(chunk.text).find(lower_same_length(mention_text))
            if pos < 0:
                continue

            doc_start = chunk_start + pos
            doc_end = doc_start + len(mention_text)

            # Build class links
            class_links = self._build_class_links(item, ann_by_id)
            confidence = row_confidence(item)

            individual = Individual(
                id=str(uuid4()),
                name=row_text(item, "name") or mention_text.strip(),
                mention_text=mention_text,
                individual_type=row_text(item, "individual_type") or "named_entity",
                span=Span(start=doc_start, end=doc_end, text=mention_text),
                class_links=class_links,
                confidence=confidence,
                source="llm",
                lineage=[
                    StageEvent(
                        stage="individual_extraction",
                        action="created",
                        detail="llm: individual extraction",
                        confidence=confidence,
                    )
                ],
            )
            new_individuals.append(individual)

        return new_individuals

    def _build_class_links(
        self,
        item: dict,
        ann_by_id: dict[str, Annotation],
    ) -> list[IndividualClassLink]:
        """Build IndividualClassLink objects from LLM output."""
        links: list[IndividualClassLink] = []
        ann_ids = row_strings(item, "class_annotation_ids")
        labels = row_strings(item, "class_labels")
        confidence = row_confidence(item)

        # Link by annotation ID
        for ann_id in ann_ids:
            ann = ann_by_id.get(ann_id)
            if ann and ann.concepts:
                top = ann.concepts[0]
                links.append(
                    IndividualClassLink(
                        annotation_id=ann_id,
                        folio_iri=top.folio_iri,
                        folio_label=top.folio_label,
                        branch=top.branches[0] if top.branches else "",
                        relationship="instance_of",
                        confidence=confidence,
                    )
                )

        # Also add by label (for cases without matching annotation IDs)
        existing_labels = {l.folio_label for l in links}
        for label in labels:
            if label not in existing_labels:
                links.append(
                    IndividualClassLink(
                        folio_label=label,
                        relationship="instance_of",
                        confidence=confidence,
                    )
                )

        return links

    def _apply_class_links(
        self,
        existing_individuals: list[Individual],
        item: dict,
        ann_by_id: dict[str, Annotation],
        chunk_start: int,
        chunk_end: int,
    ) -> None:
        """Apply LLM class links to existing individuals in-place."""
        mention = row_text(item, "mention_text")
        name = row_text(item, "name") or mention

        # Find matching existing individual
        for ind in existing_individuals:
            if ind.span.end <= chunk_start or ind.span.start >= chunk_end:
                continue
            if ind.name.lower() == name.lower() or ind.mention_text.lower() == mention.lower():
                new_links = self._build_class_links(item, ann_by_id)
                existing_link_keys = {
                    (l.annotation_id, l.folio_label) for l in ind.class_links
                }
                for link in new_links:
                    if (link.annotation_id, link.folio_label) not in existing_link_keys:
                        ind.class_links.append(link)
                        ind.lineage.append(
                            StageEvent(
                                stage="individual_extraction",
                                action="linked",
                                detail=f"llm: linked to {link.folio_label}",
                                confidence=link.confidence,
                            )
                        )
                break

    async def identify_batch(
        self,
        chunks: list[TextChunk],
        annotations: list[Annotation],
        existing_individuals: list[Individual],
        *,
        document_type: str = "",
        errors: list[Exception] | None = None,
    ) -> list[Individual]:
        """Return the new individuals of every chunk. Each failed request joins *errors*."""
        results = await gather_bounded(
            partial(
                self._request, chunk, annotations, existing_individuals,
                document_type=document_type,
            )
            for chunk in chunks
        )
        all_new: list[Individual] = []
        for chunk, result in zip(chunks, results, strict=True):
            if isinstance(result, Exception):
                logger.error(
                    "LLM extraction of individuals failed for chunk %d",
                    chunk.chunk_index, exc_info=result,
                )
                if errors is not None:
                    errors.append(result)
            else:
                all_new.extend(result)
        return all_new
