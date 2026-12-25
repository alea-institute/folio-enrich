"""Text extraction must not stall other requests."""

from __future__ import annotations

import asyncio
import time

from app.api.routes import enrich


async def test_extract_leaves_the_event_loop_free(monkeypatch):
    monkeypatch.setattr(enrich, "ingest_with_notices", lambda _doc: time.sleep(0.3) or ("text", [], []))
    extracting = asyncio.create_task(enrich.extract_text(enrich.ExtractRequest(content="text")))

    ticks = 0
    while not extracting.done():
        await asyncio.sleep(0.01)
        ticks += 1

    assert (await extracting)["text"] == "text"
    assert ticks >= 5
