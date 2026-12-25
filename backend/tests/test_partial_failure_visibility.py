"""A job that lost work must say so, and one bad reply must not cost more than itself."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.document import CanonicalText, DocumentFormat, DocumentInput, TextChunk
from app.models.job import Job, JobResult, JobStatus
from app.pipeline.orchestrator import PipelineConfig, PipelineOrchestrator
from app.pipeline.stages import entity_ruler_stage
from app.pipeline.stages.base import PipelineStage
from app.pipeline.stages.branch_judge_stage import BranchJudgeStage
from app.pipeline.stages.document_type_stage import DocumentTypeStage
from app.pipeline.stages.entity_ruler_stage import EntityRulerStage
from app.pipeline.stages.individual_stage import LLMIndividualStage
from app.pipeline.stages.llm_concept_stage import LLMConceptStage
from app.pipeline.stages.metadata_stage import MetadataStage
from app.pipeline.stages.property_stage import LLMPropertyStage
from app.services.concept import area_of_law_assessor
from app.services.concept.llm_concept_identifier import LLMConceptIdentifier
from app.services.individual.llm_individual_identifier import LLMIndividualIdentifier
from app.services.streaming.sse import job_event_stream
from app.storage.job_store import JobStore

TEXT = "The Lender signed the lease. "


class ProviderDown(Exception):
    pass


def _job(chunk_count: int = 3) -> Job:
    text = TEXT * chunk_count
    size = len(TEXT)
    chunks = [
        TextChunk(text=TEXT, start_offset=i * size, end_offset=(i + 1) * size, chunk_index=i)
        for i in range(chunk_count)
    ]
    return Job(
        input=DocumentInput(content=text),
        result=JobResult(canonical_text=CanonicalText(
            full_text=text, chunks=chunks, source_format=DocumentFormat.PLAIN_TEXT
        )),
    )


def _llm(**structured) -> MagicMock:
    llm = MagicMock()
    llm.structured = AsyncMock(**structured)
    return llm


@pytest.mark.parametrize("stage_type", [LLMConceptStage, LLMIndividualStage, LLMPropertyStage])
async def test_failed_chunks_are_counted(stage_type):
    llm = _llm(side_effect=[{}, ProviderDown("key sk-secret rejected"), ProviderDown()])
    job = await stage_type(llm).execute(_job())

    [failure] = job.result.metadata["stage_failures"]
    assert failure == {
        "stage": stage_type(llm).name,
        "msg": "2 of 3 text chunks failed",
        "error": "ProviderDown",
    }
    log = [entry["msg"] for entry in job.result.metadata["activity_log"]]
    assert "Incomplete: 2 of 3 text chunks failed (ProviderDown)" in log
    assert "sk-secret" not in job.model_dump_json()


async def test_document_type_and_metadata_failures_are_recorded():
    job = _job()
    await DocumentTypeStage(_llm(side_effect=ProviderDown())).execute(job)
    await MetadataStage(_llm(side_effect=ProviderDown())).execute(job)

    assert [failure["msg"] for failure in job.result.metadata["stage_failures"]] == [
        "Document type classification failed",
        "Document classification failed",
        "Metadata extraction failed",
    ]
    assert job.result.metadata["document_type"] == "Unknown"


async def test_unloadable_ontology_is_recorded(monkeypatch):
    def broken(_ontology_id):
        raise OSError("truncated ontology")

    monkeypatch.setattr(entity_ruler_stage, "_get_ruler_bundle", broken)
    job = await EntityRulerStage().execute(_job())

    assert {
        "stage": "entity_ruler", "msg": "Ontology patterns failed to load", "error": "OSError",
    } in job.result.metadata["stage_failures"]


async def test_healthy_run_records_no_failure():
    job = await LLMConceptStage(_llm(return_value={"concepts": []})).execute(_job())

    assert "stage_failures" not in job.result.metadata


async def test_failed_branch_judgment_does_not_reject_the_concept():
    job = _job()
    job.result.metadata["resolved_concepts"] = [
        {"concept_text": "lease", "branches": [], "confidence": 0.8, "state": "confirmed"},
        {"concept_text": "lender", "branches": [], "confidence": 0.8, "state": "confirmed"},
    ]
    llm = _llm(side_effect=[ProviderDown(), {"branch": "", "confidence": 0.1}])

    await BranchJudgeStage(llm).execute(job)

    lease, lender = job.result.metadata["resolved_concepts"]
    assert (lease["state"], lease["confidence"]) == ("confirmed", 0.8)
    assert lender["state"] == "rejected"
    [failure] = job.result.metadata["stage_failures"]
    assert failure["msg"] == "1 of 2 branch judgments failed"


async def test_malformed_rows_do_not_cost_their_chunk():
    chunk = _job(1).result.canonical_text.chunks[0]
    concepts = await LLMConceptIdentifier(_llm(return_value={"concepts": [
        "lease",
        {"concept_text": None},
        {"concept_text": "lender", "confidence": "high", "branch_hints": None},
        {"concept_text": "lease", "confidence": 0.9},
    ]})).identify_concepts(chunk)
    individuals = await LLMIndividualIdentifier(_llm(return_value={"individuals": [
        None,
        {"mention_text": "Lender", "confidence": None, "class_labels": None},
    ]})).identify_individuals(chunk, [], [])

    assert [(c.concept_text, c.confidence) for c in concepts] == [("lender", 0.0), ("lease", 0.9)]
    assert [(i.name, i.confidence) for i in individuals] == [("Lender", 0.5)]


@pytest.mark.parametrize("stage_type", [LLMIndividualStage, LLMPropertyStage])
async def test_chunk_requests_are_bounded(stage_type):
    in_flight = peak = 0

    async def reply(*_args, **_kwargs):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.001)
        in_flight -= 1
        return {}

    await stage_type(_llm(side_effect=reply)).execute(_job(40))

    assert 1 < peak <= 8


class _Crash(PipelineStage):
    name = "entity_ruler"

    async def execute(self, job: Job) -> Job:
        raise ProviderDown("internal detail")


@pytest.mark.parametrize("mode", ["parallel", "sequential", "flat"])
async def test_crashed_stage_is_visible_on_the_saved_job(tmp_path: Path, mode):
    store = JobStore(base_dir=tmp_path)
    orchestrator = PipelineOrchestrator(store, stages=[_Crash()])
    if mode == "parallel":
        orchestrator._config = PipelineConfig(entity_ruler=_Crash())
    elif mode == "sequential":
        orchestrator._config = PipelineConfig(post_parallel=[_Crash()])
    job = _job()
    await store.save(job)

    await orchestrator.run(job)

    saved = await store.load(job.id)
    assert saved.status == JobStatus.COMPLETED
    assert saved.result.metadata["stage_failures"] == [
        {"stage": "entity_ruler", "msg": "Stage failed", "error": "ProviderDown"}
    ]
    assert "internal detail" not in saved.model_dump_json()


@pytest.mark.parametrize("parallel", [True, False])
async def test_stream_delivers_assessments_before_it_completes(tmp_path: Path, monkeypatch, parallel):
    class Assessor:
        def __init__(self, _llm):
            pass

        async def assess(self, _job):
            await asyncio.sleep(0.05)
            return [{"area": "Contracts"}]

    monkeypatch.setattr(area_of_law_assessor, "AreaOfLawAssessor", Assessor)
    store = JobStore(base_dir=tmp_path)
    orchestrator = PipelineOrchestrator(store, stages=[], llm=MagicMock())
    if parallel:
        orchestrator._config = PipelineConfig()
    job = _job()
    await store.save(job)

    running = asyncio.create_task(orchestrator.run(job))
    events = [event async for event in job_event_stream(job.id, store, poll_interval=0.001)]
    seen_by_client = await store.load(job.id)
    await running

    assert events[-1]["event"] == "complete"
    assert any("Classified: Contracts" in event["data"] for event in events)
    assert seen_by_client.result.metadata["areas_of_law"] == [{"area": "Contracts"}]
