from __future__ import annotations

import asyncio
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.api.review_access import require_displayed_review_revision, require_review_candidates
from app.services.export.registry import get_exporter, list_formats
from app.storage.job_store import JobStore

router = APIRouter(prefix="/enrich", tags=["export"])

_job_store = JobStore()


@router.get("/{job_id}/export")
async def export_job(
    job_id: UUID,
    format: str = "json",
    revision: str | None = None,
    include_dismissed: bool = Query(False, description="Include rejected/dismissed annotations"),
) -> Response:
    snapshot = await _job_store.load_snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Job not found")
    job = snapshot.job
    require_review_candidates(job)
    require_displayed_review_revision(job, revision)

    # Filter out dismissed annotations unless explicitly requested. Other requests
    # read this job too, so filter into new lists that share its tags.
    if not include_dismissed:
        result = job.result
        kept = {"annotations": [a for a in result.annotations if a.state != "rejected"]}
        if job.review_set:
            kept["properties"] = [p for p in result.properties if p.state != "rejected"]
            kept["individuals"] = [i for i in result.individuals if i.state != "rejected"]
        job = job.model_copy(update={"result": result.model_copy(update=kept)})

    try:
        exporter = get_exporter(format)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format: {format}. Available: {list_formats()}",
        )

    # A long document can take ten seconds to serialize, so keep it off the event loop.
    content = await asyncio.to_thread(exporter.export, job)
    _job_store.keep_snapshot(snapshot)
    headers = {}
    if job.review_set:
        headers["X-Review-Export-Revision"] = str(job.review_export_revision)
        if format == "brat":
            headers["Content-Disposition"] = f'attachment; filename="folio-enrich-{str(job.id)[:8]}-brat.ann"'
    return Response(
        content=content if isinstance(content, bytes) else content.encode(),
        media_type=exporter.content_type,
        headers=headers,
    )
