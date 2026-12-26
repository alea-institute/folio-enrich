"""A job keeps what the page was told about unread pages, and older jobs still open."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.document import DocumentInput
from app.models.job import Job
from app.pipeline.orchestrator import PipelineOrchestrator
from app.services.ingestion.pdf_ingestor import _scanned_notice

NOTICE = "Page 2 of 3 gave no text. It holds an image and may need text recognition (OCR)."


async def _submit(monkeypatch, **extra):
    async def run(self, job):
        return job

    monkeypatch.setattr(PipelineOrchestrator, "run", run)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        answer = await client.post("/enrich", json={"content": "Tenant pays rent.", "format": "plain_text", **extra})
        if answer.status_code != 202:
            return answer.status_code
        return (await client.get(f"/enrich/{answer.json()['job_id']}")).json()["input"]


async def test_the_job_keeps_the_notices(monkeypatch):
    assert (await _submit(monkeypatch, notices=[NOTICE]))["notices"] == [NOTICE]


async def test_a_scan_with_thousands_of_unread_pages_still_runs(monkeypatch):
    notice = _scanned_notice(list(range(1, 4000, 2)), 4000)
    assert (await _submit(monkeypatch, notices=[notice]))["notices"] == [notice]


async def test_a_job_without_notices_looks_as_before(monkeypatch):
    assert "notices" not in await _submit(monkeypatch)


@pytest.mark.parametrize("notices", [["x"] * 11, ["x" * 100_001], "x"], ids=["many", "long", "no-list"])
async def test_a_request_cannot_store_unbounded_notices(monkeypatch, notices):
    assert await _submit(monkeypatch, notices=notices) == 422


def test_an_older_job_opens_and_saves_unchanged():
    older = Job(input=DocumentInput(content="Tenant pays rent.")).model_dump(mode="json")
    assert "notices" not in older["input"]
    job = Job.model_validate(older)
    assert job.input.notices == []
    assert job.model_dump(mode="json") == older
