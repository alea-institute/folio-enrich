"""Deduplication must not fold distinct entities into one another."""

from __future__ import annotations

import pytest

from app.models.annotation import Individual, IndividualClassLink, Span
from app.services.individual.deduplicator import deduplicate
from app.services.individual.entity_extractors import (
    ConditionExtractor,
    DurationExtractor,
    EntityExtractorRunner,
    MonetaryAmountExtractor,
)


def _individual(name: str, start: int, *, source: str, label: str = "", mention: str = "") -> Individual:
    mention = mention or name
    return Individual(
        name=name,
        mention_text=mention,
        span=Span(start=start, end=start + len(mention), text=mention),
        source=source,
        confidence=0.9,
        class_links=[IndividualClassLink(folio_label=label)] if label else [],
    )


def test_place_name_survives_a_conditional_word_it_contains():
    # "California" contains the letters "if", which the condition extractor emits.
    condition = _individual("if", 0, source="regex", label="Condition")
    place = _individual("California", 40, source="spacy_ner", label="Location")

    result = deduplicate([condition, place])

    assert {i.name for i in result} == {"if", "California"}
    assert [link.folio_label for link in condition.class_links] == ["Condition"]


async def test_distinct_amounts_and_periods_survive_extraction():
    text = "The buyer paid $5, then $500, then $5 million. Cure within 5 days, or within 15 days."
    runner = EntityExtractorRunner(
        [MonetaryAmountExtractor(), DurationExtractor(), ConditionExtractor()]
    )

    result = deduplicate(await runner.extract(text))

    assert {i.name for i in result} == {"$5", "$500", "$5 million", "5 days", "15 days"}


@pytest.mark.parametrize(
    ("shorter", "longer"),
    [
        ("Minn. Stat. § 609.1", "Minn. Stat. § 609.10"),
        ("42 U.S.C. § 198", "42 U.S.C. § 1983"),
        ("Minn. Stat. § 609", "Minn. Stat. § 609.02"),
    ],
)
def test_distinct_citations_sharing_a_prefix_stay_separate(shorter, longer):
    result = deduplicate([
        _individual(shorter, 0, source="citeurl"),
        _individual(longer, 100, source="citeurl"),
    ])

    assert {i.name for i in result} == {shorter, longer}


@pytest.mark.parametrize(
    ("full", "short"),
    [("John Smith", "Smith"), ("Acme Holdings, Inc.", "Acme Holdings"), ("42 U.S.C. § 1983", "§ 1983")],
)
def test_whole_word_short_forms_still_merge(full, short):
    result = deduplicate([
        _individual(full, 0, source="spacy_ner"),
        _individual(short, 100, source="llm"),
    ])

    assert [i.name for i in result] == [full]


def test_nameless_individual_does_not_match_everything():
    result = deduplicate([
        _individual("John Smith", 0, source="spacy_ner"),
        _individual("", 100, source="llm", mention="the witness"),
    ])

    assert len(result) == 2


def test_merged_citation_outranks_a_later_llm_mention():
    # The early pass merges eyecite + spaCy into a "hybrid"; the LLM pass then
    # deduplicates again and must not replace the verified citation record.
    citation = _individual("410 U.S. 113", 12, source="eyecite", label="Caselaw")
    citation.normalized_form = "Roe v. Wade, 410 U.S. 113 (1973)"
    citation.url = "https://example.test/410/113"
    early = deduplicate([citation, _individual("U.S. 113", 16, source="spacy_ner")])
    assert early[0].source == "hybrid"

    llm = _individual("Roe v. Wade", 0, source="llm", mention="Roe v. Wade 410 U.S. 113")
    result = deduplicate([*early, llm])

    assert len(result) == 1
    assert result[0].name == "410 U.S. 113"
    assert (result[0].span.start, result[0].span.end) == (12, 24)
