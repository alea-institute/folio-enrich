from __future__ import annotations

import logging
from functools import partial

from app.models.annotation import ConceptMatch
from app.models.document import TextChunk
from app.services.llm.base import LLMProvider
from app.services.llm.batch import (
    gather_bounded,
    result_rows,
    row_confidence,
    row_strings,
    row_text,
)
from app.services.llm.prompts.concept_identification import (
    build_concept_identification_prompt,
)

logger = logging.getLogger(__name__)


class LLMConceptIdentifier:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def identify_concepts(
        self, chunk: TextChunk, ontology_id: str = "folio"
    ) -> list[ConceptMatch]:
        """Extract concepts from one chunk, or none if the request fails."""
        return (await self.identify_concepts_batch([chunk], ontology_id))[chunk.chunk_index]

    async def _request(self, chunk: TextChunk, ontology_id: str) -> list[ConceptMatch]:
        result = await self.llm.structured(
            build_concept_identification_prompt(chunk.text, ontology_id),
            schema={
                "type": "object",
                "properties": {
                    "concepts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "concept_text": {"type": "string"},
                                "branch_hints": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "confidence": {"type": "number"},
                            },
                        },
                    }
                },
            },
        )
        return [
            ConceptMatch(
                concept_text=row_text(row, "concept_text"),
                branches=row_strings(row, "branch_hints"),
                confidence=row_confidence(row, default=0.0),
                source="llm",
            )
            for row in result_rows(result, "concepts")
            if row_text(row, "concept_text").strip()
        ]

    async def identify_concepts_batch(
        self,
        chunks: list[TextChunk],
        ontology_id: str = "folio",
        *,
        errors: list[Exception] | None = None,
    ) -> dict[int, list[ConceptMatch]]:
        """Extract concepts from every chunk. Each failed request joins *errors*."""
        results = await gather_bounded(
            partial(self._request, chunk, ontology_id) for chunk in chunks
        )
        output: dict[int, list[ConceptMatch]] = {}
        for chunk, result in zip(chunks, results, strict=True):
            if isinstance(result, Exception):
                logger.error(
                    "LLM concept identification failed for chunk %d",
                    chunk.chunk_index, exc_info=result,
                )
                if errors is not None:
                    errors.append(result)
                result = []
            output[chunk.chunk_index] = result
        return output
