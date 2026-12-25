"""Reading a large job must not stall other requests or live job streams."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from app.api.routes import enrich, export
from app.models.annotation import Annotation, Span
from app.models.job import Job, JobResult, JobStatus
from app.storage import job_store
from app.storage.job_store import JobStore


@pytest.fixture
def job_threads(monkeypatch):
    """Record the thread of every job parse, copy, and response build."""
    seen: dict[str, list[threading.Thread]] = {"parse": [], "copy": [], "respond": []}
    read, respond = JobStore._read_job, enrich.JobResponse.model_validate

    def record(step, call):
        def recorded(*args, **kwargs):
            seen[step].append(threading.current_thread())
            return call(*args, **kwargs)
        return recorded

    monkeypatch.setattr(JobStore, "_read_job", record("parse", read))
    monkeypatch.setattr(Job, "__deepcopy__", record("copy", Job.__deepcopy__))
    monkeypatch.setattr(enrich.JobResponse, "model_validate", record("respond", respond))
    return seen


@pytest.fixture
async def job(monkeypatch, tmp_path):
    store = JobStore(base_dir=tmp_path)
    span = Span(start=0, end=6, text="tenant")
    job = Job(status=JobStatus.COMPLETED, result=JobResult(annotations=[
        Annotation(id="kept", span=span, state="confirmed"),
        Annotation(id="dismissed", span=span, state="rejected"),
    ]))
    await store.save(job)
    monkeypatch.setattr(enrich, "_job_store", store)
    monkeypatch.setattr(export, "_job_store", store)
    return job


@pytest.mark.parametrize("path", [
    "", "/export?format=json", "/export?format=csv&include_dismissed=true",
    "/annotations/kept/lineage", "/stream",
])
async def test_reads_leave_the_event_loop_free(client, job, job_threads, path):
    response = await client.get(f"/enrich/{job.id}{path}")

    assert response.status_code == 200
    assert job_threads["parse"]
    for step, threads in job_threads.items():
        assert threading.main_thread() not in threads, step


async def test_export_leaves_the_stored_job_whole(client, job):
    exported = (await client.get(f"/enrich/{job.id}/export?format=json")).text
    stored = (await client.get(f"/enrich/{job.id}")).json()

    assert '"kept"' in exported and '"dismissed"' not in exported
    assert [a["id"] for a in stored["result"]["annotations"]] == ["kept", "dismissed"]


async def test_missing_job_is_still_not_found(client, job):
    missing = "00000000-0000-4000-8000-000000000000"
    for path in ("", "/stream", "/export", "/annotations/kept/lineage"):
        assert (await client.get(f"/enrich/{missing}{path}")).status_code == 404


@pytest.mark.parametrize("read", ["load_to_read", "load_snapshot"])
async def test_a_save_waits_for_a_read_on_windows(job, monkeypatch, read):
    """Windows refuses to replace a file while another thread has it open."""
    monkeypatch.setattr(job_store, "fcntl", None)
    store = enrich._job_store
    reading, release, still_open = threading.Event(), threading.Event(), []
    read_text, replace = Path.read_text, Path.replace

    def slow_read(path, *args, **kwargs):
        reading.set()
        release.wait(10)
        text = read_text(path, *args, **kwargs)
        reading.clear()
        return text

    def checked_replace(path, target):
        still_open.append(reading.is_set())
        return replace(path, target)

    monkeypatch.setattr(Path, "read_text", slow_read)
    monkeypatch.setattr(Path, "replace", checked_replace)
    loading = asyncio.create_task(getattr(store, read)(job.id))
    assert await asyncio.to_thread(reading.wait, 10)
    saving = asyncio.create_task(asyncio.to_thread(lambda: asyncio.run(store.save(job))))
    await asyncio.sleep(0.2)
    release.set()
    await asyncio.gather(loading, saving)
    assert still_open == [False]
