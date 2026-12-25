"""A file that cannot be read says what is wrong with it, once."""

import base64
import io

import pytest
from pypdf import PdfReader, PdfWriter

from app.models.document import DocumentFormat, DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages.ingestion_stage import IngestionStage
from app.services.ingestion.registry import ingest
from app.storage.job_store import JobStore

HINT = " Check that the file matches its extension, or paste the text as plain text."


def _pdf(user_password: str) -> str:
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=612, height=792)
    # RC4 needs no optional cryptography package.
    writer.encrypt(user_password, owner_password="owner", algorithm="RC4-128")
    writer.write(out)
    return base64.b64encode(out.getvalue()).decode()


def _cut_docx() -> str:
    from docx import Document

    document, out = Document(), io.BytesIO()
    document.add_paragraph("The tenant must pay.")
    document.save(out)
    return base64.b64encode(out.getvalue()[:900]).decode()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "fmt", "reason"),
    [
        (_pdf("secret"), DocumentFormat.PDF, "the PDF needs a password; upload a copy without one"),
        (_cut_docx(), DocumentFormat.WORD, "the .docx file is damaged or incomplete"),
    ],
    ids=["password", "cut-short"],
)
async def test_the_job_names_the_problem(tmp_path, content, fmt, reason):
    store = JobStore(base_dir=tmp_path)
    job = Job(input=DocumentInput(content=content, format=fmt))
    await store.save(job)
    job = await PipelineOrchestrator(store, stages=[IngestionStage()]).run(job)
    assert job.status == JobStatus.FAILED
    assert job.error == f"Could not read the document: {reason}.{HINT}"


def test_a_pdf_that_only_restricts_printing_still_opens():
    content = _pdf("")
    assert PdfReader(io.BytesIO(base64.b64decode(content))).is_encrypted
    assert ingest(DocumentInput(content=content, format=DocumentFormat.PDF)) == ""
