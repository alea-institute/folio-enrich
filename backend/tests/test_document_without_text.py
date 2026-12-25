"""A document with no readable text fails with a reason; it does not "complete"."""

import base64
import io

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages.ingestion_stage import IngestionStage
from app.pipeline.stages.normalization_stage import NormalizationStage
from app.storage.job_store import JobStore


def _blank_pdf() -> str:
    from pypdf import PdfWriter

    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=612, height=792)
    writer.write(out)
    return base64.b64encode(out.getvalue()).decode()


def _empty_docx() -> str:
    from docx import Document

    out = io.BytesIO()
    Document().save(out)
    return base64.b64encode(out.getvalue()).decode()


async def _run(tmp_path, content: str, fmt: DocumentFormat) -> Job:
    store = JobStore(base_dir=tmp_path)
    pipeline = PipelineOrchestrator(store, stages=[IngestionStage(), NormalizationStage()])
    job = Job(input=DocumentInput(content=content, format=fmt))
    await store.save(job)
    return await pipeline.run(job)


@pytest.mark.asyncio
async def test_a_scanned_pdf_says_it_needs_ocr(tmp_path):
    job = await _run(tmp_path, _blank_pdf(), DocumentFormat.PDF)
    assert job.status == JobStatus.FAILED
    assert "no text found in the PDF" in job.error
    assert "OCR" in job.error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "fmt"),
    [
        (" \n\n ", DocumentFormat.PLAIN_TEXT),
        ("<html><body><img src='scan.png'></body></html>", DocumentFormat.HTML),
        (_empty_docx(), DocumentFormat.WORD),
    ],
    ids=["text", "html", "word"],
)
async def test_an_empty_document_says_so(tmp_path, content, fmt):
    job = await _run(tmp_path, content, fmt)
    assert job.status == JobStatus.FAILED
    assert "no text found in the document" in job.error


@pytest.mark.asyncio
async def test_a_document_with_text_still_completes(tmp_path):
    job = await _run(tmp_path, "The tenant must pay.", DocumentFormat.PLAIN_TEXT)
    assert job.status == JobStatus.COMPLETED
