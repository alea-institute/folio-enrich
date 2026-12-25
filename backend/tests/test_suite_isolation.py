"""A test run must not touch the jobs and feedback of the person running it."""

from __future__ import annotations

from pathlib import Path

from app.api.routes import enrich, export, feedback, gold
from app.config import settings
from app.storage.job_store import JobStore


def test_stores_write_outside_the_users_data() -> None:
    users_data = Path.home() / ".folio-enrich"
    folders = [
        settings.jobs_dir, settings.feedback_dir, JobStore().base_dir,
        *(module._job_store.base_dir for module in (enrich, export, feedback, gold)),
        feedback._feedback_store.base_dir,
    ]
    assert [folder for folder in folders if folder.is_relative_to(users_data)] == []
