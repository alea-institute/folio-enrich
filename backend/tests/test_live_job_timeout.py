"""A job whose pipeline still runs here is slow, not stale."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.config import settings
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages.base import PipelineStage
from app.storage.job_store import JobStore


class SlowStage(PipelineStage):
    name = "slow"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.finish = asyncio.Event()

    async def execute(self, job: Job) -> Job:
        self.started.set()
        await self.finish.wait()
        return job


def _old_job() -> Job:
    then = datetime.now(UTC) - timedelta(minutes=settings.stale_job_timeout_minutes + 5)
    return Job(
        id=uuid4(), input=DocumentInput(content="A lease."), status=JobStatus.ENRICHING,
        created_at=then, updated_at=then,
    )


@pytest.mark.asyncio
async def test_slow_stage_does_not_fail_the_job(tmp_path) -> None:
    store, stage, job = JobStore(tmp_path), SlowStage(), _old_job()
    await store.save(job)
    run = asyncio.create_task(PipelineOrchestrator(store, stages=[stage]).run(job))
    await stage.started.wait()

    assert await store.count_active() == 1
    assert (await store.load(job.id)).status == JobStatus.ENRICHING

    stage.finish.set()
    await run
    assert (await store.load(job.id)).status == JobStatus.COMPLETED
    assert await store.count_active() == 0


@pytest.mark.asyncio
async def test_job_whose_run_was_lost_still_fails(tmp_path) -> None:
    store, stage, job = JobStore(tmp_path), SlowStage(), _old_job()
    await store.save(job)
    run = asyncio.create_task(PipelineOrchestrator(store, stages=[stage]).run(job))
    await stage.started.wait()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)

    assert await store.count_active() == 0
    assert json.loads((tmp_path / f"{job.id}.json").read_text())["status"] == "failed"
