"""A reply's quoted lines do not put a ">" inside a sentence, a name, or a term."""

from types import SimpleNamespace

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.individual import entity_extractors
from app.services.ingestion.registry import ingest

LONG = "The tenant claims that the landlord committed a breach of"


def _read(body: str) -> str:
    source = f"From: a@example.com\nContent-Type: text/plain; charset=utf-8\n\n{body}\n"
    return ingest(DocumentInput(content=source, format=DocumentFormat.EMAIL)).split("\n\n", 1)[1].strip("\n")


@pytest.mark.parametrize(("body", "read"), [
    (f"> {LONG}\n> contract. It is wrong.", f"> {LONG} contract. It is wrong."),
    (f">{LONG}\n>contract.", f">{LONG} contract."),
    (f"> > {LONG}\n> > contract.", f"> > {LONG} contract."),
    (f"> > {LONG}\n> contract.\n> > Next.", f"> > {LONG} contract.\n> > Next."),
    (f"> > {LONG} the Older Workers Benefit\n> Protection Act.", f"> > {LONG} the Older Workers Benefit Protection Act."),
    (f"> {LONG}\r\n> contract.", f"> {LONG} contract."),
], ids=["one", "no-space", "two-deep", "wrapped-anew", "wrapped-anew-capital", "crlf"])
def test_a_wrapped_line_joins_its_sentence(body, read):
    assert _read(body) == read


@pytest.mark.parametrize("body", [
    f"> {LONG} contract?\nNo, it did not.",
    f"> {LONG} contract?\n>\n> Please reply.",
    "> Priya Raman\n> Partner\n> Chicago, Illinois 60606",
    f"> {LONG} contract;\n> 2. the notice was late; and\n> (c) the rent was paid.",
    f"> > {LONG} contract?\n> No, it did not.",
    f"{LONG}\ncontract. It is > 5.",
], ids=["reply-between", "blank", "signature", "list", "answer-one-level-up", "own-text"])
def test_other_lines_stay_apart(body):
    assert _read(body) == body


@pytest.mark.timeout(10)
def test_a_huge_quotation_is_read_in_linear_time():
    assert len(_read(f"> {LONG}\n" * 60_000).splitlines()) == 1


def test_a_name_ends_before_the_next_quoted_line(monkeypatch):
    text = "> Priya Raman\n> Partner | Calder & Lindqvist LLP\n> > 233 South Wacker Drive"
    name = "Calder & Lindqvist LLP"
    start = text.index(name)
    found = SimpleNamespace(text=f"{name}\n> >", start_char=start, label_="ORG")
    monkeypatch.setattr(entity_extractors, "_ents_cache", None)
    monkeypatch.setattr(entity_extractors, "_get_spacy_nlp", lambda: lambda _: SimpleNamespace(ents=[found]))
    assert entity_extractors._spacy_entities(text) == [(name, start, start + len(name), "ORG")]
    monkeypatch.setattr(entity_extractors, "_ents_cache", None)
