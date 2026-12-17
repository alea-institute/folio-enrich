from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.api.routes.enrich import load_job_or_404
from app.config import settings
from app.models.annotation import Annotation, Individual, PropertyAnnotation

router = APIRouter(tags=["review sets"])


@router.get("/review-sets")
async def list_review_sets(request: Request, response: Response) -> list[dict[str, str]]:
    response.headers["X-Review-Sets-Enabled"] = "true" if settings.review_sets_enabled else "false"
    if not settings.review_sets_enabled:
        return []
    return getattr(request.app.state, "review_sets", [])


@router.get("/enrich/{job_id}/review-export")
async def export_review(job_id: UUID) -> JSONResponse:
    if not settings.review_sets_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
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
