"""A clause's span leaves out the "and" that introduces the next clause."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.services.proposition.extractor import PropositionExtractor


@pytest.mark.parametrize(
    ("text", "first"),
    [
        (
            "Plaintiff alleges that the brakes failed, and defendant denies that they failed.",
            "the brakes failed",
        ),
        (
            "Plaintiff argues that the clause is void, but defendant argues that it is valid.",
            "the clause is void",
        ),
        (
            "Plaintiff alleges that the brakes failed and that the seller knew.",
            "the brakes failed and that the seller knew",
        ),
        ("The court held that the agency may do so.", "the agency may do so"),
        ("Plaintiff argues that the rent was not paid yet.", "the rent was not paid yet"),
        (
            "Defendant contends that the deadline has not passed yet, but plaintiff disagrees.",
            "the deadline has not passed yet",
        ),
    ],
)
def test_span_ends_with_its_own_clause(text, first):
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    found = PropositionExtractor().extract(job)
    assert found[0].text == first
    assert all(text[p.start_char : p.end_char] == p.text for p in found)
