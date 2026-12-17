from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.api.review_access import require_review_sets_on
from app.api.routes.enrich import (
    ReviewPrecondition,
    apply_class_review,
    displayed_review_precondition,
    get_job_store,
    load_job_for_write,
    load_job_or_404,
)
from app.config import settings
from app.models.annotation import Annotation, Individual, PropertyAnnotation

class ReviewSetRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def gated(request: Request):
            if not settings.review_sets_enabled:
                # A complete verdict aimed at a stored import hits its write lock.
                # Disabled discovery, export and malformed verdicts look absent.
                if "annotation_id" in request.path_params:
                    await _check_disabled_confirmation(request)
                raise HTTPException(status_code=404, detail="Not Found")
            return await handle(request)

        return gated


async def _check_disabled_confirmation(request: Request) -> None:
    try:
        job_id = UUID(request.path_params["job_id"])
    except ValueError:
        return
    job = await get_job_store().load(job_id)
    if job and job.review_set:
        displayed = await displayed_review_precondition(request)
        if displayed and displayed.review_revision is not None and displayed.expected_primary is not None:
            require_review_sets_on()


router = APIRouter(tags=["review sets"], route_class=ReviewSetRoute)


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
    for tag in job.result.properties:
        tags.append(row(
            tag, "property", tag.folio_iri, tag.folio_label or tag.property_text,
            tag.model_dump(mode="json", exclude={"reviewer_verdict"}),
        ))
    for tag in job.result.individuals:
        link = tag.class_links[0] if tag.class_links else None
        tags.append(row(
            tag, "individual", link.folio_iri if link else None,
            (link.folio_label or tag.name) if link else tag.name,
            tag.model_dump(mode="json", exclude={"reviewer_verdict"}),
        ))
    tags.sort(key=lambda tag: tag["span"]["start"])
    return JSONResponse(
        {**identity, "tags": tags},
        headers={"Content-Disposition": f'attachment; filename="review-{job.id}.json"'},
    )
