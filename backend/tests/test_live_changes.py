"""Everyone who watches a running job sees what the job holds now."""

import json
from uuid import uuid4

import pytest

from app.models.annotation import (
    Annotation,
    ConceptMatch,
    Individual,
    IndividualClassLink,
    PropertyAnnotation,
    Span,
    SPOTriple,
    StageEvent,
)
from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job, JobStatus
from app.services.streaming.sse import job_event_stream
from app.storage.job_store import JobStore

TEXT = "Acme Corp. leased the lot."


def _job() -> Job:
    job = Job(id=uuid4(), input=DocumentInput(content=TEXT), status=JobStatus.ENRICHING)
    job.result.canonical_text = CanonicalText(full_text=TEXT)
    job.result.annotations = [Annotation(
        id="tag", span=Span(start=11, end=17, text="leased"), state="confirmed",
        concepts=[ConceptMatch(concept_text="leased", folio_iri="urn:a", folio_label="Lease")],
    )]
    job.result.individuals = [
        Individual(id=key, name=text, mention_text=text, individual_type="named_entity",
                   span=Span(start=0, end=len(text), text=text))
        for key, text in (("long", "Acme Corp."), ("short", "Acme"))
    ]
    job.result.properties = [PropertyAnnotation(
        id="prop", property_text="leased", span=Span(start=11, end=17, text="leased"),
    )]
    job.result.triples = [SPOTriple(
        id="triple", subject="Acme Corp.", predicate="leased", object="the lot", sentence=TEXT,
    )]
    return job


async def _watch(store: JobStore, job: Job, change) -> tuple[list, list]:
    """Return the events before and after *change* is saved."""
    await store.save(job)
    before: list = []
    after: list = []
    bucket = before
    stream = job_event_stream(job.id, store, poll_interval=0.01)
    async for event in stream:
        bucket.append((event["event"], json.loads(event["data"])))
        if bucket is before and event["event"] == "triple_added":
            change(job)
            job.status = JobStatus.COMPLETED
            await store.save(job)
            bucket = after
    return before, after


@pytest.mark.asyncio
async def test_removed_items_are_announced(tmp_path) -> None:
    def change(job: Job) -> None:
        del job.result.individuals[1]
        job.result.properties.clear()
        job.result.triples.clear()

    _, after = await _watch(JobStore(tmp_path), _job(), change)
    removed = {(name, data["id"]) for name, data in after if name.endswith("_removed")}
    assert removed == {
        ("individual_removed", "short"), ("property_removed", "prop"), ("triple_removed", "triple"),
    }


@pytest.mark.asyncio
async def test_changed_items_are_sent_again(tmp_path) -> None:
    def change(job: Job) -> None:
        job.result.individuals[0].class_links = [
            IndividualClassLink(annotation_id="tag", folio_iri="urn:a", folio_label="Lease")
        ]
        job.result.annotations[0].concepts[0].folio_label = "Rental"
        job.result.annotations[0].lineage.append(StageEvent(stage="user", action="user_promotion"))

    before, after = await _watch(JobStore(tmp_path), _job(), change)
    assert [data["id"] for name, data in before if name == "individual_added"] == ["long", "short"]
    [individual] = [data for name, data in after if name == "individual_added"]
    assert individual["id"] == "long"
    assert individual["class_links"][0]["folio_label"] == "Lease"
    [tag] = [data for name, data in after if name == "annotation_update"]
    assert tag["concepts"][0]["folio_label"] == "Rental"


@pytest.mark.asyncio
async def test_unchanged_items_are_sent_once(tmp_path) -> None:
    before, after = await _watch(JobStore(tmp_path), _job(), lambda job: None)
    assert {name for name, _ in after} == {"status", "complete"}
    assert [name for name, _ in before].count("property_added") == 1
