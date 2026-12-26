"""Pipeline stages for OWL Property (verb/relation) extraction.

Split into two stages following the Individual extraction pattern:
- EarlyPropertyStage: Aho-Corasick text matching — runs in parallel with
  EntityRuler + LLMConcept + EarlyIndividual (fast, no LLM dependency)
- LLMPropertyStage: LLM contextual identification + domain/range linking —
  runs after LLMIndividual when resolved class annotations are available
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from app.models.job import Job, JobStatus
from app.pipeline.failures import record_batch_failures, record_failure
from app.pipeline.stages.base import PipelineStage
from app.services.llm.base import LLMProvider
from app.services.property.property_deduplicator import deduplicate_properties
from app.services.property.property_matcher import PropertyMatcher

logger = logging.getLogger(__name__)


class EarlyPropertyStage(PipelineStage):
    """Aho-Corasick property matching — fast, no LLM needed.

    Runs in parallel with EntityRuler, LLM Concepts, and EarlyIndividual.
    """

    def __init__(self) -> None:
        self._matcher = PropertyMatcher()

    @property
    def name(self) -> str:
        return "early_property_extraction"

    async def execute(self, job: Job) -> Job:
        from app.config import settings

        if not settings.property_extraction_enabled:
            return job

        if not job.result.canonical_text:
            return job

        full_text = job.result.canonical_text.full_text
        if not full_text:
            return job

        self.show_status(job, JobStatus.EXTRACTING_PROPERTIES)
        log = job.result.metadata.setdefault("activity_log", [])

        # Build matcher and scan text (property labels for the active ontology)
        try:
            # Automaton build (incl. spaCy lemmatization) and the scan are
            # CPU-bound — run them off the event loop.
            raw_properties, pattern_count = await asyncio.to_thread(
                self._build_and_match, job.ontology, full_text
            )
        except Exception as err:
            logger.warning("Property matching failed", exc_info=True)
            record_failure(job, self.name, "Property matching failed", err)
            raw_properties = []
            pattern_count = 0

        # Deduplicate overlapping spans
        properties = await asyncio.to_thread(deduplicate_properties, raw_properties)

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"Property matching: {len(properties)} found ({pattern_count} patterns)",
        })

        job.result.properties = properties

        logger.info(
            "Early property extraction for job %s: %d properties from %d patterns",
            job.id, len(properties), pattern_count,
        )

        return job

    def _build_and_match(self, ontology_id: str, full_text: str):
        from app.services.folio.folio_service import FolioService
        pattern_count = self._matcher.build(FolioService.get_instance(ontology_id))
        return self._matcher.match(full_text), pattern_count


class LLMPropertyStage(PipelineStage):
    """LLM property extraction + domain/range cross-linking.

    Runs after LLMIndividual when resolved class annotations are available.
    """

    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm

    @property
    def name(self) -> str:
        return "llm_property_linking"

    async def execute(self, job: Job) -> Job:
        from app.config import settings

        if not settings.property_extraction_enabled:
            return job

        if not job.result.canonical_text:
            return job

        if self.llm is None:
            if job.ontology == "both":
                job.result.metadata.setdefault("activity_log", []).append({
                    "ts": datetime.now(timezone.utc).isoformat(), "stage": self.name,
                    "msg": "LLM stages skipped: no visitor LLM key supplied",
                })
            return job

        if settings.property_regex_only:
            return job

        log = job.result.metadata.setdefault("activity_log", [])
        existing_properties = list(job.result.properties)

        # LLM extraction + class linking
        llm_new = []
        chunks = job.result.canonical_text.chunks
        if chunks:
            try:
                from app.services.property.llm_property_identifier import (
                    LLMPropertyIdentifier,
                )

                identifier = LLMPropertyIdentifier(self.llm, ontology_id=job.ontology)
                document_type = job.result.metadata.get("self_identified_type", "")
                errors: list[Exception] = []
                llm_new = await identifier.identify_batch(
                    chunks, job.result.annotations, existing_properties,
                    document_type=document_type, errors=errors,
                )
                record_batch_failures(job, self.name, errors, len(chunks), "text chunks")
            except Exception as err:
                logger.warning("LLM property extraction failed", exc_info=True)
                record_failure(job, self.name, "LLM property extraction failed", err)

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": f"LLM properties: {len(llm_new)} new",
        })

        # Merge and deduplicate
        combined = existing_properties + llm_new
        deduplicated = deduplicate_properties(combined)

        # POS-based penalty for Aho-Corasick property matches
        pos_adjusted = self._apply_pos_penalties(job, deduplicated)

        job.result.properties = deduplicated

        log.append({
            "ts": datetime.now(timezone.utc).isoformat(),
            "stage": self.name,
            "msg": (
                f"Property linking complete: {len(deduplicated)} properties "
                f"({len(llm_new)} LLM-discovered, "
                f"{len(existing_properties)} from early extraction)"
                + (f", {pos_adjusted} POS-adjusted" if pos_adjusted else "")
            ),
        })

        logger.info(
            "LLM property linking for job %s: %d total properties",
            job.id, len(deduplicated),
        )

        return job

    @staticmethod
    def _apply_pos_penalties(job: Job, properties: list) -> int:
        """Penalize Aho-Corasick properties where span POS mismatches verb sense."""
        from app.config import settings
        from app.models.annotation import StageEvent
        from app.services.nlp.pos_lookup import SentenceIndex, get_majority_pos

        if not settings.pos_confidence_enabled or not settings.pos_tagging_enabled:
            return 0

        sentence_pos = job.result.metadata.get("sentence_pos", [])
        if not sentence_pos:
            return 0

        sentences = SentenceIndex(sentence_pos)
        penalty = settings.pos_property_mismatch_penalty
        adjusted = 0

        for prop in properties:
            # Only penalize Aho-Corasick matches, not LLM-sourced
            if prop.source != "aho_corasick":
                continue

            # Skip multi-word matches (less likely to be ambiguous)
            if " " in prop.property_text.strip():
                continue

            pos = get_majority_pos(prop.span.start, prop.span.end, sentences)
            if pos is None:
                continue

            # NOUN/PROPN for a verb-sense ObjectProperty → penalize
            if pos in ("NOUN", "PROPN"):
                prop.confidence = max(0.0, prop.confidence - penalty)
                adjusted += 1
                prop.lineage.append(StageEvent(
                    stage="llm_property_linking",
                    action="pos_adjusted",
                    detail=f"POS mismatch: {pos} for verb-sense property '{prop.folio_label}'",
                    confidence=prop.confidence,
                ))

        return adjusted
