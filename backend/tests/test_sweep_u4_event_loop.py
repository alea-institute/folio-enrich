"""U4: CPU-bound stage work must not stall the event loop.

Before the fix, EarlyTripleStage ran the full spaCy parse and EntityRulerStage
ran the spaCy EntityRuler synchronously inside ``async def execute``; on a
65 KB document the loop stalled for 15.5 s and /health took 7.65 s. These tests
run the real stages on a large synthetic document while a ticker coroutine wakes
every 50 ms, and assert the longest gap between ticks stays far below that.
"""
from __future__ import annotations

import asyncio
import gc
import os
import signal
import subprocess
import threading
import time

import pytest

from app.models.document import CanonicalText, TextChunk
from app.models.job import Job
from app.pipeline.stages.entity_ruler_stage import EntityRulerStage
from app.pipeline.stages.triple_stage import EarlyTripleStage
from app.services.entity_ruler.ruler import FOLIOEntityRuler
from app.services.folio.folio_service import FOLIOConcept, LabelInfo

# About ten seconds of work on an idle machine, so the suite's 30-second limit
# would stop these tests on a busy one.
pytestmark = pytest.mark.timeout(180)

TICK = 0.05
MAX_GAP = 1.0  # seconds; pre-fix stalls on this document were several seconds

_SENTENCES = [
    "The plaintiff filed a motion to dismiss the breach of contract claim in the district court.",
    "Defendant Acme Corporation argued that the lease agreement was terminated before the alleged breach.",
    "The court granted summary judgment because the indemnification clause did not apply to negligence.",
    "On appeal, the parties disputed whether the arbitration provision covered the employment dispute.",
    "The tenant paid rent late, and the landlord sent a notice of default under the lease agreement.",
    "Counsel for the respondent stipulated that the confidential information had been disclosed in error.",
]


@pytest.fixture(autouse=True, scope="module")
def _warm_sentence_splitter():
    """Load NuPunkt's model before measuring. The one-time load holds the GIL
    for ~1 s (decompressing the model), which would otherwise land inside
    whichever test of this xdist worker runs first. It is a cold-start cost,
    paid at startup in production, not the per-job stall these tests guard."""
    from app.services.normalization.normalizer import split_sentences

    split_sentences("Warm up. Done.")


def _large_text(target_chars: int = 250_000) -> str:
    parts: list[str] = []
    size = i = 0
    while size < target_chars:
        sentence = _SENTENCES[i % len(_SENTENCES)].replace("The ", f"In matter {i}, the ", 1)
        parts.append(sentence)
        size += len(sentence) + 1
        i += 1
    return " ".join(parts)


def _job(text: str) -> Job:
    job = Job()
    job.result.canonical_text = CanonicalText(
        full_text=text,
        chunks=[TextChunk(text=text, start_offset=0, end_offset=len(text), chunk_index=0)],
    )
    return job


async def _max_tick_gap(make_work) -> float:
    """Run ``make_work()`` while a ticker sleeps TICK in a loop; return the longest gap.

    Wall time cannot tell a blocked loop from a machine that stopped this whole
    process for a second. So each gap counts what the process did meanwhile, and
    takes the larger of two clocks that stop with it:

    * its processor time, which shows work on the loop, and work in a thread
      that holds the GIL;
    * the beats of a plain thread, which show a loop that waits (``time.sleep``,
      blocking I/O) while other threads run.

    Objects that earlier tests left behind are frozen first. Otherwise one full
    garbage collection walks all of them and adds half a second to a gap.

    The work is created only after the ticker is running: ``asyncio.gather``
    schedules its tasks immediately, so passing it in pre-built would let
    blocking work finish before the ticker ever started."""
    done = asyncio.Event()
    stop = threading.Event()
    gaps: list[float] = []
    beats = 0

    def heartbeat() -> None:
        nonlocal beats
        while not stop.wait(TICK):
            beats += 1

    async def ticker() -> None:
        last_cpu, last_beats = time.process_time(), beats
        while not done.is_set():
            await asyncio.sleep(TICK)
            cpu, beat = time.process_time(), beats
            gaps.append(max(cpu - last_cpu, (beat - last_beats) * TICK))
            last_cpu, last_beats = cpu, beat

    gc.collect()
    gc.freeze()
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    tick_task = asyncio.create_task(ticker())
    await asyncio.sleep(0)  # let the ticker start before the work begins
    try:
        await make_work()
    finally:
        done.set()
        await tick_task
        stop.set()
        thread.join()
        gc.unfreeze()
    return max(gaps) if gaps else float("inf")


def _compute(seconds: float) -> None:
    end = time.thread_time() + seconds
    while time.thread_time() < end:
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("block", [_compute, time.sleep])
async def test_gap_shows_a_blocked_loop(block):
    async def work() -> None:
        block(1.5 * MAX_GAP)

    assert await _max_tick_gap(work) > MAX_GAP


