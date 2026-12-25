"""A reviewer can change streamed tags while the pipeline still runs.

The pipeline saves its own in-memory copy of the job after every stage, so it
used to write the old tag back over the reviewer's change.
"""

from __future__ import annotations

import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import enrich, feedback
from app.main import app
from app.models.annotation import Annotation, ConceptMatch, Span
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages.base import PipelineStage
from app.storage.feedback_store import FeedbackStore
from app.storage.job_store import JobStore

IRI = "https://folio.openlegalstandard.org/"


def _concepts(state: str = "preliminary") -> list[ConceptMatch]:
    return [
        ConceptMatch(concept_text="court", folio_iri=IRI + "R1", folio_label="Court", state=state),
        ConceptMatch(concept_text="court", folio_iri=IRI + "R2", folio_label="Courtyard", state="backup"),
    ]


class TagStage(PipelineStage):
    name = "tag"

    async def execute(self, job: Job) -> Job:
        job.status = JobStatus.ENRICHING
        job.result.annotations = [
            Annotation(id=tag_id, span=Span(start=4, end=9, text="court"), concepts=_concepts())
            for tag_id in ("edited", "untouched")
        ]
        return job


class RewriteStage(PipelineStage):
    """Rewrites every tag but keeps its lineage, as string matching does."""

    name = "rewrite"

    async def execute(self, job: Job) -> Job:
        for tag in job.result.annotations:
            tag.concepts = _concepts("confirmed")
            tag.state = "confirmed"
        return job


class LaterStage(RewriteStage):
    """Waits for the reviewer first."""

    name = "later"

    def __init__(self) -> None:
        self.reached = asyncio.Event()
        self.resume = asyncio.Event()

    async def execute(self, job: Job) -> Job:
        self.reached.set()
        await self.resume.wait()
        return await super().execute(job)


@pytest.fixture
async def run(tmp_path, monkeypatch):
    store = JobStore(base_dir=tmp_path / "jobs")
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(feedback, "_job_store", store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(base_dir=tmp_path / "feedback"))
    later = LaterStage()
    job = Job(input=DocumentInput(content="The court ruled."))
    pipeline = asyncio.create_task(
        PipelineOrchestrator(store, stages=[TagStage(), later, RewriteStage()]).run(job)
    )
    await asyncio.wait_for(later.reached.wait(), 5)

    async def finish() -> dict[str, Annotation]:
        later.resume.set()
        await asyncio.wait_for(pipeline, 5)
        stored = await store.load(job.id)
        assert stored is not None and stored.status == JobStatus.COMPLETED
        return {tag.id: tag for tag in stored.result.annotations}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async def post(path: str, **body) -> dict:
            response = await client.post(
                path.format(job=job.id), json={"job_id": str(job.id), **body},
            )
            assert response.is_success, response.text
            return response.json()

        yield post, finish


def _untouched(tag: Annotation) -> None:
    assert tag.state == "confirmed"
    assert tag.concepts[0].folio_label == "Court"
    assert not tag.feedback


async def test_removed_tag_stays_removed(run):
    post, finish = run
    await post("/enrich/{job}/annotations/edited/reject")
    tags = await finish()
    assert tags["edited"].state == "rejected"
    assert tags["edited"].dismissed_at
    assert [e.action for e in tags["edited"].lineage if e.stage == "user"] == ["user_rejected"]
    _untouched(tags["untouched"])


async def test_restored_tag_stays_restored(run):
    post, finish = run
    await post("/enrich/{job}/annotations/edited/reject")
    await post("/enrich/{job}/annotations/edited/restore")
    tag = (await finish())["edited"]
    assert tag.state == "confirmed"
    assert tag.dismissed_at is None
    assert [e.action for e in tag.lineage if e.stage == "user"] == ["user_rejected", "user_restored"]


async def test_chosen_concept_stays_chosen(run):
    post, finish = run
    await post("/enrich/{job}/annotations/edited/promote", concept_index=1)
    tags = await finish()
    assert [c.folio_label for c in tags["edited"].concepts] == ["Courtyard", "Court"]
    _untouched(tags["untouched"])


async def test_every_tag_of_one_concept_stays_removed(run):
    post, finish = run
    await post("/enrich/{job}/annotations/bulk-reject", folio_iri=IRI + "R1")
    assert {tag.state for tag in (await finish()).values()} == {"rejected"}


async def test_note_survives_and_the_pipeline_still_confirms_the_tag(run):
    post, finish = run
    await post("/feedback", annotation_id="edited", rating="up", comment="Señal útil")
    tags = await finish()
    assert [(f.rating, f.comment) for f in tags["edited"].feedback] == [("up", "Señal útil")]
    assert tags["edited"].state == "confirmed"
    _untouched(tags["untouched"])
