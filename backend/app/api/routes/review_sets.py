from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette._utils import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.review_access import (
    ReviewPrecondition,
    advance_review_revision,
    authorize_review_operation,
    commit_review_operation,
    require_displayed_review_revision,
    check_review_precondition,
    require_review_candidates,
    require_review_job_write,
    review_swap_index,
)
from app.api.routes.enrich import (
    apply_class_review,
    get_job_store,
    load_job_for_write,
    read_job_or_404,
)
from app.api.routes.feedback import JobFeedbackRequest, save_job_feedback
from app.config import settings
from app.models.annotation import Annotation, Individual, PropertyAnnotation, PropertyCandidate
from app.models.job import Job
from app.services.review_candidates import candidate_id_at


router = APIRouter(tags=["review sets"])


class ReviewSetAvailabilityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.paths = [route.path_regex for route in router.routes if isinstance(route, APIRoute)]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not settings.review_sets_enabled:
            path = get_route_path(scope).rstrip("/")
            if any(pattern.fullmatch(path) for pattern in self.paths):
                await JSONResponse({"detail": "Not Found"}, status_code=404)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@router.get("/review-sets")
async def list_review_sets(request: Request) -> list[dict[str, str]]:
    return getattr(request.app.state, "review_sets", [])


@router.post("/enrich/{job_id}/annotations/{annotation_id}/confirm")
async def confirm_review_annotation(
    job_id: UUID, annotation_id: str, request: Request, req: ReviewPrecondition | None = None,
) -> dict:
    """Confirm the displayed concept of an imported review tag."""
    job = await load_job_for_write(job_id, request)
    if not job.review_set:
        raise HTTPException(status_code=404, detail="Review set not found")
    return await apply_class_review(job_id, annotation_id, "confirm", req, request)


@router.post("/enrich/{job_id}/annotations/{annotation_id}/swap")
async def swap_review_annotation(
    job_id: UUID, annotation_id: str, request: Request, req: ReviewPrecondition | None = None,
) -> dict:
    job = await load_job_for_write(job_id, request)
    if not job.review_set:
        raise HTTPException(status_code=404, detail="Review set not found")
    return await apply_class_review(job_id, annotation_id, "promote", req, request)


Layer = Literal["properties", "individuals"]
Action = Literal["confirm", "reject", "restore", "swap"]


def _swap_candidate(tag: PropertyAnnotation | Individual, index: int) -> tuple[str | None, str | None]:
    if isinstance(tag, PropertyAnnotation):
        old_primary = tag.primary_candidate
        chosen = tag.alternates[index]
        tag.alternates[index] = old_primary
        for field in PropertyCandidate.model_fields:
            setattr(tag, field, getattr(chosen, field))
    else:
        old_primary = tag.primary_class_link
        chosen = tag.alternates[index]
        tag.alternates[index] = old_primary
        tag.class_links[:int(old_primary is not None)] = [chosen] if chosen is not None else []
        tag.review_no_primary_class = chosen is None and bool(tag.class_links)
        slot = index + 1
        null_ids = tag.review_null_candidate_ids
        old_null, chosen_null = null_ids.pop(0, None), null_ids.pop(slot, None)
        if old_null is not None:
            null_ids[slot] = old_null
        if chosen_null is not None:
            null_ids[0] = chosen_null
    return (chosen.folio_iri if chosen else None, old_primary.folio_iri if old_primary else None)


def _layer_review_endpoint(layer: Layer, action: Action):
    async def apply(job_id: UUID, tag_id: str, request: Request, req: ReviewPrecondition | None = None) -> dict:
        def mutate(job: Job) -> dict:
            if not job.review_set or not settings.review_sets_enabled:
                raise HTTPException(status_code=404, detail="Not Found")
            require_review_job_write(job, request)
            tag = next((tag for tag in getattr(job.result, layer) if tag.id == tag_id), None)
            if tag is None:
                raise HTTPException(status_code=404, detail="Tag not found")
            check_review_precondition(tag, req)
            response = {"annotation": tag}
            if action == "restore":
                if tag.state != "rejected":
                    response.update(status="not_rejected", current_state=tag.state)
                    return response
                tag.state = tag.review_state_before_reject if tag.reviewer_verdict == "rejected" else "confirmed"
                tag.review_state_before_reject = None
                if tag.reviewer_verdict == "rejected":
                    tag.reviewer_verdict = "unreviewed"
                response["status"] = "restored"
            elif action == "reject":
                if tag.state == "rejected" and tag.reviewer_verdict == "rejected":
                    response["status"] = "already_rejected"
                    return response
                tag.review_state_before_reject = tag.state
                tag.state = tag.reviewer_verdict = "rejected"
                response["status"] = "rejected"
            else:
                if action == "swap":
                    index = review_swap_index(tag, req.candidate_id)
                    if index == 0:
                        response["status"] = "already_primary"
                        return response
                    promoted, demoted = _swap_candidate(tag, index - 1)
                    tag.reviewer_verdict = "swapped"
                    response.update(status="promoted", promoted_iri=promoted, demoted_iri=demoted)
                else:
                    tag.reviewer_verdict = "confirmed"
                tag.state = "confirmed"
                tag.review_state_before_reject = None
            advance_review_revision(tag)
            response["annotation_id"] = tag.id
            return response

        return await commit_review_operation(
            get_job_store(), job_id, req and req.operation_id, request, mutate,
        )

    return apply


