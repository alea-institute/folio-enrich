"""Watching a job must not cost a full parse of its file on every poll.

A long document's job file reaches tens of megabytes. Each viewer parsed it
twice a second on the event loop, so two viewers left the server little time
for the pipeline they were watching.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.models.annotation import Annotation, Span
from app.models.job import Job, JobStatus
from app.services.streaming.sse import job_event_stream
from app.storage.job_store import JobStore


@pytest.fixture
def parses(monkeypatch):
    count = []
    read = JobStore._read_job
    monkeypatch.setattr(JobStore, "_read_job", lambda self, path: count.append(path) or read(self, path))
    return count


def _tag(text: str) -> Annotation:
    return Annotation(id=text, span=Span(start=0, end=len(text), text=text), state="confirmed")


async def _watch(job: Job, store: JobStore, events: list[dict]) -> None:
    async for event in job_event_stream(job.id, store, poll_interval=0.01):
        events.append(event)


async def test_viewers_share_one_parse_per_change(tmp_path, parses):
    store = JobStore(base_dir=tmp_path)
    job = Job(status=JobStatus.ENRICHING)
    job.result.annotations = [_tag("naïve")]
    await store.save(job)

    seen: list[list[dict]] = [[], []]
    # Separate stores, because routes and tests do not share one instance.
    viewers = [
        asyncio.create_task(_watch(job, JobStore(base_dir=tmp_path), events)) for events in seen
    ]
    await asyncio.sleep(0.3)
    assert len(parses) == 1

    job.result.annotations.append(_tag("Müller"))
    await store.save(job)
    await asyncio.sleep(0.3)
    assert len(parses) == 2

    # The first viewer to see the end lets go of the shared copy, so do not
    # count parses from here on.
    job.status = JobStatus.COMPLETED
    await store.save(job)
    await asyncio.wait_for(asyncio.gather(*viewers), 5)

    for events in seen:
        tags = [json.loads(e["data"])["id"] for e in events if e["event"] == "annotation"]
        assert tags == ["naïve", "Müller"]
        assert events[-1]["event"] == "complete"


async def test_a_viewer_who_joins_late_still_gets_the_whole_job(tmp_path):
    store = JobStore(base_dir=tmp_path)
    job = Job(status=JobStatus.ENRICHING)
    job.result.annotations = [_tag("naïve")]
    await store.save(job)
    first: list[dict] = []
    late: list[dict] = []
    viewer = asyncio.create_task(_watch(job, store, first))
    await asyncio.sleep(0.05)
    late_viewer = asyncio.create_task(_watch(job, store, late))
    await asyncio.sleep(0.05)
    assert [e["event"] for e in late] == [e["event"] for e in first] == ["status", "annotation"]
    viewer.cancel()
    late_viewer.cancel()


async def test_deleting_a_watched_job_ends_the_stream(tmp_path):
    store = JobStore(base_dir=tmp_path)
    job = Job(status=JobStatus.ENRICHING)
    await store.save(job)
    events: list[dict] = []
    viewer = asyncio.create_task(_watch(job, store, events))
    await asyncio.sleep(0.05)
    await store.delete(job.id)
    await asyncio.wait_for(viewer, 5)
    assert events[-1] == {"event": "error", "data": json.dumps({"error": "Job not found"})}


async def test_a_watched_snapshot_is_not_the_copy_that_edits_change(tmp_path):
    store = JobStore(base_dir=tmp_path)
    job = Job(status=JobStatus.ENRICHING)
    await store.save(job)
    snapshot = await store.load_snapshot(job.id)
    editable = await store.load(job.id)
    assert snapshot is not None
    assert editable is not snapshot.job
