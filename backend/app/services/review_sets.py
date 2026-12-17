"""Import externally tagged excerpts as persistent annotation jobs."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.models.job import Job, JobStatus
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)
REVIEW_SETS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "review_sets"


async def seed_review_sets(store: JobStore) -> list[dict[str, str]]:
    catalog = {}
    for path in sorted(REVIEW_SETS_DIR.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            record = payload["cache"]["job"]
            if not isinstance(record, dict) or not record.get("id"):
                raise ValueError("Review set requires a job ID")
            job = Job.model_validate(record)
            title = payload.get("title") or job.review_set or path.stem.replace("_", " ")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Review set title must be nonempty text")
            job.review_set = title.strip()
            job.status = JobStatus.COMPLETED
            job.post_job = None
            if not await store.save_if_absent(job):
                job = await store.load(job.id)
            if job and job.review_set:
                catalog[str(job.id)] = {"job_id": str(job.id), "title": job.review_set}
        except (OSError, KeyError, TypeError, ValueError):
            logger.warning("Could not load review set %s", path.name, exc_info=True)
    return list(catalog.values())
