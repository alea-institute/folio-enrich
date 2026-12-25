"""An "even if" assumption covers its own clause and no more."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.proposition.extractor import PropositionExtractor


def _extract(text: str):
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    return PropositionExtractor().extract(job)


def _assumed(text: str) -> list[str]:
    found = [p for p in _extract(text) if p.proposition_type == "arguendo assumption"]
    assert all(text[p.start_char : p.end_char] == p.text for p in found)
    return [p.text for p in found]


@pytest.mark.parametrize(
    "text, assumed",
    [
        (
            "Even if the contract was valid, the plaintiff's claim fails as a matter of law.",
            ["the contract was valid"],
        ),
        ("Even if true, the allegation does not state a claim.", ["true"]),
        ("The claim fails, even if timely, because no duty existed.", ["timely"]),
        ("The plaintiff cannot recover even if the contract was valid.", ["the contract was valid"]),
        (
            "In short.\n\nEven if the café’s lease was void, the tenant must pay.",
            ["the café’s lease was void"],
        ),
    ],
)
def test_assumption_stops_at_its_clause(text, assumed) -> None:
    assert _assumed(text) == assumed


def test_words_that_merely_end_in_even_are_not_a_marker() -> None:
    text = "Seven if not eight witnesses testified that the light was red."
    assert _assumed(text) == []
    assert [p.text for p in _extract(text)] == ["the light was red"]
