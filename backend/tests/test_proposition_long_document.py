"""Proposition extraction must survive long documents without blocking the server."""

from __future__ import annotations

import asyncio
import time

from app.config import settings
from app.models.document import CanonicalText, DocumentFormat, DocumentInput
from app.models.job import Job, JobResult
from app.pipeline.stages.proposition_stage import EarlyPropositionStage
from app.services.dependency import parser
from app.services.proposition import extractor as extractor_module
from app.services.proposition.extractor import PropositionExtractor

PARAGRAPH = (
    "SMITH, J. (dissenting):\n"
    "The court held that the plaintiff failed to state a claim. "
    "The seller must deliver the goods. "
    'The judge wrote that "the buyer shall pay the price in full."\n\n'
)


def _job(text: str) -> Job:
    return Job(
        input=DocumentInput(content=text),
        result=JobResult(canonical_text=CanonicalText(
            full_text=text, chunks=[], source_format=DocumentFormat.PLAIN_TEXT
        )),
    )


def _summary(job: Job) -> list[tuple]:
    return [
        (p.start_char, p.end_char, p.text, p.proposition_type, p.asserter.role, p.asserter.name)
        for p in PropositionExtractor().extract(job)
    ]


def test_chunked_extraction_equals_a_single_parse(monkeypatch):
    text = PARAGRAPH * 6
    whole = _summary(_job(text))
    monkeypatch.setattr(parser, "SPACY_CHUNK_CHARS", len(PARAGRAPH) * 2)

    chunked = _summary(_job(text))

    assert len(whole) >= 12
    assert chunked == whole
    assert all(text[start:end] == content for start, end, content, *_ in chunked)


def test_parser_never_receives_an_oversized_text(monkeypatch):
    nlp = extractor_module.get_spacy_nlp()
    sizes: list[int] = []

    def recording(text: str):
        sizes.append(len(text))
        return nlp(text)

    monkeypatch.setattr(extractor_module, "get_spacy_nlp", lambda: recording)
    monkeypatch.setattr(parser, "SPACY_CHUNK_CHARS", 1000)

    PropositionExtractor().extract(_job(PARAGRAPH * 20))

    assert max(sizes) <= 1000


async def test_extraction_leaves_the_event_loop_free(monkeypatch):
    monkeypatch.setattr(settings, "proposition_extraction_enabled", True)
    stage = EarlyPropositionStage()
    monkeypatch.setattr(stage._extractor, "extract", lambda _job: time.sleep(0.3) or [])
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    ticker = asyncio.create_task(tick())
    await stage.execute(_job("The court held."))
    ticker.cancel()

    assert ticks >= 5
