"""A party's statement is not a ruling, whichever verb reports it."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.proposition.extractor import PropositionExtractor


def _only(text: str):
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    [found] = PropositionExtractor().extract(job)
    assert text[found.start_char:found.end_char] == found.text
    return found


@pytest.mark.parametrize(
    ("text", "role", "kind"),
    [
        ("The defendant noted that the notice was late.", "defendant", "Factual Statement"),
        ("The defendant's expert found that the brakes were worn.", "defendant", "Factual Statement"),
        ("Defendant concluded that the deadline had passed.", "defendant", "Legal Proposition"),
        ("Respondent states that the notice was timely.", "respondent", "Legal Proposition"),
        ("Plaintiff agrees that the contract was signed.", "plaintiff", "Legal Proposition"),
    ],
)
def test_a_party_statement_stays_unresolved(text, role, kind):
    found = _only(text)
    assert (found.asserter.role, found.proposition_type) == (role, kind)
    assert found.disposition == "unresolved"
    assert found.validator is None


@pytest.mark.parametrize(
    "text",
    ["We agree that the trial court erred.", "The court agreed that the clause is void.",
     "The court held that the clause is void."],
)
def test_a_court_that_agrees_rules(text):
    found = _only(text)
    assert (found.asserter.role, found.proposition_type) == ("court", "Judicial Legal Conclusion")
    assert found.disposition == "accepted"


@pytest.mark.parametrize(
    "text",
    ["The parties agree that the contract was signed.",
     "Plaintiff and defendant agree that the contract was signed."],
)
def test_both_parties_still_stipulate(text):
    found = _only(text)
    assert (found.asserter.role, found.proposition_type) == ("both_parties", "stipulation")


@pytest.mark.parametrize("speaker", ["We disagree", "Plaintiff disagrees"])
def test_disagreement_keeps_its_verb(speaker):
    """Otherwise the record says the speaker asserted what the speaker rejected."""
    assert _only(f"{speaker} that the clause is void.").text == f"{speaker} that the clause is void"
