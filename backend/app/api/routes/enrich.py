from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sse_starlette.sse import EventSourceResponse

from app.api.auth import require_annotation_request
from app.api.review_access import (
    ReviewCapability,
    ReviewPrecondition,
    advance_review_revision,
    commit_review_operation,
    request_operation_id,
    check_review_precondition,
    displayed_review_precondition,
    require_review_job_write,
    review_capability,
    review_conflict,
    review_swap_index,
)
from app.models.annotation import Annotation, StageEvent
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus, ReviewOperation
from app.pipeline.orchestrator import PipelineOrchestrator, TaskLLMs
from app.services import insights_client
from app.services.ingestion.registry import detect_format, ingest_with_notices
from app.services.post_job import flow as post_job_flow
from app.services.proposition.source import (
    job_source_uri,
    stamped_propositions,
    validate_source_uri,
)
from app.services.streaming.sse import job_event_stream
from app.storage.job_json import dump_job
from app.storage.job_store import JobStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/enrich", tags=["enrich"])

_job_store = JobStore()


class EnrichRequest(BaseModel):
    content: str
    format: str | None = None
    filename: str | None = None
    # Which ontology to enrich against (default FOLIO). Validated against the
    # enabled set so an unknown/disabled id is rejected deterministically rather
    # than falling through to a registry miss deep in the pipeline.
    ontology: str = "folio"
    # Optional per-request LLM configuration
    llm_provider: str | None = None
    llm_model: str | None = None
    api_key: str | None = None
    # Optional canonical URI of the source document. When present it seeds the
    # proposition content IRIs shared with folio-insights; otherwise a
    # deterministic urn:sha256: URI of the canonical text is used.
    source_uri: str | None = None
    # The notices that /enrich/extract returned with this text, kept with the job.
    # A long scan can name thousands of pages, and a refused notice would refuse the run.
    notices: list[Annotated[str, Field(max_length=100_000)]] = Field(default_factory=list, max_length=10)
    # Post-job flow (None = use the server default from settings):
    # wait for a human review after the pipeline finishes, and/or push the
    # job's propositions record to folio-insights (after review, if any).
    review_before_continuing: bool | None = None
    push_to_insights: bool | None = None

    @field_validator("source_uri")
    @classmethod
    def _validate_source_uri(cls, v: str | None) -> str | None:
        return validate_source_uri(v)

    @field_validator("ontology")
    @classmethod
    def _validate_ontology(cls, v: str) -> str:
        # Validate against the registry (single source of truth) — an id present in
        # settings.enabled_ontologies but with no spec is not actually loadable.
        from app.services.ontology.registry import get_registry
        reg = get_registry()
        if not v:
            return reg.default_id
        if not reg.has(v):
            raise ValueError(
                f"Unknown or disabled ontology '{v}'. Enabled: {reg.enabled_ids()}"
            )
        return v


def _get_llm_for_request(req: EnrichRequest):
    """Create an LLM provider from request params or fall back to settings."""
    from app.config import settings
    from app.services.llm.registry import REQUIRES_API_KEY, get_provider
    from app.api.routes.settings import _get_api_key_for_provider
    from app.models.llm_models import LLMProviderType

    provider_name = req.llm_provider or settings.llm_provider
    model = req.llm_model or settings.llm_model

    # Normalize provider name to enum
    try:
        normalized = provider_name.replace("-", "_")
        if normalized == "lm_studio":
            normalized = "lmstudio"
        provider_type = LLMProviderType(normalized)
    except ValueError:
        logger.warning("Unknown provider %s — LLM stages will be skipped", provider_name)
        return None

    api_key = _get_api_key_for_provider(provider_type, req.api_key)

    if REQUIRES_API_KEY.get(provider_type, True) and not api_key:
        logger.info("No API key for %s — LLM stages will be skipped", provider_name)
        return None

    try:
        return get_provider(provider_type, api_key=api_key, model=model)
    except Exception:
        logger.warning("Failed to create LLM provider %s", provider_name, exc_info=True)
        return None


