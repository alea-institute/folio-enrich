"""A PDF with some scanned pages names them, so their loss does not go unseen."""

import base64
import io

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineOrchestrator
from app.pipeline.stages.ingestion_stage import IngestionStage
from app.pipeline.stages.normalization_stage import NormalizationStage
from app.storage.job_store import JobStore


def _pdf(kinds: str) -> str:
    """Build a PDF: t = text, s = scan, f = scan inside a form, b = blank, n = scan with a page number."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    name = NameObject

    def stream(data: bytes, **fields):
        item = DecodedStreamObject()
        item.set_data(data)
        item.update({name(f"/{key}"): value for key, value in fields.items()})
        return writer._add_object(item)

    font = writer._add_object(DictionaryObject({
        name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"), name("/BaseFont"): name("/Helvetica"),
    }))
    image = stream(b"\x00", Type=name("/XObject"), Subtype=name("/Image"), Width=NumberObject(1),
                   Height=NumberObject(1), ColorSpace=name("/DeviceGray"), BitsPerComponent=NumberObject(8))
    form = stream(b"/Im Do", Type=name("/XObject"), Subtype=name("/Form"), Resources=DictionaryObject({
        name("/XObject"): DictionaryObject({name("/Im"): image}),
    }))
    for number, kind in enumerate(kinds, start=1):
        page = writer.add_blank_page(width=612, height=792)
        resources = DictionaryObject({name("/Font"): DictionaryObject({name("/F1"): font})})
        if kind in "sfn":
            resources[name("/XObject")] = DictionaryObject({name("/X"): form if kind == "f" else image})
        words = {"t": "The tenant breached the lease.", "n": str(number)}.get(kind, "")
        page[name("/Resources")] = resources
        page[name("/Contents")] = stream(f"BT /F1 12 Tf 72 700 Td ({words}) Tj ET /X Do".encode())
    out = io.BytesIO()
    writer.write(out)
    return base64.b64encode(out.getvalue()).decode()


async def _run(tmp_path, kinds: str) -> Job:
    store = JobStore(base_dir=tmp_path)
    job = Job(input=DocumentInput(content=_pdf(kinds), format=DocumentFormat.PDF))
    await PipelineOrchestrator(store, stages=[IngestionStage(), NormalizationStage()]).run(job)
    return await store.load(job.id)


@pytest.mark.parametrize(
    ("kinds", "notice"),
    [
        ("tst", "Page 2 of 3 gave no text. It holds an image and may need text recognition (OCR)."),
        ("tf", "Page 2 of 2 gave no text. It holds an image and may need text recognition (OCR)."),
        ("tssstsbs", "Pages 2–4, 6 and 8 of 8 gave no text. They hold images and may need text recognition (OCR)."),
    ],
)
async def test_the_job_names_the_scanned_pages(tmp_path, kinds, notice):
    job = await _run(tmp_path, kinds)
    assert job.status == JobStatus.COMPLETED
    assert "tenant breached" in job.result.canonical_text.full_text
    assert job.result.metadata["stage_failures"] == [{"stage": "ingestion", "msg": notice}]
    assert any(notice in entry["msg"] for entry in job.result.metadata["activity_log"])


@pytest.mark.parametrize("kinds", ["ttt", "tbt"], ids=["text", "blank-page"])
async def test_a_blank_page_gives_no_notice(tmp_path, kinds):
    job = await _run(tmp_path, kinds)
    assert "stage_failures" not in job.result.metadata


async def test_a_page_number_alone_does_not_count_as_text(tmp_path):
    job = await _run(tmp_path, "tnt")
    assert job.result.metadata["stage_failures"][0]["msg"].startswith("Page 2 of 3 gave no text.")


async def test_an_all_scanned_pdf_still_fails(tmp_path):
    job = await _run(tmp_path, "ss")
    assert job.status == JobStatus.FAILED
    assert "OCR" in job.error


async def test_text_extraction_returns_the_notice(client):
    reply = await client.post("/enrich/extract", json={"content": _pdf("ts"), "filename": "a.pdf"})
    assert reply.json()["notices"] == [
        "Page 2 of 2 gave no text. It holds an image and may need text recognition (OCR).",
    ]
    plain = await client.post("/enrich/extract", json={"content": "The tenant paid.", "filename": "a.txt"})
    assert "notices" not in plain.json()


async def test_a_broken_picture_does_not_cost_the_text(tmp_path, monkeypatch):
    from app.services.ingestion import pdf_ingestor

    def broken(*args):
        raise ValueError("bad object")

    monkeypatch.setattr(pdf_ingestor, "_holds_image", broken)
    job = await _run(tmp_path, "ts")
    assert job.status == JobStatus.COMPLETED
    assert "stage_failures" not in job.result.metadata
