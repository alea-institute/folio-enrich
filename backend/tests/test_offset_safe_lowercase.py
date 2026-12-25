"""Case-insensitive lookups must return offsets into the original text."""

from __future__ import annotations

import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.document import TextChunk
from app.services.individual.llm_individual_identifier import LLMIndividualIdentifier
from app.services.matching.aho_corasick import AhoCorasickMatcher
from app.services.matching.casefold import lower_same_length
from app.services.property.llm_property_identifier import LLMPropertyIdentifier

TEXT = "İstanbul İnşaat signed the Contract in İzmir. The Lender Breached it."


def _chunk(text: str) -> TextChunk:
    return TextChunk(text=text, start_offset=100, end_offset=100 + len(text), chunk_index=0)


def _llm(payload: dict) -> MagicMock:
    llm = MagicMock()
    llm.structured = AsyncMock(return_value=payload)
    return llm


def test_no_character_changes_length():
    everything = [chr(c) for c in range(sys.maxunicode + 1) if not 0xD800 <= c <= 0xDFFF]
    assert [c for c in everything if len(lower_same_length(c)) != 1] == []


@pytest.mark.parametrize("text", ["The Court RULED.", "ΑΣ Société Générale", "straße ẞ", ""])
def test_other_text_lowercases_as_before(text):
    assert lower_same_length(text) == text.lower()


@pytest.mark.parametrize("pattern", ["contract", "Lender", "İzmir"])
def test_pattern_match_span_covers_the_matched_words(pattern):
    matcher = AhoCorasickMatcher()
    matcher.add_pattern(pattern)

    [match] = matcher.search(TEXT)

    assert TEXT[match.start:match.end].lower() == pattern.lower()


async def test_llm_individual_span_covers_the_mention():
    llm = _llm({"individuals": [{"name": "Lender", "mention_text": "the lender", "confidence": 0.8}]})

    [found] = await LLMIndividualIdentifier(llm).identify_individuals(_chunk(TEXT), [], [])

    assert TEXT[found.span.start - 100:found.span.end - 100] == "The Lender"


async def test_llm_property_span_covers_the_verb(monkeypatch):
    monkeypatch.setattr(
        "app.services.property.llm_property_identifier.FolioService.get_instance",
        lambda *_: MagicMock(get_all_property_labels=dict),
    )
    llm = _llm({"properties": [{"property_text": "breached", "confidence": 0.8}]})

    [found] = await LLMPropertyIdentifier(llm).identify_properties(_chunk(TEXT), [], [])

    assert TEXT[found.span.start - 100:found.span.end - 100] == "Breached"
