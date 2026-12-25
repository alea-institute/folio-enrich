"""The startup and hourly sweeps leave finished, recent jobs unparsed, off the event loop."""

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.models.document import DocumentInput
from app.models.job import Job, JobStatus
from app.storage import job_store
from app.storage.job_store import JobStore


@pytest.fixture
async def store(tmp_path):
    store = JobStore(tmp_path)
    for status in (JobStatus.COMPLETED, JobStatus.FAILED):
        await store.save(Job(input=DocumentInput(content="The rent is due."), status=status))
    return store


@pytest.fixture
def parsed(monkeypatch):
    """The threads that parsed a job file."""
    threads = []
    real = json.loads

    def loads(*args, **kwargs):
        threads.append(threading.current_thread())
        return real(*args, **kwargs)

    monkeypatch.setattr(job_store.json, "loads", loads)
    return threads


def _age(store: JobStore, job: Job, days: int, **fields) -> None:
    path = store._job_path(job.id)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["updated_at"] = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    path.write_text(json.dumps(data | fields), encoding="utf-8")


async def test_the_sweeps_skip_jobs_they_will_not_change(store, parsed):
    assert await store.cleanup_expired(30) == 0
    assert await store.fail_orphaned_jobs() == 0
    assert parsed == []


async def test_the_sweeps_parse_off_the_event_loop(store, parsed):
    old = Job(input=DocumentInput(content="Old."), status=JobStatus.COMPLETED)
    stuck = Job(input=DocumentInput(content="Stuck."), status=JobStatus.ENRICHING)
    await store.save(old)
    await store.save(stuck)
    _age(store, old, 60)
    parsed.clear()
    assert await store.cleanup_expired(30) == 1
    assert await store.fail_orphaned_jobs() == 1
    assert parsed and threading.current_thread() not in parsed
    assert await store.load(old.id) is None
    assert (await store.load(stuck.id)).status == JobStatus.FAILED


async def test_an_old_job_in_a_review_set_stays(store):
    kept = Job(input=DocumentInput(content="Kept."), status=JobStatus.COMPLETED)
    await store.save(kept)
    _age(store, kept, 60, review_set="a-set")
    assert await store.cleanup_expired(30) == 0
    assert store._job_path(kept.id).exists()