@pytest.mark.asyncio
async def test_gap_shows_a_thread_that_holds_the_gil():
    # sum() over a range is one C call, so no other thread runs until it ends.
    count = 10_000_000
    start = time.thread_time()
    sum(range(count))
    count = int(count * 1.5 * MAX_GAP / (time.thread_time() - start))
    assert await _max_tick_gap(lambda: asyncio.to_thread(sum, range(count))) > MAX_GAP


@pytest.mark.asyncio
@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="needs POSIX job control")
async def test_gap_leaves_out_time_the_machine_took():
    """A busy machine can stop the whole process for a second. That is not a stall."""
    pause = f"sleep 0.3; kill -STOP {os.getpid()}; sleep {1.5 * MAX_GAP}; kill -CONT {os.getpid()}"
    start = time.perf_counter()
    helper = subprocess.Popen(["sh", "-c", pause])
    try:
        gap = await _max_tick_gap(lambda: asyncio.to_thread(_compute, 1.0))
    finally:
        helper.wait()
    assert time.perf_counter() - start > 1.5 * MAX_GAP  # the pause really happened
    assert gap < MAX_GAP / 2


def _loaded_ruler() -> FOLIOEntityRuler:
    labels = {}
    for i, label in enumerate([
        "breach of contract", "motion to dismiss", "lease agreement", "summary judgment",
        "district court", "arbitration", "indemnification", "negligence", "landlord",
        "tenant", "confidential information", "employment", "notice of default",
    ]):
        concept = FOLIOConcept(
            iri=f"https://example.org/R{i}", preferred_label=label.title(),
            alternative_labels=[], definition="", branch="Area of Law", parent_iris=[],
        )
        labels[label] = LabelInfo(concept=concept, label_type="preferred", matched_label=label)
    ruler = FOLIOEntityRuler()
    ruler.load_patterns(labels)
    return ruler


@pytest.mark.asyncio
async def test_parallel_phase_stages_keep_event_loop_responsive():
    text = _large_text()
    triple_job, ruler_job = _job(text), _job(text)

    ruler_stage = EntityRulerStage(ruler=_loaded_ruler())
    ruler_stage._patterns_loaded = True  # injected ruler; no FOLIO load

    start = time.perf_counter()
    gap = await _max_tick_gap(lambda: asyncio.gather(
        EarlyTripleStage().execute(triple_job),
        ruler_stage.execute(ruler_job),
    ))
    elapsed = time.perf_counter() - start

    # The work really happened (and took long enough to matter)...
    assert triple_job.result.triples
    assert len(ruler_job.result.annotations) > 100
    assert elapsed > 2 * MAX_GAP, f"document too small to prove anything ({elapsed:.2f}s)"
    # ...yet the loop kept ticking throughout.
    assert gap < MAX_GAP, f"event loop stalled for {gap:.2f}s (total work {elapsed:.2f}s)"


class _ManyLabelsFolio:
    """Thousands of multi-word labels, like FOLIO's ~19k token patterns."""

    ontology_id = "folio"

    def __init__(self, count: int = 20000):
        self.labels, self.multi = {}, {}
        words = ["breach of contract", "lease agreement", "motion to dismiss", "district court"]
        names = words + [f"term{i} of art{i % 97}" for i in range(count)]
        for i, name in enumerate(names):
            concept = FOLIOConcept(
                iri=f"https://example.org/M{i}", preferred_label=name.title(),
                alternative_labels=[], definition="", branch="Area of Law", parent_iris=[],
            )
            info = LabelInfo(concept=concept, label_type="preferred", matched_label=name)
            self.labels[name] = info
            self.multi[name] = [info]

    def get_all_labels(self):
        return self.labels

    def get_all_labels_multi(self):
        return self.multi


@pytest.mark.asyncio
async def test_shared_ruler_with_many_patterns_keeps_event_loop_responsive(monkeypatch):
    """The production path: no injected ruler, so the stage builds (once) and
    uses the shared FOLIO ruler. spaCy's token Matcher holds the GIL, so moving
    it to a thread alone was not enough; matching must also be cheap/windowed."""
    from app.pipeline.stages import entity_ruler_stage as ers

    if hasattr(ers, "_RULER_CACHE"):
        monkeypatch.setattr(ers, "_RULER_CACHE", {})
    svc = _ManyLabelsFolio()
    monkeypatch.setattr(ers.FolioService, "get_instance", classmethod(lambda cls, oid=None: svc))
    text = _large_text(60_000)

    for _ in range(2):  # first job builds the shared ruler, second reuses it
        job = _job(text)
        gap = await _max_tick_gap(lambda: EntityRulerStage().execute(job))
        assert len(job.result.annotations) > 300
        assert gap < MAX_GAP, f"event loop stalled for {gap:.2f}s"