for layer in ("properties", "individuals"):
    for action in ("confirm", "reject", "restore", "swap"):
        router.add_api_route(
            f"/enrich/{{job_id}}/{layer}/{{tag_id}}/{action}",
            _layer_review_endpoint(layer, action),
            methods=["POST"],
            name=f"{action}_{layer}_review_tag",
        )


class ReviewFeedbackRequest(JobFeedbackRequest, ReviewPrecondition):
    rating: str = ""
    note_only: bool = False


@router.post("/enrich/{job_id}/feedback", status_code=201)
async def submit_review_feedback(job_id: UUID, request: Request, req: ReviewFeedbackRequest) -> dict:
    return await save_job_feedback(job_id, req, request, get_job_store(), expected=req, note_only=req.note_only)


@router.post("/enrich/{job_id}/review-operations/{op_id}/cancel")
async def cancel_review_operation(job_id: UUID, op_id: UUID, request: Request) -> dict:
    operation = await get_job_store().settle_review_operation(
        job_id, op_id, lambda job: authorize_review_operation(job, request),
    )
    if operation is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return operation.model_dump(exclude={"request_digest"}, exclude_none=True)


@router.get("/enrich/{job_id}/review-export")
async def export_review(job_id: UUID, revision: str | None = None) -> JSONResponse:
    job = await read_job_or_404(job_id)
    require_review_candidates(job)
    require_displayed_review_revision(job, revision)
    identity = {
        "job_id": str(job.id),
        "document_id": str(
            job.result.metadata.get("document_id")
            or (job.input and job.input.source_uri)
            or job.id
        ),
    }

    def row(
        tag: Annotation | PropertyAnnotation | Individual,
        layer: str,
        iri: str | None,
        label: str | None,
        original: dict | None,
    ) -> dict:
        result = {
            **identity,
            "tag_id": tag.id,
            "span": {"start": tag.span.start, "end": tag.span.end, "text": tag.span.text},
            "layer": layer,
            "final_concept_iri": iri,
            "final_concept_label": label,
            "reviewer_verdict": tag.reviewer_verdict,
            "original_record": original,
        }
        if job.review_set:
            result["review_revision"] = tag.review_revision
            if original is None:
                result["original_unrecoverable"] = True
            result["final_candidate_id"] = (
                None if isinstance(tag, Annotation) and not tag.concepts else candidate_id_at(tag, 0)
            )
        return result

    def original_record(tag: Annotation | PropertyAnnotation | Individual) -> dict | None:
        if job.review_set:
            candidates = tag.review_original_candidates
            if candidates is None:
                return None
        elif isinstance(tag, Annotation):
            candidates = tag.review_original_concepts or tag.concepts
        else:
            return tag.model_dump(mode="json", exclude={"reviewer_verdict"})
        records = [candidate.model_dump(mode="json") if candidate is not None else None for candidate in candidates]
        original = {"primary": records[0] if records else None, "backups": records[1:]}
        if job.review_set and isinstance(tag, Individual) and tag.review_original_null_candidate_ids:
            original["null_candidate_ids"] = tag.review_original_null_candidate_ids
        return original

    tags = []
    for tag in job.result.annotations:
        final = tag.concepts[0] if tag.concepts else None
        tags.append(row(
            tag, "class", final.folio_iri if final else None,
            (final.folio_label or final.concept_text) if final else None,
            original_record(tag),
        ))
    for tag in job.result.properties:
        tags.append(row(
            tag, "property", tag.folio_iri, tag.folio_label or tag.property_text, original_record(tag),
        ))
    for tag in job.result.individuals:
        link = tag.primary_class_link
        label = (link.folio_label or None) if link else "No class"
        if not job.review_set:
            label = (link.folio_label if link else None) or tag.name
        tags.append(row(
            tag, "individual", link.folio_iri if link else None, label, original_record(tag),
        ))
    tags.sort(key=lambda tag: tag["span"]["start"])
    payload = {
        **identity,
        "tags": tags,
    }
    if job.review_set:
        payload["job_content"] = job.result.metadata.get("review_source")
        payload["exported_revision"] = job.review_export_revision
        payload["original_unrecoverable_count"] = sum(tag.get("original_unrecoverable", False) for tag in tags)
    return JSONResponse(
        payload,
        headers={"Content-Disposition": f'attachment; filename="review-{job.id}.json"'},
    )
