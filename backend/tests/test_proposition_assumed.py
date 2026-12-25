"""Every phrase that assumes a point without deciding it gives an assumption."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.proposition.extractor import PropositionExtractor


def _extract(text: str):
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    found = PropositionExtractor().extract(job)
    assert all(text[p.start_char : p.end_char] == p.text for p in found)
    return found


@pytest.mark.parametrize(
    "opening",
    [
        "We assume without deciding that",
        "We assume, without deciding, that",
        "The court assumes without deciding that",
        "We assume but do not decide that",
        "We assume, arguendo, that",
        "We assume for the sake of argument that",
        "The court assumed for purposes of this appeal that",
    ],
)
def test_court_assumes_without_deciding(opening):
    [found] = _extract(f"{opening} the statute applies.")
    assert found.text == "the statute applies"
    assert found.proposition_type == "arguendo assumption"
    assert found.disposition == "assumed-arguendo"
    assert found.asserter.role == "court"


@pytest.mark.parametrize(
    "opening",
    [
        "Assuming without deciding that",
        "Assuming, without deciding, that",
        "Assuming arguendo that",
        "Even assuming that",
        "Even if we assume that",
    ],
)
def test_assumption_that_opens_a_sentence(opening):
    [found] = _extract(f"{opening} the statute applies, the claim fails.")
    assert (found.text, found.proposition_type) == ("the statute applies", "arguendo assumption")


def test_a_long_aside_after_that_still_leaves_an_assumption():
    [found] = _extract(
        "We may assume, without deciding, that negligence, not at large or in relation "
        "to the plaintiff, would entail liability for any and all consequences, however "
        "novel or extraordinary."
    )
    assert found.proposition_type == "arguendo assumption"


@pytest.mark.parametrize(
    "text",
    [
        "We assume that the jury followed its instructions.",
        "We assume the jury followed its instructions.",
        "We assume the motion was timely.",
        "The tenant assumed the lease and the landlord is bound.",
    ],
)
def test_an_unqualified_assumption_is_not_arguendo(text):
    [found] = _extract(text)
    assert found.proposition_type == "Judicial Legal Conclusion"


@pytest.mark.parametrize(
    ("text", "assumed"),
    [
        (
            "Even if the contract was valid, and even if the notice was timely, the claim fails.",
            ["the contract was valid", "the notice was timely"],
        ),
        (
            "Even if the contract was valid, the claim fails, even if the notice was late.",
            ["the contract was valid", "the notice was late"],
        ),
        (
            "The claim fails even if the contract was valid or even if the notice was timely.",
            ["the contract was valid", "the notice was timely"],
        ),
        (
            "Even if, as plaintiff contends, the contract was valid, the claim fails.",
            ["the contract was valid"],
        ),
        (
            "Even if the contract was valid, as plaintiff contends, the claim fails.",
            ["the contract was valid"],
        ),
        (
            "Even if the notice was late and the contract was void, the claim survives.",
            ["the notice was late and the contract was void"],
        ),
    ],
)
def test_every_even_if_clause_stands_alone(text, assumed):
    found = [p for p in _extract(text) if p.proposition_type == "arguendo assumption"]
    assert [p.text for p in found] == assumed
