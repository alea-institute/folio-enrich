from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from itertools import chain
from typing import AsyncGenerator

from app.models.annotation import Annotation, Individual, PropertyAnnotation, SPOTriple
from app.models.job import Job, JobStatus
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)


def _changes(kind: str, sent: dict[str, dict], items: list[dict]) -> Iterator[dict]:
    """Yield an event for each item that is new, changed, or gone since *sent*.

    A changed item goes out under its ``*_added`` name again; clients replace the
    item that has the same ID.
    """
    for item in items:
        if sent.get(item["id"]) != item:
            sent[item["id"]] = item
            yield {"event": f"{kind}_added", "data": json.dumps(item)}
    for gone in sent.keys() - {item["id"] for item in items}:
        del sent[gone]
        yield {"event": f"{kind}_removed", "data": json.dumps({"id": gone})}


def _tag_version(ann: Annotation) -> tuple:
    """Detect a changed tag without comparing its many backup concepts."""
    top = ann.concepts[0] if ann.concepts else None
    return (
        ann.state, len(ann.lineage), len(ann.concepts),
        top and (top.folio_iri, top.folio_label, top.confidence),
    )


def _individual_payload(ind: Individual) -> dict:
    return {
        "id": ind.id,
        "name": ind.name,
        "mention_text": ind.mention_text,
        "individual_type": ind.individual_type,
        "span": {"start": ind.span.start, "end": ind.span.end, "text": ind.span.text},
        "class_links": [
            {
                "annotation_id": cl.annotation_id,
                "folio_iri": cl.folio_iri,
                "folio_label": cl.folio_label,
                "branch": cl.branch,
                "confidence": cl.confidence,
            }
            for cl in ind.class_links
        ],
        "confidence": ind.confidence,
        "source": ind.source,
        "normalized_form": ind.normalized_form,
        "url": ind.url,
    }


def _property_payload(prop: PropertyAnnotation) -> dict:
    return {
        "id": prop.id,
        "property_text": prop.property_text,
        "folio_iri": prop.folio_iri,
        "folio_label": prop.folio_label,
        "folio_definition": prop.folio_definition,
        "span": {"start": prop.span.start, "end": prop.span.end, "text": prop.span.text},
        "domain_iris": prop.domain_iris,
        "range_iris": prop.range_iris,
        "inverse_of_iri": prop.inverse_of_iri,
        "confidence": prop.confidence,
        "source": prop.source,
        "match_type": prop.match_type,
    }


def _triple_payload(triple: SPOTriple) -> dict:
    data = {
        "id": triple.id,
        "subject": triple.subject,
        "predicate": triple.predicate,
        "object": triple.object,
        "sentence": triple.sentence,
        "sentence_index": triple.sentence_index,
        "voice": triple.voice,
        "normalized": triple.normalized,
        "confidence": triple.confidence,
        "source": triple.source,
        "subject_links": [l.model_dump() for l in triple.subject_links],
        "predicate_links": [l.model_dump() for l in triple.predicate_links],
        "object_links": [l.model_dump() for l in triple.object_links],
    }
    for name in ("subject_span", "predicate_span", "object_span"):
        span = getattr(triple, name)
        if span:
            data[name] = {"start": span.start, "end": span.end, "text": span.text}
    return data


