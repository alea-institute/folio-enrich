from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette._utils import get_route_path
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.review_access import (
    ReviewPrecondition,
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
from app.models.annotation import Annotation, Individual, IndividualClassLink, PropertyAnnotation, ReviewCandidate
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


def _primary_candidate(tag: PropertyAnnotation | Individual) -> ReviewCandidate:
    if isinstance(tag, PropertyAnnotation):
        primary, fallback = tag, tag.property_text
    else:
        primary, fallback = (tag.class_links[0] if tag.class_links else None), tag.name
    return ReviewCandidate(
        folio_iri=primary.folio_iri if primary else None,
        folio_label=(primary.folio_label if primary else None) or fallback,
        folio_definition=primary.folio_definition if primary else None,
        reason=tag.reason,
        sources=tag.sources,
    )


def _swap_candidate(tag: PropertyAnnotation | Individual, index: int) -> None:
    old_primary = _primary_candidate(tag)
    if tag.review_original_candidates is None:
        tag.review_original_candidates = [old_primary, *tag.alternates]
    chosen = tag.alternates[index]
    tag.alternates[index] = old_primary
    tag.reason, tag.sources = chosen.reason, chosen.sources
    if isinstance(tag, PropertyAnnotation):
        tag.folio_iri, tag.folio_label, tag.folio_definition = (
            chosen.folio_iri, chosen.folio_label, chosen.folio_definition,
        )
        # These fields describe the demoted property, so clear them on swap.
        tag.folio_examples = tag.folio_alt_labels = None
        tag.domain_iris, tag.range_iris = [], []
        tag.inverse_of_iri = tag.inverse_of_label = tag.match_type = None
    else:
        tag.class_links[:1] = [IndividualClassLink(
            folio_iri=chosen.folio_iri, folio_label=chosen.folio_label, folio_definition=chosen.folio_definition,
        )]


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
                    _swap_candidate(tag, index - 1)
                    tag.reviewer_verdict = "swapped"
                    response.update(
                        status="promoted", promoted_iri=_primary_candidate(tag).folio_iri,
                        demoted_iri=tag.alternates[index - 1].folio_iri,
                    )
                else:
                    tag.reviewer_verdict = "confirmed"
                tag.state = "confirmed"
                tag.review_state_before_reject = None
            tag.review_revision += 1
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

    tags = []
    for tag in job.result.annotations:
        final = tag.concepts[0] if tag.concepts else None
        original = tag.review_original_concepts or tag.concepts
        tags.append(row(
            tag, "class", final.folio_iri if final else None,
            (final.folio_label or final.concept_text) if final else None,
            {
                "primary": original[0].model_dump(mode="json") if original else None,
                "backups": [concept.model_dump(mode="json") for concept in original[1:]],
            },
        ))
    def original_layer_record(tag: PropertyAnnotation | Individual) -> dict:
        if not job.review_set:
            return tag.model_dump(mode="json", exclude={"reviewer_verdict"})
        candidates = tag.review_original_candidates or [_primary_candidate(tag), *(tag.alternates or [])]
        return {
            "primary": candidates[0].model_dump(mode="json"),
            "backups": [candidate.model_dump(mode="json") for candidate in candidates[1:]],
        }

    for tag in job.result.properties:
        tags.append(row(
            tag, "property", tag.folio_iri, tag.folio_label or tag.property_text,
            original_layer_record(tag),
        ))
    for tag in job.result.individuals:
        link = tag.class_links[0] if tag.class_links else None
        tags.append(row(
            tag, "individual", link.folio_iri if link else None,
            (link.folio_label or tag.name) if link else tag.name,
            original_layer_record(tag),
        ))
    tags.sort(key=lambda tag: tag["span"]["start"])
    return JSONResponse(
        {**identity, "tags": tags},
        headers={"Content-Disposition": f'attachment; filename="review-{job.id}.json"'},
    )
