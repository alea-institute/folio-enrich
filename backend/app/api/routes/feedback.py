from __future__ import annotations

import io
import json
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.auth import require_admin_fail_closed
from app.api.review_access import (
    ReviewPrecondition,
    advance_review_revision,
    check_review_precondition,
    commit_review_operation,
    displayed_review_precondition,
    require_review_job_write,
    require_review_sets_on,
    review_conflict,
)
from app.config import settings
from app.models.annotation import Annotation, CandidateIdentity, FeedbackItem
from app.models.feedback import FeedbackEntry, InsightsSummary
from app.models.job import Job
from app.services.export.sanitize import spreadsheet_csv_writer
from app.storage.feedback_store import FeedbackStore
from app.storage.job_json import tags_by_id
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/feedback", tags=["feedback"])

_feedback_store = FeedbackStore()
_job_store = JobStore()


class JobFeedbackRequest(BaseModel):
    annotation_id: str
    rating: str  # "up" or "down"
    stage: str | None = None
    comment: str = ""


class FeedbackRequest(BaseModel):
    job_id: str
    annotation_id: str
    rating: str
    stage: str | None = None
    comment: str = ""


VALID_RATINGS = ("up", "down", "dismissed")


def upsert_feedback_for_annotation(
    job_id: str,
    annotation: Annotation,
    rating: str,
    stage: str | None = None,
    comment: str | None = None,
    removal_reason: str | None = None,
) -> str:
    """Create or update a feedback entry for an annotation. Returns entry ID.

    A *comment* of None keeps the saved note; an empty one deletes it. A
    *removal_reason* says why the tag goes, and leaves the note alone.

    Shared by the feedback API and the reject/restore endpoints so that
    every user action lands in the feedback/insights system.
    """
    return _upsert_feedback(job_id, annotation, rating, stage, comment, removal_reason=removal_reason)


def _upsert_feedback(
    job_id: str, annotation: Annotation, rating: str, stage: str | None, comment: str | None,
    *, review_snapshot: ReviewPrecondition | None = None, projection: list[FeedbackEntry] | None = None,
    removal_reason: str | None = None,
) -> str:
    now = datetime.now(timezone.utc).isoformat()
    concept = annotation.concepts[0] if annotation.concepts else None

    identity = review_snapshot.expected_primary if review_snapshot else None
    candidate_id = identity.candidate_id if identity else None
    existing = _feedback_store.find_entry(job_id, annotation.id, candidate_id)
    prior = _candidate_feedback(annotation, candidate_id) if identity else None
    if existing:
        if removal_reason and existing.rating != "dismissed":
            existing.rating_before_removal = existing.rating
        if removal_reason:
            existing.removal_reason = removal_reason
        existing.rating = rating
        if stage:
            existing.stage = stage
        if comment is not None:
            existing.comment = comment
        existing.created_at = now

    entry = existing or FeedbackEntry(
        id=str(uuid4()),
        job_id=job_id,
        annotation_id=annotation.id,
        rating=rating,
        stage=stage,
        comment=comment or "",
        annotation_text=annotation.span.text,
        sentence_text=annotation.span.sentence_text,
        folio_iri=concept.folio_iri if concept else None,
        folio_label=concept.folio_label if concept else None,
        candidate_id=candidate_id,
        lineage=[e.model_dump() for e in annotation.lineage],
        created_at=now,
        removal_reason=removal_reason,
    )
    if review_snapshot is not None:
        entry.folio_iri = concept.folio_iri if concept else None
        entry.folio_label = concept.folio_label if concept else None
        entry.lineage = [event.model_dump() for event in annotation.lineage]
    if projection is None:
        _feedback_store.save_entry(entry)
    else:
        projection.append(entry)

    # Also update inline feedback on the annotation
    item = FeedbackItem(
        id=entry.id,
        rating=entry.rating,
        stage=entry.stage,
        comment=entry.comment,
        created_at=now,
        removal_reason=entry.removal_reason,
        rating_before_removal=entry.rating_before_removal,
        review_primary=identity,
        review_revision=review_snapshot.review_revision if review_snapshot else None,
        note_version=(prior.note_version if prior else 0) + int(
            review_snapshot is not None and comment != (prior.comment if prior else "")
        ),
    )
    others = [old for old in annotation.feedback if old is not prior and old.id != item.id] if identity else []
    annotation.feedback = [item, *others]

    return entry.id


