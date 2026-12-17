from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app.api.auth import require_annotation_request
from app.config import settings
from app.models.annotation import (
    MAX_REVIEW_REVISION, Annotation, CandidateIdentity, Individual, PropertyAnnotation, ReviewRevision,
)
from app.models.job import Job
from app.services.review_candidates import candidate_id_at, candidates


class ReviewPrecondition(BaseModel):
    layer: Literal["annotations", "properties", "individuals"] | None = None
    review_revision: ReviewRevision | None = None
    expected_primary: CandidateIdentity | None = None
    candidate_id: str | None = None  # Target for a swap, independent of the displayed primary.


def review_primary(tag: Annotation | PropertyAnnotation | Individual) -> CandidateIdentity | None:
    if isinstance(tag, Annotation):
        return CandidateIdentity.model_validate(tag.concepts[0], from_attributes=True) if tag.concepts else None
    if isinstance(tag, PropertyAnnotation):
        return CandidateIdentity(
            candidate_id=tag.candidate_id, folio_iri=tag.folio_iri,
            folio_label=tag.folio_label, concept_text=tag.property_text,
        )
    link = tag.primary_class_link
    return CandidateIdentity(
        candidate_id=candidate_id_at(tag, 0), folio_iri=link.folio_iri if link else None,
        folio_label=link.folio_label if link else None, concept_text=tag.mention_text,
        annotation_id=link.annotation_id if link else None,
    )


def review_conflict() -> HTTPException:
    return HTTPException(status_code=409, detail="This tag changed. Review the current tag and try again.")


def check_review_precondition(
    tag: Annotation | PropertyAnnotation | Individual, expected: ReviewPrecondition | None,
) -> None:
    primary = review_primary(tag)
    if isinstance(tag, Annotation):
        layer = "annotations"
    elif isinstance(tag, PropertyAnnotation):
        layer = "properties"
    else:
        layer = "individuals"
    if (
        expected is None
        or expected.review_revision != tag.review_revision
        or expected.layer not in (None, layer)
        or "expected_primary" not in expected.model_fields_set
        or expected.expected_primary != primary
        or primary is None or primary.candidate_id is None
    ):
        raise review_conflict()


def review_swap_index(tag: Annotation | PropertyAnnotation | Individual, candidate_id: str | None) -> int:
    if candidate_id is not None:
        for index, candidate in enumerate(candidates(tag)):
            identity = candidate.candidate_id if candidate is not None else tag.review_null_candidate_ids.get(index)
            if identity == candidate_id:
                return index
    raise HTTPException(status_code=400, detail="Invalid candidate_id")


def advance_review_revision(tag: Annotation | PropertyAnnotation | Individual) -> None:
    if tag.review_revision >= MAX_REVIEW_REVISION:
        raise HTTPException(status_code=409, detail="This tag reached the review revision limit.")
    tag.review_revision += 1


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


def require_review_candidates(job: Job) -> None:
    if job.reimport_required:
        raise HTTPException(status_code=409, detail="Re-import this review set")


def require_review_job_write(job: Job, request: Request) -> None:
    if job.review_set:
        require_review_sets_on()
        require_review_candidates(job)
        require_annotation_request(request)


def review_capability(job: Job, request: Request) -> ReviewCapability | None:
    if not job.review_set:
        return None
    enabled = settings.review_sets_enabled
    can_write = False
    if enabled and not job.reimport_required:
        try:
            require_annotation_request(request, for_same_origin_write=True)
        except HTTPException:
            pass
        else:
            can_write = True
    return ReviewCapability(enabled=enabled, can_write=can_write)
