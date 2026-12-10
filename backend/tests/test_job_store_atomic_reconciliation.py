"""Regression tests for file-backed job reconciliation."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.models.job import Job, JobStatus
from app.storage import job_store
from app.storage.job_store import JobStore


@pytest.fixture
def stale_job(tmp_path, monkeypatch):
    monkeypatch.setattr(job_store.settings, "stale_job_timeout_minutes", 30)
    store = JobStore(tmp_path)
    old = datetime.now(timezone.utc) - timedelta(hours=2)
    job = Job(status=JobStatus.RESOLVING, created_at=old, updated_at=old)
    asyncio.run(store.save(job))
    return store, job, tmp_path / f"{job.id}.json"


@pytest.mark.parametrize("winner", ["refresh", "completion", "deletion"])
def test_atomic_reconciliation_preserves_mutation_after_header(
    stale_job, monkeypatch, winner
):
    store, job, path = stale_job
    writer = JobStore(store.base_dir)
    read_header = job_store._job_header

    def read_header_then_mutate(candidate):
        header = read_header(candidate)
        if winner == "deletion":
            assert asyncio.run(writer.delete(job.id))
        else:
            if winner == "completion":
                job.status = JobStatus.COMPLETED
            job.updated_at = datetime.now(timezone.utc)
            asyncio.run(writer.save(job))
        return header

    monkeypatch.setattr(job_store, "_job_header", read_header_then_mutate)

    assert store._count_active_sync() == (1 if winner == "refresh" else 0)
    if winner == "deletion":
        assert not path.exists()
    else:
        assert json.loads(path.read_text()) == json.loads(job.model_dump_json())


@pytest.mark.parametrize("at_startup", [False, True], ids=["stale", "startup"])
def test_atomic_reconciliation_failed_replace_preserves_original(
    stale_job, monkeypatch, at_startup
):
    store, job, path = stale_job
    original = path.read_bytes()
    attempts = []

    def fail_replace(staged, target):
        attempts.append((target, staged.parent, json.loads(staged.read_text())["status"]))
        raise OSError("injected replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_replace)
        if at_startup:
            assert asyncio.run(store.fail_orphaned_jobs()) == 0
        else:
            store._count_active_sync()

    assert path.read_bytes() == original
    assert Job.model_validate_json(path.read_bytes()) == job
    assert attempts == [(path, path.parent, JobStatus.FAILED)]
    assert list(path.parent.iterdir()) == [path]

    if at_startup:
        assert asyncio.run(store.fail_orphaned_jobs()) == 1
        error = "Job interrupted by server restart"
    else:
        assert store._count_active_sync() == 0
        error = "Job timed out (stale)"
    failed = Job.model_validate_json(path.read_bytes())
    assert failed.status == JobStatus.FAILED
    assert failed.error == error
    assert failed.updated_at > job.updated_at


def test_atomic_reconciliation_uses_cached_header_for_unchanged_job(
    stale_job, monkeypatch
):
    store, job, _ = stale_job
    job.updated_at = datetime.now(timezone.utc)
    asyncio.run(store.save(job))

    def unexpected_read(*args, **kwargs):
        pytest.fail("fresh job should not be read again")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", unexpected_read)
        assert store._count_active_sync() == 1
        patch.setattr(job_store, "open", unexpected_read, raising=False)
        assert store._count_active_sync() == 1
