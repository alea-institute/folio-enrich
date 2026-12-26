"""Pipeline stages for OWL Individual extraction (three-path hybrid).

Split into two stages for progressive display:
- EarlyIndividualStage: Pass 1 (citations) + Pass 2 (regex/spaCy) — runs in
  parallel with EntityRuler + LLM Concepts (fast, no LLM dependency)
- LLMIndividualStage: Pass 3 (LLM class linking) + Pass 4 (dedup) — runs
  after StringMatch when resolved class annotations are available
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.models.annotation import Individual
from app.models.job import Job, JobStatus
from app.pipeline.failures import record_batch_failures, record_failure
from app.pipeline.stages.base import PipelineStage
from app.services.folio.folio_service import FolioService
from app.services.individual.citation_extractor import CitationExtractor
from app.services.individual.deduplicator import deduplicate
from app.services.individual.entity_extractors import EntityExtractorRunner
from app.services.llm.base import LLMProvider

logger = logging.getLogger(__name__)


def _resolve_class_link_iris(
    individuals: list[Individual], folio_svc: FolioService
) -> None:
    """Fill in missing folio_iri on class links using exact label lookup.

    Uses get_all_labels() for case-insensitive exact matching rather than
    search_by_label() which does fuzzy matching and can return wrong concepts
    (e.g. "Caselaw" fuzzy-matching to "Advisory Service").
    """
    all_labels = folio_svc.get_all_labels()
    label_cache: dict[str, tuple[str, str]] = {}  # label → (iri, branch)

    for ind in individuals:
        for link in ind.class_links:
            if link.folio_iri:
                continue  # Already has IRI
            label = link.folio_label
            if not label:
                continue
            if label not in label_cache:
                info = all_labels.get(label.lower())
                if info:
                    label_cache[label] = (info.concept.iri, info.concept.branch)
                else:
                    label_cache[label] = ("", "")
            iri, branch = label_cache[label]
            if iri:
                link.folio_iri = iri
                if not link.branch:
                    link.branch = branch


def _dedupe_and_resolve(individuals: list[Individual], ontology_id: str) -> list[Individual]:
    """Deduplicate, then fill missing class-link IRIs via FOLIO ontology lookup."""
    deduplicated = deduplicate(individuals)
    try:
        folio_svc = FolioService.get_instance(ontology_id)
        _resolve_class_link_iris(deduplicated, folio_svc)
    except Exception:
        logger.warning("Class link IRI resolution failed", exc_info=True)
    return deduplicated


class EarlyIndividualStage(PipelineStage):
    """Pass 1 (citations) + Pass 2 (regex/spaCy) — fast, no LLM needed.

    Runs in parallel with EntityRuler and LLM Concepts so results appear
    immediately in the UI via SSE.
    """

    def __init__(self) -> None:
        self._citation_extractor = CitationExtractor()
        self._entity_runner = EntityExtractorRunner()

    @property
    def name(self) -> str:
        return "early_individual_extraction"

    async def execute(self, job: Job) -> Job:
        from app.config import settings

        if not settings.individual_extraction_enabled:
            return job

        if not job.result.canonical_text:
            return job

        full_text = job.result.canonical_text.full_text
        if not full_text:
            return job

        self.show_status(job, JobStatus.EXTRACTING_INDIVIDUALS)
        log = job.result.metadata.setdefault("activity_log", [])

        # Pass 1: Citation extraction (Eyecite + CiteURL)
        try:
            citations = await self._citation_extractor.extract(full_text)
        except Exception as err:
            logger.warning("Citation extraction failed", exc_info=True)
            record_failure(job, self.name, "Citation extraction failed", err)
            citations = []

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"Pass 1 (citations): {len(citations)} found",
        })

        # Pass 2: Custom regex/spaCy extractors
        try:
            entities = await self._entity_runner.extract(full_text)
        except Exception as err:
            logger.warning("Entity extraction failed", exc_info=True)
            record_failure(job, self.name, "Entity extraction failed", err)
            entities = []

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"Pass 2 (regex/spaCy): {len(entities)} found",
        })

        # Store preliminary individuals (pre-dedup for now — LLM stage will dedup).
        # Dedup + IRI resolution are CPU-bound on large documents: off the loop.
        all_individuals = citations + entities
        job.result.individuals = await asyncio.to_thread(
            _dedupe_and_resolve, all_individuals, job.ontology
        )

        logger.info(
            "Early individual extraction for job %s: %d individuals "
            "(%d citations, %d entities)",
            job.id, len(job.result.individuals), len(citations), len(entities),
        )

        return job


class LLMIndividualStage(PipelineStage):
    """Pass 3 (LLM class linking) + Pass 4 (final dedup).

    Runs after StringMatch when resolved class annotations are available.
    Adds LLM-discovered individuals and links existing ones to OWL classes.
    """

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm

    @property
    def name(self) -> str:
        return "llm_individual_linking"

    async def execute(self, job: Job) -> Job:
        from app.config import settings

        if not settings.individual_extraction_enabled:
            return job

        if not job.result.canonical_text:
            return job

        if settings.individual_regex_only:
            return job

        if self.llm is None:
            return job

        log = job.result.metadata.setdefault("activity_log", [])
        existing_individuals = list(job.result.individuals)

        # Pass 3: LLM extraction + class linking
        llm_new = []
        chunks = job.result.canonical_text.chunks
        if chunks:
            try:
                from app.services.individual.llm_individual_identifier import (
                    LLMIndividualIdentifier,
                )

                identifier = LLMIndividualIdentifier(self.llm)
                document_type = job.result.metadata.get("self_identified_type", "")
                errors: list[Exception] = []
                llm_new = await identifier.identify_batch(
                    chunks, job.result.annotations, existing_individuals,
                    document_type=document_type, errors=errors,
                )
                record_batch_failures(job, self.name, errors, len(chunks), "text chunks")
            except Exception as err:
                logger.warning("LLM individual extraction failed", exc_info=True)
                record_failure(job, self.name, "LLM individual extraction failed", err)

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"Pass 3 (LLM): {len(llm_new)} new individuals",
        })

        # Pass 4: Final merge & deduplicate (early individuals + LLM individuals)
        combined = existing_individuals + llm_new
        deduplicated = await asyncio.to_thread(_dedupe_and_resolve, combined, job.ontology)

        job.result.individuals = deduplicated

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": (
                f"Individual linking complete: {len(deduplicated)} individuals "
                f"({len(llm_new)} LLM-discovered, "
                f"{len(existing_individuals)} from early extraction)"
            ),
        })

        logger.info(
            "LLM individual linking for job %s: %d total individuals",
            job.id, len(deduplicated),
        )

        return job


# Backward-compatible alias — tests may reference this
IndividualExtractionStage = EarlyIndividualStage