def push_permitted(request: Request) -> bool:
    """Whether this caller may make enrich push into the shared insights corpus.

    A push spends the operator's insights token, so it needs the same
    annotation access as gold writes: open in local mode (no tokens, no
    Cloudflare Access), otherwise Cloudflare Access, X-Annotation-Token /
    X-Admin-Token, or the browser's annotation-access cookie (same-origin).
    """
    try:
        require_annotation_request(request)
    except HTTPException:
        return False
    return True


def _require_push_access(request: Request) -> None:
    if not push_permitted(request):
        raise HTTPException(status_code=403, detail=post_job_flow.PUSH_ACCESS_MESSAGE)


@router.post("", status_code=202)
async def create_enrichment(req: EnrichRequest, request: Request) -> dict:
    # Check concurrent job limit
    from app.config import settings as app_settings
    active = await _job_store.count_active()
    if active >= app_settings.max_concurrent_jobs:
        raise HTTPException(
            status_code=429,
            detail=f"Too many concurrent jobs ({active}/{app_settings.max_concurrent_jobs}). Try again later.",
        )

    if req.ontology == "both":
        from app.services.ontology.registry import get_registry

        registry = get_registry()
        for oid in ("folio", "canon"):
            try:
                await asyncio.to_thread(registry.get_service(oid)._get_folio)
            except Exception as exc:
                name = registry.get_spec(oid).display_name
                logger.warning("Cannot start union: %s unavailable", name, exc_info=True)
                raise HTTPException(
                    status_code=503,
                    detail=f"Cannot enrich against both: {name} is unavailable.",
                ) from exc

    # An explicit push request needs annotation access; the server push
    # default silently does not apply to callers without it.
    can_push = push_permitted(request)
    if req.push_to_insights and not can_push:
        raise HTTPException(status_code=403, detail=post_job_flow.PUSH_ACCESS_MESSAGE)

    fmt = req.format or detect_format(req.filename, req.content).value
    doc = DocumentInput(
        content=req.content, format=fmt, filename=req.filename,
        ontology=req.ontology, source_uri=req.source_uri, notices=req.notices,
    )
    job = Job(
        input=doc,
        post_job=post_job_flow.initial_state(
            req.review_before_continuing, req.push_to_insights, push_allowed=can_push,
        ),
    )
    if req.ontology == "both":
        PipelineOrchestrator.stamp_ontology(job)
    await _job_store.save(job)

    # Build pipeline with per-task LLMs (task-specific overrides > request > global)
    fallback_llm = _get_llm_for_request(req)
    task_llms = TaskLLMs.from_settings(
        fallback=fallback_llm,
        provider=req.llm_provider or app_settings.llm_provider,
        model=req.llm_model or app_settings.llm_model,
    )
    orchestrator = PipelineOrchestrator(_job_store, llm=fallback_llm, task_llms=task_llms)

    # Run pipeline in background
    asyncio.create_task(orchestrator.run(job))
    return {
        "job_id": str(job.id),
        "status": job.status.value,
        "post_job": job.post_job.model_dump(mode="json") if job.post_job else None,
    }


class ExtractRequest(BaseModel):
    content: str
    format: str | None = None
    filename: str | None = None


@router.post("/extract")
async def extract_text(req: ExtractRequest) -> dict:
    """Decode an uploaded document (e.g. base64 PDF/DOCX) into plain text.

    Used by the frontend so the editor shows readable text instead of the
    raw base64 blob after a binary file is uploaded. ``notices`` is there only
    when parts of the document gave no text, with a sentence for each.
    """
    fmt = req.format or detect_format(req.filename, req.content).value
    doc = DocumentInput(content=req.content, format=fmt, filename=req.filename)
    try:
        # Reading a large PDF takes seconds of CPU, so keep it off the event loop.
        text, _, notices = await asyncio.to_thread(ingest_with_notices, doc)
    except Exception as exc:  # noqa: BLE001 — surface a clean error to the UI
        logger.warning("Text extraction failed for %s", req.filename, exc_info=True)
        raise HTTPException(status_code=422, detail=f"Could not extract text: {exc}") from exc
    return {"text": text, "format": fmt, "filename": req.filename, **({"notices": notices} if notices else {})}


