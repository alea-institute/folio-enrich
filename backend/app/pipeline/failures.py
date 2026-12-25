"""Records work that a completed job is missing."""

from __future__ import annotations

from datetime import datetime, timezone

from app.models.job import Job

STAGE_FAILURES_KEY = "stage_failures"


def record_failure(job: Job, stage: str, msg: str, error: BaseException | None = None) -> None:
    """Note on the job that *stage* lost work, for the API and the activity log.

    A stage failure does not fail the job, so without this record a provider
    outage looks like a document with nothing in it. Only the error's type is
    kept: provider messages can quote request details.
    """
    entry = {"stage": stage, "msg": msg}
    if error is not None:
        entry["error"] = type(error).__name__
        msg = f"{msg} ({entry['error']})"
    job.result.metadata.setdefault(STAGE_FAILURES_KEY, []).append(entry)
    job.result.metadata.setdefault("activity_log", []).append({
        "ts": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "msg": f"Incomplete: {msg}",
    })


def record_batch_failures(
    job: Job, stage: str, errors: list[Exception], total: int, unit: str
) -> None:
    """Record how many requests of a batch failed, if any did."""
    if errors:
        record_failure(job, stage, f"{len(errors)} of {total} {unit} failed", errors[0])