async def job_event_stream(
    job_id, job_store: JobStore, poll_interval: float = 0.5
) -> AsyncGenerator[dict, None]:
    """Generate SSE events as a job progresses through pipeline stages."""
    last_status = None
    seen_ids: set[str] = set()
    sent_individuals: dict[str, dict] = {}
    sent_properties: dict[str, dict] = {}
    sent_propositions: dict[str, dict] = {}
    sent_triples: dict[str, dict] = {}
    last_versions: dict[str, tuple] = {}
    text_sent: bool = False
    last_activity_count: int = 0
    doc_type_sent: bool = False
    pos_sent: bool = False

    snapshot = None

    while True:
        previous, snapshot = snapshot, await job_store.load_snapshot(job_id)
        if snapshot is None:
            yield {"event": "error", "data": json.dumps({"error": "Job not found"})}
            return
        if snapshot is previous:
            await asyncio.sleep(poll_interval)
            continue
        job = snapshot.job

        # Emit status changes
        if job.status != last_status:
            last_status = job.status
            status_payload: dict = {
                "job_id": str(job.id),
                "status": job.status.value,
            }
            # Send normalized text once so frontend can align spans
            if job.result.canonical_text is not None and not text_sent:
                status_payload["canonical_text"] = job.result.canonical_text.full_text
                text_sent = True
            yield {
                "event": "status",
                "data": json.dumps(status_payload),
            }

        # Emit new and updated annotations using ID-based tracking
        for ann in job.result.annotations:
            ann_id = ann.id
            ann_state = ann.state
            ann_version = _tag_version(ann)
            if ann_id in seen_ids and last_versions.get(ann_id) == ann_version:
                continue
            ann_data = {
                "id": ann_id,
                "span": {"start": ann.span.start, "end": ann.span.end, "text": ann.span.text},
                "concepts": [c.model_dump() for c in ann.concepts],
                "state": ann_state,
            }

            if ann_id not in seen_ids:
                # New annotation
                seen_ids.add(ann_id)
                last_versions[ann_id] = ann_version
                event_type = "preliminary_annotation" if ann_state == "preliminary" else "annotation"
                yield {"event": event_type, "data": json.dumps(ann_data)}
            else:
                last_versions[ann_id] = ann_version
                yield {"event": "annotation_update", "data": json.dumps(ann_data)}

        # Emit annotation_removed for annotations that disappeared (e.g., rejected by Resolution)
        current_ids = {ann.id for ann in job.result.annotations}
        removed_ids = seen_ids - current_ids
        for rid in removed_ids:
            yield {"event": "annotation_removed", "data": json.dumps({"id": rid})}
            last_versions.pop(rid, None)
        seen_ids -= removed_ids

        # Emit individuals, properties, propositions, and triples that are new,
        # changed (merged or linked by a later stage), or gone.
        for event in chain(
            _changes("individual", sent_individuals, [_individual_payload(i) for i in job.result.individuals]),
            _changes("property", sent_properties, [_property_payload(p) for p in job.result.properties]),
            _changes("proposition", sent_propositions, [p.model_dump(mode="json") for p in job.result.propositions]),
            _changes("triple", sent_triples, [_triple_payload(t) for t in job.result.triples]),
        ):
            yield event

        # Emit document type as soon as MetadataStage assigns it
        if not doc_type_sent and job.result.metadata.get("document_type"):
            doc_type_sent = True
            yield {
                "event": "document_type",
                "data": json.dumps({
                    "document_type": job.result.metadata["document_type"],
                    "confidence": job.result.metadata.get("document_type_confidence", 0.0),
                }),
            }

        # Emit POS data as soon as EarlyTripleStage produces it
        if not pos_sent and job.result.metadata.get("sentence_pos"):
            pos_sent = True
            yield {
                "event": "pos_ready",
                "data": json.dumps({"sentence_pos": job.result.metadata["sentence_pos"]}),
            }

        # Emit new activity log entries
        activity_log = job.result.metadata.get("activity_log", [])
        if len(activity_log) > last_activity_count:
            for entry in activity_log[last_activity_count:]:
                yield {"event": "activity", "data": json.dumps(entry)}
            last_activity_count = len(activity_log)

        # Terminal states
        if job.status in (JobStatus.COMPLETED, JobStatus.FAILED):
            yield {
                "event": "complete",
                "data": json.dumps({
                    "job_id": str(job.id),
                    "status": job.status.value,
                    "ontology_id": job.result.ontology_id,
                    "ontology_name": job.result.ontology_name,
                    "base_iri": job.result.base_iri,
                    "total_annotations": len(job.result.annotations),
                    "total_individuals": len(job.result.individuals),
                    "total_properties": len(job.result.properties),
                    "total_triples": len(job.result.triples),
                    "error": job.error,
                }),
            }
            return

        await asyncio.sleep(poll_interval)
