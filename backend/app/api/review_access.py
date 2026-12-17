from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app.api.auth import require_annotation_request
from app.config import settings
from app.models.job import Job


class ReviewCapability(BaseModel):
    is_review_set: Literal[True] = True
    enabled: bool
    can_write: bool


def require_review_sets_on() -> None:
    if not settings.review_sets_enabled:
        raise HTTPException(status_code=409, detail="Review sets are turned off")


def require_review_job_write(job: Job, request: Request) -> None:
    if job.review_set:
        require_review_sets_on()
        require_annotation_request(request)


def review_capability(job: Job, request: Request) -> ReviewCapability | None:
    if not job.review_set:
        return None
    enabled = settings.review_sets_enabled
    can_write = False
    if enabled:
        try:
            require_annotation_request(request, for_same_origin_write=True)
        except HTTPException:
            pass
        else:
            can_write = True
    return ReviewCapability(enabled=enabled, can_write=can_write)
