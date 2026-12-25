"""Early proposition pre-selection for the parallel pipeline phase."""

from __future__ import annotations

import asyncio
import logging
import re

from folio_propositions import WORKING_TAXONOMY, ActorRef, AdjudicatorRef, Proposition

from app.models.job import Job
from app.pipeline.failures import record_failure
from app.pipeline.stages.base import PipelineStage
from app.services.llm.base import LLMProvider
from app.services.proposition.extractor import PropositionExtractor
from app.services.proposition.identity import proposition_id
from app.services.proposition.lexicon import LEXICON_VERSION
from app.services.proposition.source import (
    SOURCE_URI_METADATA_KEY,
    job_source_uri,
    proposition_content_iri,
)

logger = logging.getLogger(__name__)


def _locate(quote: str, text: str, hint: int) -> tuple[int, int] | None:
    """Find *quote* in *text*, taking the occurrence nearest to *hint*.

    Models copy words well and count characters badly. They also drop line
    breaks and straighten curly quotes, so those differences do not count.
    Whole words come first: "it was valid" also sits inside "permit was valid".
    """
    words = [
        re.sub("[\"“”]", "[\"“”]", re.sub("['‘’]", "['‘’]", re.escape(word)))
        for word in quote.split()
    ]
    if not words:
        return None
    spans = [m.span() for m in re.finditer(r"\s+".join(words), text)]

    def cuts_a_word(span: tuple[int, int]) -> bool:
        return any(0 < at < len(text) and text[at - 1 : at + 1].isalnum() for at in span)

    return min(spans, key=lambda span: (cuts_a_word(span), abs(span[0] - hint)), default=None)


class EarlyPropositionStage(PipelineStage):
    def __init__(self, llm: LLMProvider | None = None) -> None:
        self.llm = llm
        self._extractor = PropositionExtractor()

    @property
    def name(self) -> str:
        return "early_proposition"

    async def execute(self, job: Job) -> Job:
        from app.config import settings
        if not settings.proposition_extraction_enabled:
            return job

        source_uri = job_source_uri(job)
        # The full spaCy parse is CPU-bound, so run it off the event loop.
        candidates = await asyncio.to_thread(self._extractor.extract, job)
        job.result.metadata["proposition_lexicon_version"] = LEXICON_VERSION
        job.result.metadata[SOURCE_URI_METADATA_KEY] = source_uri
        if self.llm is not None and job.result.canonical_text is not None:
            try:
                candidates.extend(await self._assist(job))
            except Exception as err:
                logger.warning("Proposition LLM assist failed", exc_info=True)
                record_failure(job, self.name, "LLM proposition pass failed", err)

        deduplicated: dict[tuple[int | None, int | None, str], Proposition] = {}
        for candidate in candidates:
            key = (candidate.start_char, candidate.end_char, candidate.proposition_type)
            deduplicated.setdefault(key, candidate)
        job.result.propositions = sorted(
            deduplicated.values(), key=lambda p: (p.start_char or 0, p.end_char or 0)
        )
        return job

    async def _assist(self, job: Job) -> list[Proposition]:
        text = job.result.canonical_text.full_text
        source_uri = job_source_uri(job)
        prompt = (
            "Identify explicit proposition content spans in this judicial text. "
            "Return only spans supported verbatim by the text. Respond with a "
            'JSON object whose top-level key "propositions" holds an array; each '
            "item has text (the exact words, copied from the document), start_char, "
            "end_char, proposition_type, asserter_role, "
            "validator_mode (or null), and disposition. Return "
            '{"propositions": []} when there are none. Allowed proposition types: '
            + ", ".join(WORKING_TAXONOMY)
            + ".\n\n"
            + text
        )
        result = await self.llm.structured(prompt, schema={
            "type": "object",
            "properties": {
                "propositions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "start_char": {"type": "integer"},
                            "end_char": {"type": "integer"},
                            "proposition_type": {
                                "type": "string",
                                "enum": list(WORKING_TAXONOMY),
                            },
                            "asserter_role": {"type": "string"},
                            "validator_mode": {"type": ["string", "null"]},
                            "disposition": {"type": "string"},
                        },
                        "required": ["text", "start_char", "end_char", "proposition_type"],
                    },
                }
            },
        })
        candidates: list[Proposition] = []
        for item in result.get("propositions", []):
            try:
                start = int(item["start_char"])
                end = int(item["end_char"])
                if "text" in item:
                    span = _locate(item["text"], text, start)
                    if span is None:
                        continue
                    start, end = span
                if not (0 <= start < end <= len(text)):
                    continue
                role = item.get("asserter_role", "party")
                validator_mode = item.get("validator_mode")
                candidates.append(Proposition(
                    id=proposition_id(
                        job.id, start, end, item["proposition_type"]
                    ),
                    start_char=start,
                    end_char=end,
                    text=text[start:end],
                    proposition_type=item["proposition_type"],
                    asserter=ActorRef(role=role),
                    validator=(
                        AdjudicatorRef(role="court", mode=validator_mode)
                        if validator_mode else None
                    ),
                    disposition=item.get("disposition", "unresolved"),
                    content_iri=proposition_content_iri(source_uri, text[start:end]),
                ))
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
        return candidates
