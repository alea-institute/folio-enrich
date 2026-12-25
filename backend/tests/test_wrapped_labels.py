"""A concept keeps its tag when a line wraps in the middle of its name."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models.document import CanonicalText
from app.models.job import Job
from app.pipeline.stages.entity_ruler_stage import EntityRulerStage
from app.pipeline.stages.llm_concept_stage import LLMConceptStage
from app.pipeline.stages.resolution_stage import ResolutionStage
from app.pipeline.stages.string_match_stage import StringMatchStage
from app.services.entity_ruler.ruler import FOLIOEntityRuler
from app.services.folio.folio_service import FOLIOConcept, FolioService, LabelInfo
from app.services.matching.aho_corasick import AhoCorasickMatcher
from app.services.matching.linewrap import join_wrapped_lines

WRAPPED = (
    "The plaintiff alleges a breach of\ncontract by the tenant, and she sues under the Fair\n"
    "Housing Act as well."
)
LABELS = ("breach of contract", "fair housing act", "security deposit")
FOUND = ["breach of\ncontract", "Fair\nHousing Act"]


def _labels() -> dict[str, LabelInfo]:
    return {
        label: LabelInfo(
            concept=FOLIOConcept(
                iri=f"https://example.org/{i}", preferred_label=label.title(),
                alternative_labels=[], definition="", branch="Area of Law", parent_iris=[],
            ),
            label_type="preferred", matched_label=label,
        )
        for i, label in enumerate(LABELS)
    }


def _job(text: str) -> Job:
    job = Job()
    job.result.canonical_text = CanonicalText(full_text=text)
    return job


def _spans(job: Job) -> list[str]:
    text = job.result.canonical_text.full_text
    for ann in job.result.annotations:
        assert text[ann.span.start:ann.span.end] == ann.span.text
    return [ann.span.text for ann in job.result.annotations]


async def test_ruler_tags_a_wrapped_label():
    ruler = FOLIOEntityRuler()
    ruler.load_patterns(_labels())
    stage = EntityRulerStage(ruler=ruler)
    stage._patterns_loaded = True
    job = await stage.execute(_job(WRAPPED))

    assert _spans(job) == FOUND
    # Later stages look the concept up by this text, so it holds no line break.
    assert [a.concepts[0].concept_text for a in job.result.annotations] == [
        "breach of contract", "Fair Housing Act",
    ]


async def test_string_match_tags_a_wrapped_label(monkeypatch):
    service = SimpleNamespace(get_all_labels=_labels)
    monkeypatch.setattr(FolioService, "get_instance", lambda *_: service)
    job = _job(WRAPPED)
    job.result.metadata["resolved_concepts"] = [
        {"concept_text": label, "folio_iri": f"https://example.org/{i}", "confidence": 0.9}
        for i, label in enumerate(LABELS)
    ]
    assert _spans(await StringMatchStage().execute(job)) == FOUND


def test_model_concept_finds_its_wrapped_mention():
    concept = SimpleNamespace(
        concept_text="Breach of Contract", folio_iri=None, branches=[], confidence=0.9,
    )
    [tag] = LLMConceptStage._build_preliminary_annotations([concept], WRAPPED)
    assert tag["span"]["text"] == "breach of\ncontract"


def test_context_of_a_wrapped_mention_is_its_sentence():
    text = f"First sentence. {WRAPPED}"
    assert ResolutionStage._sentence_context(text, "breach of contract") == WRAPPED


@pytest.mark.parametrize("text", [
    "Security\nDeposit\n$5,000",  # table cells or list items
    "breach of\n\ncontract",  # a new paragraph
    "The parties signed one breach of the long line.\nContract",
])
def test_separate_lines_do_not_form_a_label(text):
    matcher = AhoCorasickMatcher()
    for label in LABELS:
        matcher.add_pattern(label)
    assert matcher.search(text) == []


@pytest.mark.parametrize("text", [
    "", "\n", "\na", "a\n", "\n\n\n", "a\nb\nc", "a\n\nb\nC", "x" * 40 + "\nY\nZ\nz", "İ" * 40 + "\nİ",
])
def test_joining_moves_no_character(text):
    joined = join_wrapped_lines(text)
    assert len(joined) == len(text)
    assert joined.replace(" ", "\n") == text.replace(" ", "\n")
