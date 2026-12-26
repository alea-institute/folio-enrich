"""TripleEnrichmentStage — cross-links existing triples to FOLIO entities.

Runs post-parallel after LLMProperty. Enriches triples produced by
EarlyTripleStage with links to Individuals, Concepts (Annotations),
and Properties. Also writes backward-compatible metadata["spo_triples"].
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone

from app.models.annotation import (
    Individual,
    PropertyAnnotation,
    Span,
    SPOTriple,
    TripleLink,
)
from app.models.job import Job
from app.pipeline.stages.base import PipelineStage
from app.services.matching.phrase import contains_phrase

_WORD = re.compile(r"\w+")
_BUCKET_CHARS = 256


class _SpanIndex:
    """Finds the items whose spans overlap a query span, in their input order."""

    def __init__(self, items: Iterable) -> None:
        self._items = list(items)
        self._buckets: dict[int, list[int]] = defaultdict(list)
        for i, item in enumerate(self._items):
            for bucket in self._range(item.span):
                self._buckets[bucket].append(i)

    @staticmethod
    def _range(span: Span) -> range:
        return range(span.start // _BUCKET_CHARS, span.end // _BUCKET_CHARS + 1)

    def overlapping(self, span: Span) -> list:
        near = {i for bucket in self._range(span) for i in self._buckets.get(bucket, ())}
        return [
            item for item in (self._items[i] for i in sorted(near))
            if item.span.start < span.end and span.start < item.span.end
        ]


class _MentionIndex:
    """Finds the individuals whose mention appears in a phrase as whole words."""

    def __init__(self, individuals: list[Individual]) -> None:
        self._mentions = [(ind, ind.mention_text.strip().lower()) for ind in individuals]
        self._by_first_word: dict[str, list[int]] = defaultdict(list)
        for i, (_, mention) in enumerate(self._mentions):
            if word := _WORD.search(mention):
                self._by_first_word[word[0]].append(i)

    def named_in(self, phrase: str) -> list[Individual]:
        text = phrase.lower()
        near = {i for word in set(_WORD.findall(text)) for i in self._by_first_word.get(word, ())}
        return [
            ind for ind, mention in (self._mentions[i] for i in sorted(near))
            if contains_phrase(text, mention)
        ]


class _PropertyWordings:
    """The properties a predicate names in words. The same few wordings recur throughout a document."""

    def __init__(self, properties: list[PropertyAnnotation]) -> None:
        self._first: dict[tuple[str, str], PropertyAnnotation] = {}
        for prop in properties:
            wording = prop.property_text.lower()
            self._first.setdefault((wording, prop.folio_iri or prop.folio_label or wording), prop)
        self._found: dict[str, list[PropertyAnnotation]] = {}

    def named_in(self, predicate: str) -> list[PropertyAnnotation]:
        """Each property whose wording occurs in *predicate*: its first mention, once."""
        if predicate not in self._found:
            first: dict[str, PropertyAnnotation] = {}
            for (wording, key), prop in self._first.items():
                if contains_phrase(predicate, wording):
                    first.setdefault(key, prop)
            self._found[predicate] = list(first.values())
        return self._found[predicate]


class TripleEnrichmentStage(PipelineStage):
    @property
    def name(self) -> str:
        return "triple_enrichment"

    async def execute(self, job: Job) -> Job:
        if not job.result.triples:
            return job

        mentions = _MentionIndex(job.result.individuals)
        concepts = _SpanIndex(
            ann for ann in job.result.annotations if ann.state != "rejected" and ann.concepts
        )
        properties = _SpanIndex(job.result.properties)
        wordings = _PropertyWordings(job.result.properties)

        for triple in job.result.triples:
            self._link_individuals(triple, mentions)
            self._link_concepts(triple, concepts)
            self._link_properties(triple, properties, wordings)

        # Backward-compatible metadata
        job.result.metadata["spo_triples"] = []
        for t in job.result.triples:
            triple_dict = {
                "subject": t.subject,
                "predicate": t.predicate,
                "object": t.object,
                "sentence": t.sentence,
                "voice": t.voice,
                "normalized": t.normalized,
                "subject_iri": "",
                "object_iri": "",
            }
            # Pull first concept link IRI if available
            for link in t.subject_links:
                if link.entity_type == "concept" and link.folio_iri:
                    triple_dict["subject_iri"] = link.folio_iri
                    break
            for link in t.object_links:
                if link.entity_type == "concept" and link.folio_iri:
                    triple_dict["object_iri"] = link.folio_iri
                    break
            # Individual enrichments
            for link in t.subject_links:
                if link.entity_type == "individual":
                    triple_dict["subject_individual"] = {
                        "id": link.entity_id,
                        "folio_label": link.folio_label,
                    }
                    break
            for link in t.object_links:
                if link.entity_type == "individual":
                    triple_dict["object_individual"] = {
                        "id": link.entity_id,
                        "folio_label": link.folio_label,
                    }
                    break
            # Property enrichments
            for link in t.predicate_links:
                if link.entity_type == "property":
                    triple_dict["predicate_property"] = {
                        "id": link.entity_id,
                        "folio_iri": link.folio_iri,
                        "folio_label": link.folio_label,
                    }
                    break
            job.result.metadata["spo_triples"].append(triple_dict)

        linked_count = sum(
            1 for t in job.result.triples
            if t.subject_links or t.object_links or t.predicate_links
        )

        log = job.result.metadata.setdefault("activity_log", [])
        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"Enriched {len(job.result.triples)} triples ({linked_count} FOLIO-linked)",
        })

        return job

    @staticmethod
    def _link_individuals(triple: SPOTriple, mentions: _MentionIndex) -> None:
        """Link the individuals that the subject or object names."""
        for phrase, links in (
            (triple.subject, triple.subject_links),
            (triple.object, triple.object_links),
        ):
            links.extend(
                TripleLink(
                    entity_type="individual",
                    entity_id=ind.id,
                    folio_label=ind.name,
                    confidence=0.8,
                )
                for ind in mentions.named_in(phrase)
            )

    @staticmethod
    def _link_concepts(triple: SPOTriple, concepts: _SpanIndex) -> None:
        """Link the concept annotations that overlap the subject or object."""
        if not triple.subject_span or not triple.object_span:
            return

        for span, links in (
            (triple.subject_span, triple.subject_links),
            (triple.object_span, triple.object_links),
        ):
            for ann in concepts.overlapping(span):
                concept = ann.concepts[0]
                links.append(TripleLink(
                    entity_type="concept",
                    entity_id=ann.id,
                    folio_iri=concept.folio_iri,
                    folio_label=concept.folio_label,
                    confidence=concept.confidence,
                ))

    @staticmethod
    def _link_properties(
        triple: SPOTriple, by_span: _SpanIndex, wordings: _PropertyWordings
    ) -> None:
        """Link the properties annotated on the verb itself.

        The predicate holds a lemma ("grant") while a property holds the text
        as written ("granted"), so the span decides. Without an annotation on
        the verb, fall back to the wording and link each property once, not
        once per mention elsewhere in the document.
        """
        matched = by_span.overlapping(triple.predicate_span) if triple.predicate_span else []
        if not matched:
            matched = wordings.named_in(triple.predicate.lower())
        triple.predicate_links.extend(
            TripleLink(
                entity_type="property",
                entity_id=prop.id,
                folio_iri=prop.folio_iri,
                folio_label=prop.folio_label,
                confidence=prop.confidence,
            )
            for prop in matched
        )


# Backward-compatible alias
DependencyStage = TripleEnrichmentStage