def _candidate_feedback(tag: Annotation, candidate_id: str | None) -> FeedbackItem | None:
    return next((item for item in tag.feedback
                 if item.review_primary and item.review_primary.candidate_id == candidate_id), None)


def _save_candidate_note(
    job_id: str, tag: Annotation, identity: CandidateIdentity | None, comment: str,
    projection: list[FeedbackEntry],
) -> str:
    candidate_id = identity.candidate_id if identity else None
    concept = next((c for c in tag.concepts if candidate_id and c.candidate_id == candidate_id), None)
    if concept is None:
        raise review_conflict()
    item = _candidate_feedback(tag, candidate_id)
    if item is None:
        item = FeedbackItem(rating="note", review_primary=CandidateIdentity.model_validate(concept, from_attributes=True))
        tag.feedback.insert(0, item)
    item.comment = comment
    item.note_version += 1
    if item.rating in VALID_RATINGS:
        entry = _feedback_store.find_entry(job_id, tag.id, candidate_id) or FeedbackEntry(
            id=str(uuid4()), job_id=job_id, annotation_id=tag.id, rating=item.rating, stage=item.stage,
            annotation_text=tag.span.text, sentence_text=tag.span.sentence_text, candidate_id=candidate_id,
            folio_iri=concept.folio_iri, folio_label=concept.folio_label, created_at=item.created_at,
            lineage=[event.model_dump() for event in tag.lineage],
        )
        entry.comment = comment
        projection.append(entry)
        item.id = entry.id
    return item.id


def undo_removal_feedback(job_id: str, annotation: Annotation) -> None:
    """Give a restored tag the rating and note it had.

    A note first written after the removal stays too, with an empty rating.
    """
    item = next(iter(annotation.feedback), None)
    entry = _feedback_store.find_entry(job_id, annotation.id)
    rating = None
    if item is not None:
        rating = item.rating_before_removal if item.rating == "dismissed" else item.rating
        if rating is None and item.comment:
            rating = ""
    if rating is None:
        annotation.feedback = []
        if entry:
            _feedback_store.delete_entry(entry.id)
        return
    for record in filter(None, (item, entry)):
        record.rating = rating
        record.removal_reason = record.rating_before_removal = None
    if entry:
        _feedback_store.save_entry(entry)


@router.post("", status_code=201)
async def submit_feedback(req: FeedbackRequest, request: Request) -> dict:
    return await save_job_feedback(req.job_id, req, request, _job_store)


