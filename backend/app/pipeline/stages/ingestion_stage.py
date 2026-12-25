from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from app.models.document import DocumentFormat
from app.models.job import Job, JobStatus
from app.pipeline.failures import record_failure
from app.pipeline.stages.base import PipelineStage
from app.services.ingestion import registry as ingestion


class IngestionStage(PipelineStage):
    @property
    def name(self) -> str:
        return "ingestion"

    async def execute(self, job: Job) -> Job:
        job.status = JobStatus.INGESTING
        # PDF/DOCX/HTML parsing is CPU-bound — keep it off the event loop.
        raw_text, elements, notices = await asyncio.to_thread(ingestion.ingest_with_notices, job.input)
        if not raw_text.strip():
            # Finishing with nothing found would tell the user the document holds
            # no concepts, when the service never saw its words.
            if job.input.format == DocumentFormat.PDF:
                raise ValueError(
                    "no text found in the PDF; a scanned document needs "
                    "text recognition (OCR) first"
                )
            raise ValueError("no text found in the document")
        # Store raw text temporarily for next stage
        job.result.metadata["_raw_text"] = raw_text
        # Store text elements for structural tracking
        if elements:
            job.result.metadata["_text_elements"] = [e.model_dump() for e in elements]

        log = job.result.metadata.setdefault("activity_log", [])
        fmt = job.input.format or "unknown"
        log.append({"ts": datetime.now(timezone.utc).isoformat(), "stage": self.name, "msg": f"Ingested {len(raw_text):,} characters from {fmt}"})
        for notice in notices:
            record_failure(job, self.name, notice)
        return job
