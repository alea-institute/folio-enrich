"""The status a reader sees names the stage at work, not one that runs beside it or came before it."""

import asyncio

import pytest

from app.config import settings
from app.models.document import DocumentInput
from app.models.job import Job, JobStatus
from app.pipeline.orchestrator import PipelineConfig, PipelineOrchestrator
from app.pipeline.stages.base import PipelineStage
from app.pipeline.stages.individual_stage import EarlyIndividualStage
from app.pipeline.stages.ingestion_stage import IngestionStage
from app.pipeline.stages.llm_concept_stage import LLMConceptStage
from app.pipeline.stages.normalization_stage import NormalizationStage
from app.pipeline.stages.property_stage import EarlyPropertyStage
from app.storage.job_store import JobStore


@pytest.fixture
def seen() -> dict[str, JobStatus]:
    """What the saved job says while each stage works."""
    return {}


@pytest.fixture
def pipeline(tmp_path, monkeypatch, seen):
    monkeypatch.setattr(settings, "proposition_extraction_enabled", False)
    store = JobStore(tmp_path / "jobs")

    class Stage(PipelineStage):
        def __init__(self, name, wait_for=None, sets=None, fails=False):
            self._name, self.wait_for, self.sets, self.fails = name, wait_for, sets, fails
            self.done = asyncio.Event()

        @property
        def name(self):
            return self._name

        async def execute(self, job):
            if self.sets:
                self.sets(job)
            if self.wait_for:
                await self.wait_for.wait()
                # The other stages' saves come first.
                await asyncio.sleep(0.05)
            seen[self.name] = (await store.load(job.id)).status
            self.done.set()
            if self.fails:
                raise RuntimeError("stub")
            return job

    def build(with_llm=True, **options):
        pipeline = PipelineOrchestrator(store)
        early = EarlyPropertyStage()
        early_done = asyncio.Event()
        real = early.execute

        async def execute(job):
            try:
                return await real(job)
            finally:
                early_done.set()

        early.execute = execute
        ruler = Stage("entity_ruler", wait_for=early_done)
        llm = None
        if with_llm:
            # The real stage's own first line, with no model behind it.
            llm = LLMConceptStage.__new__(LLMConceptStage)
            waiting = Stage("llm_concept_identification", wait_for=ruler.done,
                            sets=lambda job: llm.show_status(job, JobStatus.IDENTIFYING))
            llm.execute = waiting.execute
        pipeline._config = PipelineConfig(
            pre_parallel=[IngestionStage(), NormalizationStage()],
            entity_ruler=ruler, llm_concept=llm,
            early_individual=EarlyIndividualStage(), early_property=early,
            post_parallel=[Stage(name, **options.get(name, {})) for name in (
                "reconciliation", "resolution", "contextual_rerank", "branch_judge", "string_matching",
                "llm_individual_linking", "llm_property_linking", "triple_enrichment", "metadata",
            )],
        )
        return pipeline

    return build


def _job() -> Job:
    return Job(input=DocumentInput(content="The court granted the motion. Tenant pays rent."))


async def test_each_stage_shows_its_own_name(pipeline, seen):
    result = await pipeline().run(_job())
    assert result.status == JobStatus.COMPLETED
    assert {name: status.value for name, status in seen.items()} == {
        "entity_ruler": "enriching",
        "llm_concept_identification": "identifying",
        "reconciliation": "resolving", "resolution": "resolving", "contextual_rerank": "resolving",
        "branch_judge": "judging",
        "string_matching": "matching",
        "llm_individual_linking": "extracting_individuals",
        "llm_property_linking": "extracting_properties",
        "triple_enrichment": "extracting_properties", "metadata": "extracting_properties",
    }


async def test_without_ai_the_tagging_stage_stays(pipeline, seen):
    await pipeline(with_llm=False).run(_job())
    assert seen["entity_ruler"] == JobStatus.ENRICHING
    assert seen["reconciliation"] == JobStatus.RESOLVING


async def test_a_failed_stage_does_not_stop_the_names(pipeline, seen):
    result = await pipeline(branch_judge={"fails": True}).run(_job())
    assert result.status == JobStatus.COMPLETED
    assert seen["llm_individual_linking"] == JobStatus.EXTRACTING_INDIVIDUALS


async def test_reading_the_document_shows_at_once(pipeline, tmp_path):
    built = pipeline()
    saved = []
    save = built.job_store.save

    async def watch(job):
        saved.append(job.status)
        await save(job)

    built.job_store.save = watch
    await built.run(_job())
    assert saved[:3] == [JobStatus.INGESTING, JobStatus.NORMALIZING, JobStatus.NORMALIZING]