@router.get("/branches")
async def list_branches() -> dict:
    """Return all non-excluded FOLIO branches with colors and concept counts."""
    from app.services.folio.folio_service import FolioService

    service = FolioService.get_instance()
    branches = service.get_all_branches()
    return {"branches": branches, "total": len(branches)}


@router.get("/push-access")
async def get_push_access(request: Request) -> dict:
    """Whether this browser may request pushes to folio-insights (no secrets)."""
    return {
        "push_allowed": push_permitted(request),
        "insights_configured": insights_client.is_configured(),
    }


def get_job_store() -> JobStore:
    """The job store shared by the enrich routes and their companions.

    Read at call time (not bound at import) so tests that swap
    ``_job_store`` affect every route that goes through this accessor.
    """
    return _job_store


async def read_job_or_404(job_id: UUID) -> Job:
    """Access check for job-scoped requests: the job id is the capability.

    Do not save the result. Another request can change the job in the meantime.
    """
    job = await get_job_store().load_to_read(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


async def load_job_for_write(job_id: UUID, request: Request) -> Job:
    """Check that *request* may change the job. The store's own load makes the change."""
    job = await read_job_or_404(job_id)
    require_review_job_write(job, request)
    return job


class JobResponse(Job):
    review_operations: dict[str, ReviewOperation] = Field(exclude=True)
    retired_review_operations: dict[str, ReviewOperation] = Field(exclude=True)
    review_capability: ReviewCapability | None = Field(
        default=None, exclude_if=lambda value: value is None,
    )


def _job_response_json(job: Job, capability: ReviewCapability | None) -> str:
    payload = JobResponse.model_validate(job, from_attributes=True)
    payload.review_capability = capability
    return dump_job(payload)


@router.get("/{job_id}", response_model=JobResponse)
async def get_enrichment(job_id: UUID, request: Request) -> Response:
    job = await read_job_or_404(job_id)
    capability = review_capability(job, request)
    # A long document's job takes seconds to serialize, so keep it off the event loop.
    return Response(
        content=await asyncio.to_thread(_job_response_json, job, capability),
        media_type="application/json",
        headers={"Cache-Control": "private, no-store"} if capability is not None else None,
    )


@router.get("/{job_id}/propositions/{proposition_ref:path}")
async def get_proposition(job_id: UUID, proposition_ref: str) -> dict:
    """Look up propositions by legacy uuid5 id or by shared content IRI.

    A content IRI identifies a (source, span) pair, so several propositions of
    different types can share it; the response is always a list.
    """
    job = await read_job_or_404(job_id)
    source_uri = job_source_uri(job)
    matches = [
        proposition
        for proposition in stamped_propositions(job, source_uri)
        if proposition_ref in (proposition.id, proposition.content_iri)
    ]
    if not matches:
        raise HTTPException(status_code=404, detail="Proposition not found")
    return {
        "source_uri": source_uri,
        "propositions": [p.model_dump(mode="json") for p in matches],
    }


@router.get("/{job_id}/annotations/{annotation_id}/lineage")
async def get_annotation_lineage(job_id: UUID, annotation_id: str) -> dict:
    job = await read_job_or_404(job_id)
    for ann in job.result.annotations:
        if ann.id == annotation_id:
            return {
                "annotation_id": annotation_id,
                "lineage": [e.model_dump() for e in ann.lineage],
                "sentence_text": ann.span.sentence_text,
            }
    raise HTTPException(status_code=404, detail="Annotation not found")


class PromoteRequest(BaseModel):
    concept_index: int


class CascadePromoteRequest(BaseModel):
    old_iri: str
    new_iri: str
    annotation_ids: list[str] | None = None


def _promote_class_tag(ann: Annotation, index: int, *, review_set: bool, cascade: bool = False) -> None:
    if review_set:
        ann.reviewer_verdict = "swapped"
        ann.state = "confirmed"
        ann.dismissed_at = None
    old_primary, promoted = ann.concepts[0], ann.concepts[index]
    ann.concepts[0], ann.concepts[index] = promoted, old_primary
    if not review_set:
        promoted.state = "confirmed"
        old_primary.state = "backup"
    prefix = "Cascade: promoted" if cascade else "Promoted"
    ann.lineage.append(StageEvent(
        stage="user",
        action="user_promotion",
        detail=f"{prefix} '{promoted.folio_label}' over '{old_primary.folio_label}'",
    ))


def _annotation_or_404(job: Job, annotation_id: str) -> Annotation:
    for ann in job.result.annotations:
        if ann.id == annotation_id:
            return ann
    raise HTTPException(status_code=404, detail="Annotation not found")


class BatchReviewPreconditions(BaseModel):
    expected_tags: dict[str, ReviewPrecondition]


async def displayed_batch_preconditions(request: Request) -> dict[str, ReviewPrecondition]:
    try:
        return BatchReviewPreconditions.model_validate(await request.json()).expected_tags
    except ValueError:
        raise review_conflict() from None


def _check_review_batch(tags: list[Annotation], expected: dict[str, ReviewPrecondition]) -> None:
    if expected.keys() != {tag.id for tag in tags}:
        raise review_conflict()
    for tag in tags:
        check_review_precondition(tag, expected[tag.id])


def _dismiss_annotation(ann: Annotation, now: str, *, bulk: bool = False) -> None:
    prev_state = ann.state
    ann.state = "rejected"
    ann.dismissed_at = now
    ann.lineage.append(StageEvent(
        stage="user",
        action="user_rejected",
        detail="Bulk dismissed as false positive" if bulk else f"Dismissed as false positive (was '{prev_state}')",
    ))


def _restore_annotation(ann: Annotation, *, preserve_feedback: bool = False) -> None:
    ann.state = "confirmed"
    ann.dismissed_at = None
    if not preserve_feedback:
        ann.feedback = []
    ann.lineage.append(StageEvent(stage="user", action="user_restored", detail="Restored from dismissed state"))


async def apply_class_review(
    job_id: UUID,
    annotation_id: str,
    action: Literal["confirm", "reject", "promote", "restore"],
    expected: ReviewPrecondition | None,
    request: Request,
) -> dict:
    def mutate(job: Job) -> dict:
        ann = _annotation_or_404(job, annotation_id)
        check_review_precondition(ann, expected)
        result = {"annotation": ann}
        if action == "promote":
            index = review_swap_index(ann, expected.candidate_id)
            if index == 0:
                result.update(status="already_primary", annotation=ann)
                return result
            _promote_class_tag(ann, index, review_set=True)
            result.update(
                status="promoted", annotation_id=annotation_id,
                promoted_iri=ann.concepts[0].folio_iri, demoted_iri=ann.concepts[index].folio_iri,
            )
        elif action == "confirm":
            ann.state = "confirmed"
            ann.dismissed_at = None
            ann.reviewer_verdict = "confirmed"
        elif action == "reject":
            if ann.state == "rejected" and ann.reviewer_verdict == "rejected":
                result.update(status="already_rejected", annotation=ann)
                return result
            _dismiss_annotation(ann, datetime.now(timezone.utc).isoformat())
            ann.reviewer_verdict = "rejected"
            result["status"] = "rejected"
        else:
            if ann.state != "rejected":
                result.update(status="not_rejected", current_state=ann.state)
                return result
            _restore_annotation(ann, preserve_feedback=True)
            if ann.reviewer_verdict == "rejected":
                ann.reviewer_verdict = "unreviewed"
            result.update(status="restored", annotation_id=annotation_id)
        advance_review_revision(ann)
        return result

    return await commit_review_operation(
        _job_store, job_id, expected and expected.operation_id, request, mutate,
    )


@router.post("/{job_id}/annotations/{annotation_id}/promote")
async def promote_concept(job_id: UUID, annotation_id: str, req: PromoteRequest, request: Request) -> dict:
    """Promote a backup concept to primary (index 0)."""
    if (await load_job_for_write(job_id, request)).review_set:
        return await apply_class_review(
            job_id, annotation_id, "promote", await displayed_review_precondition(request), request,
        )

    result = {"status": "already_primary"}

    def promote(job: Job) -> bool:
        ann = _annotation_or_404(job, annotation_id)
        index = req.concept_index
        if not 0 <= index < len(ann.concepts):
            raise HTTPException(status_code=400, detail="Invalid concept_index")
        if index == 0:
            return False
        _promote_class_tag(ann, index, review_set=False)
        result.update(
            status="promoted",
            annotation_id=annotation_id,
            promoted_iri=ann.concepts[0].folio_iri,
            demoted_iri=ann.concepts[index].folio_iri,
        )
        return True

    if await _job_store.update(job_id, promote) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.post("/{job_id}/cascade-promote")
async def cascade_promote(job_id: UUID, req: CascadePromoteRequest, request: Request) -> dict:
    """Promote a backup concept across all annotations sharing the old primary IRI."""
    job = await load_job_for_write(job_id, request)
    expected = await displayed_batch_preconditions(request) if job.review_set else {}
    id_filter = set(req.annotation_ids) if req.annotation_ids is not None else None
    updated = 0
    revisions = {}

    def mutate(job: Job) -> bool:
        nonlocal updated
        require_review_job_write(job, request)
        targets = []
        for ann in job.result.annotations:
            if not ann.concepts or ann.concepts[0].folio_iri != req.old_iri:
                continue
            if id_filter is not None and ann.id not in id_filter:
                continue
            for index, candidate in enumerate(ann.concepts[1:], start=1):
                if candidate.folio_iri == req.new_iri:
                    targets.append((ann, index))
                    break
        if job.review_set:
            _check_review_batch([ann for ann, _ in targets], expected)
        for ann, index in targets:
            if job.review_set:
                index = review_swap_index(ann, expected[ann.id].candidate_id)
                if index == 0 or ann.concepts[index].folio_iri != req.new_iri:
                    raise review_conflict()
            _promote_class_tag(ann, index, review_set=bool(job.review_set), cascade=True)
            if job.review_set:
                advance_review_revision(ann)
                revisions[ann.id] = ann.review_revision
            updated += 1
        return updated > 0

    def apply_change(current: Job) -> dict:
        mutate(current)
        return {"status": "cascade_complete", "updated_count": updated, "tag_review_revisions": revisions}

    if job.review_set:
        return await commit_review_operation(
            _job_store, job_id, await request_operation_id(request), request, apply_change,
        )
    if await _job_store.update(job_id, mutate) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"status": "cascade_complete", "updated_count": updated}


