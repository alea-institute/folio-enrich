"""Import externally tagged excerpts as persistent annotation jobs."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from app.models.job import Job, JobStatus
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)
REVIEW_SETS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "review_sets"


def _same_document(existing: Job, seed: Job) -> bool:
    return existing.input == seed.input and existing.result.canonical_text == seed.result.canonical_text


def _claim_legacy_source(existing: Job, seed: Job) -> bool:
    if (existing.review_set_source is None and existing.review_set == seed.review_set
            and _same_document(existing, seed)):
        existing.review_set_source = seed.review_set_source
        return True
    return False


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
            job.review_set_source = path.name
            job.status = JobStatus.COMPLETED
            job.post_job = None
            if not await store.save_if_absent(job):
                existing = await store.update(job.id, lambda saved: _claim_legacy_source(saved, job))
                if (existing is None or not existing.review_set or existing.review_set_source != path.name
                        or not _same_document(existing, job)):
                    logger.warning("Review set %s conflicts with existing job %s", path.name, job.id)
                    continue
                job = existing
            catalog[str(job.id)] = {"job_id": str(job.id), "title": job.review_set}
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            logger.warning("Could not load review set %s", path.name, exc_info=True)
    return list(catalog.values())
