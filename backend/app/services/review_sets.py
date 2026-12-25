"""Import externally tagged excerpts as persistent annotation jobs."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json
import logging

from pydantic import ValidationError

from app.config import settings
from app.models.job import Job, JobStatus
from app.services.review_candidates import initialize_review_candidates
from app.services.review_set_validation import validate_seed_fields
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)


def _same_document(existing: Job, seed: Job) -> bool:
    return existing.input == seed.input and existing.result.canonical_text == seed.result.canonical_text


def _round_trip_float(literal: str) -> float:
    try:
        exact = Decimal(literal)
        converted = float(exact)
        if Decimal(str(converted)) == exact:
            return converted
    except InvalidOperation:
        pass
    raise ValueError("number cannot round-trip through JSON storage")


async def seed_review_sets(store: JobStore) -> list[dict[str, str]]:
    catalog = {}
    for path in sorted(settings.review_sets_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"), parse_float=_round_trip_float)
            record = payload["cache"]["job"]
            if not isinstance(record, dict) or not record.get("id"):
                raise ValueError("cache.job.id: required")
            original = deepcopy(record)
            validate_seed_fields(record)
            job = Job.model_validate(record)
            title = payload.get("title") or job.review_set or path.stem.replace("_", " ")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("title: expected nonempty text")
            job.review_set = title.strip()
            job.review_set_source = path.name
            job.status = JobStatus.COMPLETED
            job.post_job = None
            initialize_review_candidates(job, original.get("result", {}))
            job = Job.model_validate_json(job.model_dump_json())
            if not await store.save_if_absent(job):
                existing = await store.load_to_read(job.id)
                if (existing is None or not existing.review_set or not _same_document(existing, job)
                        or not (existing.review_set_source == path.name or (
                            existing.reimport_required and existing.review_set_source is None
                            and existing.review_set == job.review_set
                        ))):
                    logger.warning("Review set %s conflicts with existing job %s", path.name, job.id)
                    continue
                job = existing
            catalog[str(job.id)] = {"job_id": str(job.id), "title": job.review_set}
        except ValidationError as exc:
            error = exc.errors(include_input=False)[0]
            field = ".".join(map(str, error["loc"])) or "cache.job"
            logger.warning("Could not load review set %s at %s (%s)", path.name, field, error["type"])
        except KeyError as exc:
            logger.warning("Could not load review set %s at cache.job (missing %s)", path.name, exc)
        except (OSError, TypeError, ValueError, RecursionError) as exc:
            logger.warning("Could not load review set %s: %s", path.name, exc)
    return list(catalog.values())
