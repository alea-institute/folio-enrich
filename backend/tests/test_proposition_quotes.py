"""Model-proposed propositions are placed by their words, not by counted offsets."""

from uuid import uuid4

import pytest

from app.config import settings
from app.models.document import CanonicalText, DocumentInput
from app.models.job import Job
from app.pipeline.stages.proposition_stage import EarlyPropositionStage, _locate

TEXT = "Costs follow. The café’s\nlease ended early. Costs follow. Rent was paid."
TYPE = "Factual Statement"


class QuotingLLM:
    def __init__(self, *items: dict) -> None:
        self.items = [{"proposition_type": TYPE, **item} for item in items]
        self.schema: dict = {}

    async def structured(self, prompt: str, schema: dict, **kwargs) -> dict:
        self.schema = schema
        return {"propositions": self.items}


async def _found(monkeypatch, *items: dict) -> list[tuple[int, str]]:
    monkeypatch.setattr(settings, "proposition_extraction_enabled", True)
    job = Job(id=uuid4(), input=DocumentInput(content=TEXT))
    job.result.canonical_text = CanonicalText(full_text=TEXT)
    await EarlyPropositionStage(QuotingLLM(*items)).execute(job)
    for p in job.result.propositions:
        assert TEXT[p.start_char : p.end_char] == p.text
    return [(p.start_char, p.text) for p in job.result.propositions]


@pytest.mark.asyncio
async def test_miscounted_offsets_do_not_move_the_quote(monkeypatch) -> None:
    item = {"start_char": 3, "end_char": 20, "text": "Rent was paid"}
    assert await _found(monkeypatch, item) == [(TEXT.index("Rent"), "Rent was paid")]


@pytest.mark.asyncio
@pytest.mark.parametrize("quote", ["The café’s lease ended early", "The café's lease ended early"])
async def test_quote_matches_across_a_line_break(monkeypatch, quote) -> None:
    item = {"start_char": 0, "end_char": 5, "text": quote}
    assert await _found(monkeypatch, item) == [
        (TEXT.index("The"), "The café’s\nlease ended early")
    ]


@pytest.mark.asyncio
async def test_repeated_quote_goes_to_the_nearest_place(monkeypatch) -> None:
    second = TEXT.rindex("Costs follow")
    item = {"start_char": second + 4, "end_char": second + 9, "text": "Costs follow"}
    assert await _found(monkeypatch, item) == [(second, "Costs follow")]


@pytest.mark.parametrize(
    "text, quote, hint, start",
    [
        ("The permit was valid. All agree it was valid.", "it was valid", 0, 32),
        ("The act is void1 and the lease ended.", "The act is void", 9, 0),  # a footnote mark
    ],
)
def test_whole_words_win_over_part_of_a_word(text, quote, hint, start) -> None:
    assert _locate(quote, text, hint) == (start, start + len(quote))


@pytest.mark.asyncio
async def test_invented_quote_is_dropped(monkeypatch) -> None:
    item = {"start_char": 0, "end_char": 12, "text": "The tenant sued"}
    assert await _found(monkeypatch, item) == []


@pytest.mark.asyncio
async def test_model_is_asked_for_the_words(monkeypatch) -> None:
    monkeypatch.setattr(settings, "proposition_extraction_enabled", True)
    job = Job(id=uuid4(), input=DocumentInput(content=TEXT))
    job.result.canonical_text = CanonicalText(full_text=TEXT)
    llm = QuotingLLM()
    await EarlyPropositionStage(llm).execute(job)
    assert "text" in llm.schema["properties"]["propositions"]["items"]["required"]