async def save_job_feedback(
    job_id: UUID | str, req: JobFeedbackRequest | FeedbackRequest, request: Request, store: JobStore,
    *, expected: ReviewPrecondition | None = None, note_only: bool = False,
) -> dict:
    if not note_only and req.rating not in VALID_RATINGS:
        raise HTTPException(status_code=422, detail=f"rating must be one of {VALID_RATINGS}")

    legacy_job_id = job_id if isinstance(job_id, str) else None
    if legacy_job_id is not None:
        try:
            job_id = UUID(legacy_job_id)
        except ValueError:
            raise HTTPException(status_code=422, detail="Invalid job_id format") from None
        entry_id = ""

        def rate(current: Job) -> bool:
            nonlocal entry_id
            entry_id = upsert_feedback_for_annotation(
                job_id=legacy_job_id, annotation=_feedback_annotation(current, req.annotation_id), rating=req.rating,
                stage=req.stage, comment=req.comment if "comment" in req.model_fields_set else None,
            )
            return True

        rated = await store.update_tags(job_id, tags_by_id(req.annotation_id), rate)
        if rated is not None and not rated.review_set:
            return {"id": entry_id, "status": "saved"}
    job = await store.load_to_read(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    require_review_job_write(job, request)
    if job.review_set:
        if expected is None:
            expected = await displayed_review_precondition(request)
        projection: list[FeedbackEntry] = []

        def update_feedback(current: Job) -> dict:
            require_review_job_write(current, request)
            if expected is not None and expected.layer not in (None, "annotations"):
                raise review_conflict()
            tag = _feedback_annotation(current, req.annotation_id)
            identity = expected.expected_primary if expected else None
            item = _candidate_feedback(tag, identity.candidate_id) if identity else None
            if note_only or "comment" in req.model_fields_set:
                if expected is None or expected.note_version != (item.note_version if item else 0):
                    raise HTTPException(status_code=409, detail="This note changed. Review the current note and try again.")
            if note_only:
                entry_id = _save_candidate_note(str(job_id), tag, identity, req.comment, projection)
            else:
                check_review_precondition(tag, expected)
                advance_review_revision(tag)
                comment = item.comment if item and "comment" not in req.model_fields_set else req.comment
                entry_id = _upsert_feedback(
                    str(job_id), tag, req.rating, req.stage, comment, review_snapshot=expected, projection=projection,
                )
            return {"id": entry_id, "status": "saved", "annotation": tag}

        def project_feedback() -> None:
            for entry in projection:
                _feedback_store.save_entry(entry)

        return await commit_review_operation(
            store, job_id, expected and expected.operation_id, request, update_feedback,
            after_commit=project_feedback,
        )

    raise HTTPException(status_code=404, detail="Review set not found")


def _feedback_annotation(job: Job, annotation_id: str) -> Annotation:
    for annotation in job.result.annotations:
        if annotation.id == annotation_id:
            return annotation
    raise HTTPException(status_code=404, detail="Annotation not found")


@router.get("/insights", response_model=InsightsSummary)
async def get_insights() -> InsightsSummary:
    return await _feedback_store.get_insights()


@router.get("/insights/{job_id}", response_model=InsightsSummary)
async def get_job_insights(job_id: str) -> InsightsSummary:
    return await _feedback_store.get_insights(job_id=job_id)


@router.get("/export", dependencies=[Depends(require_admin_fail_closed)])
async def export_feedback(format: str = Query("json", pattern="^(json|csv)$")) -> Response:
    """Export all feedback + lineage snapshots as JSON or CSV."""
    entries = await _feedback_store.list_all()

    if format == "csv":
        buf = io.StringIO()
        write_row = spreadsheet_csv_writer(buf)
        write_row([
            "id", "job_id", "annotation_id", "rating", "stage", "comment",
            "annotation_text", "folio_iri", "folio_label", "lineage", "created_at", "removal_reason",
        ])
        for e in entries:
            # Serialize lineage as compact JSON string within the CSV cell
            lineage_json = json.dumps(e.lineage) if e.lineage else ""
            write_row([
                e.id, e.job_id, e.annotation_id, e.rating, e.stage or "",
                e.comment, e.annotation_text, e.folio_iri or "", e.folio_label or "",
                lineage_json, e.created_at, e.removal_reason or "",
            ])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=feedback.csv"},
        )

    # JSON (default)
    data = [e.model_dump() for e in entries]
    return Response(
        content=json.dumps(data, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=feedback.json"},
    )


async def _protect_imported_feedback(job_ids: set[str]) -> None:
    for job_id in job_ids:
        try:
            job_uuid = UUID(job_id)
        except ValueError:
            continue
        job = await _job_store.load_to_read(job_uuid)
        if job and job.review_set:
            require_review_sets_on()


@router.delete("", status_code=200, dependencies=[Depends(require_admin_fail_closed)])
async def clear_all_feedback() -> dict:
    """Clear all persisted feedback."""
    if not settings.review_sets_enabled:
        await _protect_imported_feedback({entry.job_id for entry in await _feedback_store.list_all()})
    count = await _feedback_store.delete_all()
    return {"deleted": count}


@router.delete(
    "/{feedback_id}", status_code=200, dependencies=[Depends(require_admin_fail_closed)]
)
async def delete_feedback(feedback_id: str) -> dict:
    """Delete a single feedback entry."""
    if not settings.review_sets_enabled:
        try:
            entry = await _feedback_store.load(feedback_id)
        except ValueError:
            entry = None  # Still allow admins to remove an unreadable feedback record.
        if entry:
            await _protect_imported_feedback({entry.job_id})
    deleted = await _feedback_store.delete(feedback_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Feedback entry not found")
    return {"deleted": 1}