class BulkRejectRequest(BaseModel):
    folio_iri: str
    comment: str = ""


@router.post("/{job_id}/annotations/{annotation_id}/reject")
async def reject_annotation(
    job_id: UUID, annotation_id: str, request: Request,
) -> dict:
    """Dismiss an annotation as a false positive (set state to rejected)."""
    from app.api.routes.feedback import upsert_feedback_for_annotation

    if (await load_job_for_write(job_id, request)).review_set:
        return await apply_class_review(
            job_id, annotation_id, "reject", await displayed_review_precondition(request), request,
        )

    result = {"status": "already_rejected"}

    def reject(job: Job) -> bool:
        ann = _annotation_or_404(job, annotation_id)
        if ann.state == "rejected":
            return False
        _dismiss_annotation(ann, datetime.now(timezone.utc).isoformat())
        upsert_feedback_for_annotation(
            job_id=str(job_id), annotation=ann, rating="dismissed", comment="Removed as false positive",
        )
        primary_iri = ann.concepts[0].folio_iri if ann.concepts else None
        same_iri_count = 0
        if primary_iri:
            same_iri_count = sum(
                1 for a in job.result.annotations
                if a.id != annotation_id and a.state != "rejected" and a.concepts
                and a.concepts[0].folio_iri == primary_iri
            )
        result.update(
            status="rejected",
            annotation_id=annotation_id,
            same_concept_count=same_iri_count,
            folio_iri=primary_iri,
        )
        return True

    if await _job_store.update(job_id, reject) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.post("/{job_id}/annotations/{annotation_id}/restore")
