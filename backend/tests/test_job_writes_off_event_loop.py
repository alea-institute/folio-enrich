"""Saves and edits leave the event loop, and still never lose a change."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.api.routes import enrich, feedback
from app.models.annotation import Annotation, ConceptMatch, Span
from app.models.job import Job, JobStatus, PostJobState
from app.services.post_job import flow
from app.storage import job_store
from app.storage.feedback_store import FeedbackStore
from app.storage.job_store import JobStore


def _tag(name: str) -> Annotation:
    concepts = [ConceptMatch(concept_text="tenant", folio_iri=f"https://x/{k}", folio_label=k) for k in ("A", "B")]
    return Annotation(id=name, span=Span(start=0, end=6, text="tenant"), concepts=concepts, state="confirmed")


@pytest.fixture
def store(tmp_path, monkeypatch) -> JobStore:
    store = JobStore(tmp_path / "jobs")
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(feedback, "_job_store", store)
    monkeypatch.setattr(feedback, "_feedback_store", FeedbackStore(tmp_path / "feedback"))
    return store


@pytest.fixture
async def job(store) -> Job:
    job = Job(status=JobStatus.COMPLETED, post_job=PostJobState(review="required", review_status="awaiting_review"))
    job.result.annotations = [_tag(name) for name in ("a", "b", "c", "d")]
    await store.save(job)
    return job


@pytest.fixture
def on_loop(monkeypatch, store, job) -> list[str]:
    """Every read, change, or write of a job file that runs on the event loop."""
    seen: list[str] = []
    loop_thread = threading.get_ident()

    def watch(owner, name):
        real = getattr(owner, name)

        def step(*args, **options):
            if threading.get_ident() == loop_thread:
                seen.append(name)
            return real(*args, **options)

        monkeypatch.setattr(owner, name, step)

    watch(store, "_read_job")
    watch(job_store, "_write_job_atomically")
    watch(job_store, "_job_lock")
    return seen


class _Gate:
    """Hold the next write of a job file until the test opens the gate."""

    def __init__(self, monkeypatch) -> None:
        self.reached, self.opened = threading.Event(), threading.Event()
        real = job_store._write_job_atomically

        def write(*args, **options):
            first = not self.reached.is_set()
            self.reached.set()
            if first:
                assert self.opened.wait(20)
            real(*args, **options)

        monkeypatch.setattr(job_store, "_write_job_atomically", write)

    async def wait_until_reached(self) -> None:
        assert await asyncio.to_thread(self.reached.wait, 20)


EDITS = {
    "promote": ("POST", "annotations/a/promote", {"concept_index": 1}),
    "reject": ("POST", "annotations/a/reject", None),
    "cascade": ("POST", "cascade-promote", {"old_iri": "https://x/A", "new_iri": "https://x/B"}),
    "bulk": ("POST", "annotations/bulk-reject", {"folio_iri": "https://x/A"}),
    "post-job": ("PATCH", "post-job", {"review_before_continuing": False}),
    "complete-review": ("POST", "review/complete", None),
}


@pytest.mark.parametrize("name", EDITS)
async def test_an_edit_stays_off_the_event_loop(client, store, job, on_loop, name):
    method, path, body = EDITS[name]
    before = store._job_path(job.id).read_bytes()
    reply = await client.request(method, f"/enrich/{job.id}/{path}", json=body)
    assert reply.status_code == 200, reply.text
    assert store._job_path(job.id).read_bytes() != before
    assert on_loop == []


async def test_a_restore_and_a_rating_stay_off_the_event_loop(client, store, job, on_loop):
    await client.post(f"/enrich/{job.id}/annotations/a/reject")
    assert (await client.post(f"/enrich/{job.id}/annotations/a/restore")).json()["status"] == "restored"
    rated = await client.post("/feedback", json={"job_id": str(job.id), "annotation_id": "b", "rating": "up"})
    assert rated.status_code == 201
    saved = {tag.id: tag for tag in (await store.load_to_read(job.id)).result.annotations}
    assert (saved["a"].state, saved["b"].feedback[0].id) == ("confirmed", rated.json()["id"])
    assert on_loop == []


async def test_a_save_and_a_delete_stay_off_the_event_loop(store, job, on_loop):
    await store.save(job)
    assert await store.save_if_absent(job) is False
    assert await store.delete(job.id) is True
    assert await store.save_if_absent(job) is True
    assert on_loop == []


async def test_edits_at_the_same_moment_all_stay(client, store, job):
    base = f"/enrich/{job.id}/annotations"
    replies = await asyncio.gather(
        client.post(f"{base}/a/reject"), client.post(f"{base}/b/reject"),
        client.post(f"{base}/c/promote", json={"concept_index": 1}),
        client.post("/feedback", json={"job_id": str(job.id), "annotation_id": "d", "rating": "down"}),
        client.patch(f"/enrich/{job.id}/post-job", json={"review_before_continuing": False}),
    )
    assert [reply.status_code for reply in replies] == [200, 200, 200, 201, 200]
    saved = await store.load(job.id)
    tags = {tag.id: tag for tag in saved.result.annotations}
    assert (tags["a"].state, tags["b"].state) == ("rejected", "rejected")
    assert tags["c"].concepts[0].folio_label == "B"
    assert tags["d"].feedback[0].rating == "down"
    assert saved.post_job.review == "skipped"


async def test_an_edit_during_a_pipeline_save_stays(client, store, job, monkeypatch):
    gate = _Gate(monkeypatch)
    saving = asyncio.create_task(store.save(job))
    await gate.wait_until_reached()
    editing = asyncio.create_task(client.post(f"/enrich/{job.id}/annotations/a/reject"))
    await asyncio.sleep(0.05)
    gate.opened.set()
    await saving
    assert (await editing).json()["status"] == "rejected"
    # The pipeline still holds the tag as it was, and saves once more.
    job.result.metadata["stage"] = "last"
    await store.save(job)
    saved = await store.load(job.id)
    assert saved.result.annotations[0].state == "rejected"
    assert saved.result.metadata["stage"] == "last"
    assert job.result.annotations[0].state == "rejected"


async def test_a_stage_can_change_the_job_while_it_is_saved(store, job, monkeypatch):
    gate = _Gate(monkeypatch)
    first = asyncio.create_task(store.save(job))
    await gate.wait_until_reached()
    job.result.annotations.append(_tag("new"))
    job.result.metadata["log"] = ["late"]
    second = asyncio.create_task(store.save(job))
    await asyncio.sleep(0.05)
    gate.opened.set()
    await asyncio.gather(first, second)
    saved = await store.load(job.id)
    assert [tag.id for tag in saved.result.annotations] == ["a", "b", "c", "d", "new"]
    assert saved.result.metadata["log"] == ["late"]


async def test_a_cancelled_save_cannot_overwrite_the_next_one(store, job, monkeypatch):
    gate = _Gate(monkeypatch)
    first = asyncio.create_task(store.save(job))
    await gate.wait_until_reached()
    first.cancel()
    job.error = "newest"
    second = asyncio.create_task(store.save(job))
    await asyncio.sleep(0.05)
    assert not second.done()
    gate.opened.set()
    with pytest.raises(asyncio.CancelledError):
        await first
    await second
    assert (await store.load(job.id)).error == "newest"


async def test_a_choice_made_mid_run_does_not_undo_the_pipelines_last_save(store, job, monkeypatch):
    """The choice reads the job, and the pipeline finishes before it saves."""
    job.status = JobStatus.ENRICHING
    await store.save(job)
    real = flow.prepare_override
    finished = []

    def prepare(*args, **options):
        prepared = real(*args, **options)
        done = Job.model_validate_json(job.model_dump_json())
        done.status = JobStatus.COMPLETED
        finished.append(done)
        store._save_now(store._job_path(job.id), done)
        return prepared

    monkeypatch.setattr(flow, "prepare_override", prepare)
    await flow.apply_override(store, job.id, False, None)
    saved = await store.load(job.id)
    assert finished
    assert saved.status == JobStatus.COMPLETED
    assert saved.post_job.review == "skipped"


async def test_busy_stages_do_not_delay_an_edit(client, store, job):
    """Stages run in asyncio's pool, which holds few threads on a small server."""
    pool = ThreadPoolExecutor(max_workers=1)
    asyncio.get_running_loop().set_default_executor(pool)
    release = threading.Event()
    stage = asyncio.create_task(asyncio.to_thread(release.wait, 20))
    try:
        await asyncio.sleep(0.05)
        reply = await asyncio.wait_for(client.post(f"/enrich/{job.id}/annotations/a/reject"), 5)
        assert reply.json()["status"] == "rejected"
        assert not stage.done()
    finally:
        release.set()
        await stage


async def test_a_save_waits_out_a_short_read_on_windows(store, job, monkeypatch):
    """Windows refuses to replace a file while the event loop has it open."""
    monkeypatch.setattr(job_store, "fcntl", None)
    replace, refusals = Path.replace, [PermissionError(), PermissionError()]

    def refuse_twice(path, target):
        if refusals:
            raise refusals.pop()
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", refuse_twice)
    job.error = "changed"
    await store.save(job)
    assert (await store.load(job.id)).error == "changed"
