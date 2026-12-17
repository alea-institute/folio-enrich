from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app.api.auth import require_annotation_request
from app.config import settings
from app.models.annotation import Annotation, Individual, PropertyAnnotation
from app.models.job import Job


class CandidateIdentity(BaseModel):
    folio_iri: str | None
    folio_label: str | None
    concept_text: str


class ReviewPrecondition(BaseModel):
    review_revision: int | None = None
    expected_primary: CandidateIdentity | None = None


def review_primary(tag: Annotation | PropertyAnnotation | Individual) -> CandidateIdentity | None:
    if isinstance(tag, Annotation):
        return CandidateIdentity.model_validate(tag.concepts[0], from_attributes=True) if tag.concepts else None
    if isinstance(tag, PropertyAnnotation):
        return CandidateIdentity(
            folio_iri=tag.folio_iri, folio_label=tag.folio_label, concept_text=tag.property_text,
        )
    link = tag.class_links[0] if tag.class_links else None
    return CandidateIdentity(
        folio_iri=link.folio_iri if link else None, folio_label=link.folio_label if link else None,
        concept_text=tag.mention_text,
    )


def review_conflict() -> HTTPException:
    return HTTPException(status_code=409, detail="This tag changed. Review the current tag and try again.")


def check_review_precondition(
    tag: Annotation | PropertyAnnotation | Individual, expected: ReviewPrecondition | None,
) -> None:
    primary = review_primary(tag)
    if (primary is None or expected is None or expected.review_revision != tag.review_revision
            or expected.expected_primary != primary):
        raise review_conflict()


async def displayed_review_precondition(request: Request) -> ReviewPrecondition | None:
    # Only review jobs interpret extra fields on shared verdict and feedback routes.
    try:
        return ReviewPrecondition.model_validate(await request.json())
    except ValueError:
        return None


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
