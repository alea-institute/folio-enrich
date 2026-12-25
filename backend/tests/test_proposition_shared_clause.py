"""Two speakers who share one clause each get a proposition."""

from uuid import uuid4

import pytest

from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.pipeline.stages.proposition_stage import EarlyPropositionStage
from app.services.proposition.extractor import PropositionExtractor


def _job(text: str) -> Job:
    job = Job(id=uuid4(), input=DocumentInput(content=text))
    job.result.canonical_text = CanonicalText(full_text=text)
    return job


def _claims(text: str) -> list[tuple[str, str]]:
    found = PropositionExtractor().extract(_job(text))
    assert all(text[p.start_char : p.end_char] == p.text for p in found)
    assert len({p.id for p in found}) == len(found)
    return [(p.asserter.role.value, p.text) for p in found]


@pytest.mark.parametrize(
    ("text", "claims"),
    [
        (
            "Plaintiff alleges, and defendant denies, that the brakes failed.",
            [
                ("defendant", "defendant denies, that the brakes failed"),
                ("plaintiff", "the brakes failed"),
            ],
        ),
        (
            "Plaintiff alleges and defendant denies that the contract was signed.",
            [
                ("defendant", "defendant denies that the contract was signed"),
                ("plaintiff", "the contract was signed"),
            ],
        ),
        (
            "The plaintiff contends, and the defendant disputes, that the notice was timely.",
            [
                ("defendant", "the defendant disputes, that the notice was timely"),
                ("plaintiff", "the notice was timely"),
            ],
        ),
        (
            "Plaintiff argues, but defendant disagrees, that the clause is void.",
            [
                ("defendant", "defendant disagrees, that the clause is void"),
                ("plaintiff", "the clause is void"),
            ],
        ),
        (
            "Plaintiff alleges, and defendant does not dispute, that the brakes failed.",
            [
                ("defendant", "defendant does not dispute, that the brakes failed"),
                ("plaintiff", "the brakes failed"),
            ],
        ),
        (
            "Plaintiff alleges, and defendant admits, that the brakes failed.",
            [("plaintiff", "the brakes failed"), ("defendant", "the brakes failed")],
        ),
        (
            "Appellant contends, and we agree, that the trial court erred.",
            [("appellant", "the trial court erred"), ("court", "the trial court erred")],
        ),
    ],
)
def test_both_speakers_are_recorded(text, claims):
    assert _claims(text) == claims


@pytest.mark.parametrize(
    "text",
    [
        "The court agreed and plaintiff argued that the clause is void.",
        "Plaintiff alleges fraud, and defendant argues that the clause is void.",
        "Plaintiff appeals, and defendant argues, that the clause is void.",
    ],
)
def test_a_verb_with_no_part_in_the_clause_claims_nothing(text):
    [(role, claim)] = _claims(text)
    assert claim == "the clause is void"
    assert role == ("plaintiff" if "plaintiff argued" in text else "defendant")


def test_a_court_ruling_and_a_party_claim_stay_distinct():
    text = "Appellant contends, and we agree, that the trial court erred."
    party, court = PropositionExtractor().extract(_job(text))
    assert (party.disposition, court.disposition) == ("unresolved", "accepted")


@pytest.mark.asyncio
async def test_the_stage_keeps_two_speakers_of_one_type(monkeypatch):
    monkeypatch.setattr("app.config.settings.proposition_extraction_enabled", True)
    job = _job("Plaintiff alleges, and defendant admits, that the brakes failed.")
    first = (await EarlyPropositionStage().execute(job)).result.propositions
    assert [p.asserter.role.value for p in first] == ["plaintiff", "defendant"]
    again = (await EarlyPropositionStage().execute(job)).result.propositions
    assert [p.id for p in again] == [p.id for p in first]
