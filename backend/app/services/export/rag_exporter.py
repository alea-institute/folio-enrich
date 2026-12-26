from __future__ import annotations

import json
from bisect import bisect_left, bisect_right
from collections.abc import Callable

from app.models.annotation import Span, SPOTriple
from app.models.document import TextChunk
from app.models.job import Job
from app.services.export.base import ExporterBase, review_fields, union_fields


class _ByPlace[T]:
    """Finds the items of a chunk without a look at every item of the document."""

    def __init__(self, items: list[T], span_of: Callable[[T], Span | None] = lambda item: item.span) -> None:
        self._items = items
        spans = [span_of(item) for item in items]
        self._placed = sorted((span.start, span.end, index) for index, span in enumerate(spans) if span is not None)
        self._starts = [start for start, _, _ in self._placed]
        self._unplaced = [index for index, span in enumerate(spans) if span is None]

    def inside(self, chunk: TextChunk, unplaced: Callable[[T], bool] = lambda item: False) -> list[T]:
        """The items in *chunk*, in the job's order. *unplaced* decides on one with no span."""
        first = bisect_left(self._starts, chunk.start_offset)
        last = bisect_right(self._starts, chunk.end_offset)
        found = [index for _, end, index in self._placed[first:last] if end <= chunk.end_offset]
        found += [index for index in self._unplaced if unplaced(self._items[index])]
        return [self._items[index] for index in sorted(found)]


def _triple_span(triple: SPOTriple) -> Span | None:
    """A triple's first known span. A passive with no stated agent has no subject span."""
    return triple.subject_span or triple.predicate_span or triple.object_span


class RAGExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "rag"

    @property
    def content_type(self) -> str:
        return "application/json"

    def export(self, job: Job) -> str:
        if job.result.canonical_text is None:
            return json.dumps([])

        annotations = _ByPlace(job.result.annotations)
        individuals = _ByPlace(job.result.individuals)
        properties = _ByPlace(job.result.properties)
        triples = _ByPlace(job.result.triples, _triple_span)

        chunks = []
        for chunk in job.result.canonical_text.chunks:
            # Find annotations within this chunk
            chunk_annotations = []
            for ann in annotations.inside(chunk):
                chunk_annotations.append({
                    "span_text": ann.span.text,
                    "span_start": ann.span.start,
                    "span_end": ann.span.end,
                    "concepts": [
                        {
                            "concept_text": c.concept_text,
                            **(union_fields(c) if job.result.ontology_id == "both" else {}),
                            "folio_iri": c.folio_iri,
                            "folio_label": c.folio_label,
                            "branch": c.branches[0] if c.branches else "",
                            "branches": c.branches,
                            "confidence": c.confidence,
                        }
                        for c in ann.concepts
                    ],
                    **review_fields(ann),
                })

            # Find individuals within this chunk
            chunk_individuals = []
            for ind in individuals.inside(chunk):
                chunk_individuals.append({
                    "name": ind.name,
                    "mention_text": ind.mention_text,
                    "individual_type": ind.individual_type,
                    "span_start": ind.span.start,
                    "span_end": ind.span.end,
                    "class_links": [
                        {
                            "folio_label": cl.folio_label,
                            "folio_iri": cl.folio_iri,
                        }
                        for cl in ind.class_links
                    ],
                    "confidence": ind.confidence,
                    "source": ind.source,
                })

            # Find properties within this chunk
            chunk_properties = []
            for prop in properties.inside(chunk):
                chunk_properties.append({
                    "property_text": prop.property_text,
                    "span_start": prop.span.start,
                    "span_end": prop.span.end,
                    "folio_iri": prop.folio_iri,
                    "folio_label": prop.folio_label,
                    "confidence": prop.confidence,
                    "source": prop.source,
                })

            # Find triples within this chunk
            chunk_triples = []
            for t in triples.inside(chunk, lambda t: bool(t.sentence) and t.sentence in chunk.text):
                chunk_triples.append({
                    "subject": t.subject,
                    "predicate": t.predicate,
                    "object": t.object,
                    "voice": t.voice,
                    "confidence": t.confidence,
                    "has_folio_link": bool(t.subject_links or t.object_links or t.predicate_links),
                })

            chunks.append({
                **({"bridges": job.result.bridges or []} if job.result.ontology_id == "both" else {}),
                "chunk_index": chunk.chunk_index,
                "text": chunk.text,
                "start_offset": chunk.start_offset,
                "end_offset": chunk.end_offset,
                "concepts": [
                    c["folio_iri"] or c["folio_label"] or c["concept_text"]
                    for a in chunk_annotations
                    for c in a["concepts"]
                ],
                "annotations": chunk_annotations,
                "individuals": chunk_individuals,
                "properties": chunk_properties,
                "triples": chunk_triples,
                "metadata": {
                    "document_type": job.result.metadata.get("document_type", ""),
                    "job_id": str(job.id),
                },
            })

        return json.dumps(chunks, indent=2)
