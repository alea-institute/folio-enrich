"""A large export must not stall other requests, live job streams included."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.api.routes import export
from app.models.annotation import Annotation, Span
from app.models.job import Job, JobResult
from app.storage.job_store import JobStore


@pytest.mark.parametrize("include_dismissed", [False, True])
async def test_export_leaves_the_event_loop_free(monkeypatch, tmp_path, include_dismissed):
    seen: list[int] = []

    class SlowExporter:
        content_type = "text/plain"

        def export(self, job: Job) -> str:
            seen.append(len(job.result.annotations))
            time.sleep(0.3)
            return "naïve"

    store = JobStore(base_dir=tmp_path)
    span = Span(start=0, end=1, text="x")
    job = Job(result=JobResult(annotations=[
        Annotation(span=span, state="confirmed"), Annotation(span=span, state="rejected"),
    ]))
    await store.save(job)
    monkeypatch.setattr(export, "_job_store", store)
    monkeypatch.setattr(export, "get_exporter", lambda _format: SlowExporter())

    exporting = asyncio.create_task(
        export.export_job(job.id, format="slow", revision=None, include_dismissed=include_dismissed)
    )
    ticks = 0
    while not exporting.done():
        await asyncio.sleep(0.01)
        ticks += 1

    assert (await exporting).body == "naïve".encode()
    assert seen == [2 if include_dismissed else 1]
    assert ticks >= 5
