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
    check_review_precondition,
    require_review_job_write,
)
from app.api.routes.enrich import (
    apply_class_review,
    get_job_store,
    load_job_for_write,
    load_job_or_404,
)
from app.api.routes.feedback import JobFeedbackRequest, save_job_feedback
from app.config import settings
from app.models.annotation import Annotation, Individual, PropertyAnnotation, PropertyCandidate
from app.models.job import Job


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
    return await apply_class_review(job_id, annotation_id, "confirm", req)


Layer = Literal["properties", "individuals"]
Action = Literal["confirm", "reject", "restore", "swap"]


class LayerReviewRequest(ReviewPrecondition):
    concept_index: int | None = None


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
    return (chosen.folio_iri if chosen else None, old_primary.folio_iri if old_primary else None)


def _layer_review_endpoint(layer: Layer, action: Action):
    async def apply(job_id: UUID, tag_id: str, request: Request, req: LayerReviewRequest | None = None) -> dict:
        response = {}

        def mutate(job: Job) -> bool:
            if not job.review_set or not settings.review_sets_enabled:
                raise HTTPException(status_code=404, detail="Not Found")
            require_review_job_write(job, request)
            tag = next((tag for tag in getattr(job.result, layer) if tag.id == tag_id), None)
            if tag is None:
                raise HTTPException(status_code=404, detail="Tag not found")
            check_review_precondition(tag, req)
            response["annotation"] = tag
            if action == "restore":
                if tag.state != "rejected":
                    response.update(status="not_rejected", current_state=tag.state)
                    return False
                tag.state = tag.review_state_before_reject if tag.reviewer_verdict == "rejected" else "confirmed"
                tag.review_state_before_reject = None
                if tag.reviewer_verdict == "rejected":
                    tag.reviewer_verdict = "unreviewed"
                response["status"] = "restored"
            elif action == "reject":
                if tag.state == "rejected" and tag.reviewer_verdict == "rejected":
                    response["status"] = "already_rejected"
                    return False
                tag.review_state_before_reject = tag.state
                tag.state = tag.reviewer_verdict = "rejected"
                response["status"] = "rejected"
            else:
                if action == "swap":
                    index = req.concept_index
                    if index == 0:
                        response["status"] = "already_primary"
                        return False
                    if index is None or not 1 <= index <= len(tag.alternates or []):
                        raise HTTPException(status_code=400, detail="Invalid concept_index")
                    promoted, demoted = _swap_candidate(tag, index - 1)
                    tag.reviewer_verdict = "swapped"
                    response.update(status="promoted", promoted_iri=promoted, demoted_iri=demoted)
                else:
                    tag.reviewer_verdict = "confirmed"
                tag.state = "confirmed"
                tag.review_state_before_reject = None
            advance_review_revision(tag)
            response["annotation_id"] = tag.id
            return True

        if await get_job_store().update(job_id, mutate) is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return response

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
    pass


@router.post("/enrich/{job_id}/feedback", status_code=201)
async def submit_review_feedback(job_id: UUID, request: Request, req: ReviewFeedbackRequest) -> dict:
    return await save_job_feedback(job_id, req, request, get_job_store(), expected=req)


@router.get("/enrich/{job_id}/review-export")
async def export_review(job_id: UUID) -> JSONResponse:
    job = await load_job_or_404(job_id)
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
        original: dict,
    ) -> dict:
        return {
            **identity,
            "tag_id": tag.id,
            "span": {"start": tag.span.start, "end": tag.span.end, "text": tag.span.text},
            "layer": layer,
            "final_concept_iri": iri,
            "final_concept_label": label,
            "reviewer_verdict": tag.reviewer_verdict,
            "original_record": original,
        }

    def original_record(tag: Annotation | PropertyAnnotation | Individual) -> dict:
        if job.review_set:
            candidates = tag.review_original_candidates or ()
        elif isinstance(tag, Annotation):
            candidates = tag.review_original_concepts or tag.concepts
        else:
            return tag.model_dump(mode="json", exclude={"reviewer_verdict"})
        records = [candidate.model_dump(mode="json") if candidate is not None else None for candidate in candidates]
        return {"primary": records[0] if records else None, "backups": records[1:]}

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
        tags.append(row(
            tag, "individual", link.folio_iri if link else None,
            (link.folio_label or tag.name) if link else ("No class" if job.review_set else tag.name),
            original_record(tag),
        ))
    tags.sort(key=lambda tag: tag["span"]["start"])
    return JSONResponse(
        {**identity, "tags": tags},
        headers={"Content-Disposition": f'attachment; filename="review-{job.id}.json"'},
    )