async def restore_annotation(job_id: UUID, annotation_id: str, request: Request) -> dict:
    """Restore a dismissed annotation (set state back to confirmed)."""
    from app.api.routes.feedback import remove_feedback_for_annotation

    if (await load_job_for_write(job_id, request)).review_set:
        return await apply_class_review(
            job_id, annotation_id, "restore", await displayed_review_precondition(request), request,
        )

    result = {}

    def restore(job: Job) -> bool:
        ann = _annotation_or_404(job, annotation_id)
        if ann.state != "rejected":
            result.update(status="not_rejected", current_state=ann.state)
            return False
        _restore_annotation(ann)
        remove_feedback_for_annotation(str(job_id), annotation_id)
        result.update(status="restored", annotation_id=annotation_id)
        return True

    if await _job_store.update(job_id, restore) is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@router.post("/{job_id}/annotations/bulk-reject")
async def bulk_reject_annotations(job_id: UUID, req: BulkRejectRequest, request: Request) -> dict:
    """Dismiss all annotations sharing the same primary FOLIO IRI."""
    from app.api.routes.feedback import upsert_feedback_for_annotation

    job = await load_job_for_write(job_id, request)
    review_set = bool(job.review_set)
    expected = await displayed_batch_preconditions(request) if review_set else {}
    now = datetime.now(timezone.utc).isoformat()
    rejected_ids = []
    revisions = {}

    def dismiss(job: Job) -> bool:
        require_review_job_write(job, request)
        targets = []
        for ann in job.result.annotations:
            if ann.state == "rejected" and (not review_set or ann.reviewer_verdict == "rejected"):
                continue
            if not ann.concepts or ann.concepts[0].folio_iri != req.folio_iri:
                continue
            targets.append(ann)
        if review_set:
            _check_review_batch(targets, expected)
        for ann in targets:
            _dismiss_annotation(ann, now, bulk=True)
            if review_set:
                ann.reviewer_verdict = "rejected"
                advance_review_revision(ann)
                revisions[ann.id] = ann.review_revision
            else:
                upsert_feedback_for_annotation(
                    job_id=str(job_id), annotation=ann, rating="dismissed", comment="Bulk removed as false positive",
                )
            rejected_ids.append(ann.id)
        return bool(rejected_ids)

    if review_set:
        def apply_change(current: Job) -> dict:
            dismiss(current)
            return {
                "status": "bulk_rejected", "updated_count": len(rejected_ids),
                "rejected_ids": rejected_ids, "tag_review_revisions": revisions,
            }

        return await commit_review_operation(
            _job_store, job_id, await request_operation_id(request), request, apply_change,
        )
    if await _job_store.update(job_id, dismiss) is None:
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "status": "bulk_rejected",
        "updated_count": len(rejected_ids),
        "rejected_ids": rejected_ids,
    }


@router.get("/{job_id}/stream")
async def stream_enrichment(job_id: UUID):
    if not _job_store.exists(job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    return EventSourceResponse(job_event_stream(job_id, _job_store))


# ── Post-job flow: review gate and push to folio-insights ─────────────────
# Ordinary jobs use the job id as a capability for reads and review changes.
# Anything that starts a push (a push request at submission, PATCH
# turning push on, POST insights-push) also needs annotation access.


class PostJobOverride(BaseModel):
    review_before_continuing: bool | None = None
    push_to_insights: bool | None = None


def _post_job_payload(job: Job, request: Request) -> dict:
    state = post_job_flow.effective_state(job)
    return {
        "job_id": str(job.id),
        "job_status": job.status.value,
        "legacy": job.post_job is None,
        "push_in_flight": post_job_flow.is_push_in_flight(job.id),
        "insights_configured": insights_client.is_configured(),
        "push_allowed": push_permitted(request),
        "post_job": state.model_dump(mode="json"),
    }


def _post_job_http_error(exc: post_job_flow.PostJobError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.get("/{job_id}/post-job")
async def get_post_job(job_id: UUID, request: Request) -> dict:
    try:
        job = await post_job_flow.read_state(get_job_store(), job_id)
    except post_job_flow.PostJobError as exc:
        raise _post_job_http_error(exc) from exc
    return _post_job_payload(job, request)


async def _review_set_post_job_write(job_id: UUID, request: Request, prepare) -> dict:
    store = get_job_store()
    push_due = False

    def mutate(current: Job) -> dict:
        nonlocal push_due
        try:
            state, push_due = prepare(current)
        except post_job_flow.PostJobError as exc:
            raise _post_job_http_error(exc) from exc
        if state is not None:
            state.revision += 1
            current.post_job = state
        return _post_job_payload(current, request)

    operation_id = await request_operation_id(request)
    async with post_job_flow.job_lock(job_id):  # A reader must not see the push before it is scheduled.
        result = await commit_review_operation(store, job_id, operation_id, request, mutate)
        if push_due:
            post_job_flow.schedule_push(store, job_id)
    return result


@router.patch("/{job_id}/post-job")
async def override_post_job(job_id: UUID, req: PostJobOverride, request: Request) -> dict:
    """Change this job's review / push choice (before, at or after completion)."""
    job = await load_job_for_write(job_id, request)
    if job.review_set:
        return await _review_set_post_job_write(job_id, request, lambda current: post_job_flow.prepare_override(
            current, req.review_before_continuing, req.push_to_insights, push_allowed=push_permitted(request),
        ))
    try:
        job = await post_job_flow.apply_override(
            get_job_store(), job_id, req.review_before_continuing, req.push_to_insights,
            push_allowed=push_permitted(request),
        )
    except post_job_flow.PostJobError as exc:
        raise _post_job_http_error(exc) from exc
    return _post_job_payload(job, request)


@router.post("/{job_id}/review/complete")
async def complete_job_review(job_id: UUID, request: Request) -> dict:
    job = await load_job_for_write(job_id, request)
    if job.review_set:
        return await _review_set_post_job_write(job_id, request, post_job_flow.prepare_completion)
    try:
        job = await post_job_flow.complete_review(get_job_store(), job_id)
    except post_job_flow.PostJobError as exc:
        raise _post_job_http_error(exc) from exc
    return _post_job_payload(job, request)


@router.post("/{job_id}/insights-push")
async def retry_job_push(job_id: UUID, request: Request) -> dict:
    """Retry a failed, not-configured or interrupted push (409 otherwise).

    To request a push for the first time, PATCH post-job with push_to_insights.
    """
    job = await load_job_for_write(job_id, request)
    _require_push_access(request)
    if job.review_set:
        return await _review_set_post_job_write(job_id, request, post_job_flow.prepare_queued_retry)
    try:
        job = await post_job_flow.retry_push(get_job_store(), job_id)
    except post_job_flow.PostJobError as exc:
        raise _post_job_http_error(exc) from exc
    return _post_job_payload(job, request)
