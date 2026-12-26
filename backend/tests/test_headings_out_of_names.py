"""The language model reads headings as people and organizations. The rules around it do not."""

from types import SimpleNamespace

import pytest

from app.services.individual import entity_extractors


@pytest.fixture
def names(monkeypatch):
    def find(text: str, *found: tuple[str, str]) -> list[str]:
        """What is left of the names that the model *found*, each given with its label."""
        ents = [
            SimpleNamespace(text=name, start_char=text.index(name), label_=label)
            for name, label in found
        ]
        monkeypatch.setattr(entity_extractors, "_ents_cache", None)
        monkeypatch.setattr(entity_extractors, "_get_spacy_nlp", lambda: lambda _: SimpleNamespace(ents=ents))
        left = entity_extractors._spacy_entities(text)
        assert all(text[start:end] == name for name, start, end, _ in left)
        return [name for name, *_ in left]

    yield find
    entity_extractors._ents_cache = None


@pytest.mark.parametrize(("text", "name", "label"), [
    ("ARTICLE VI Conditions to the Merger\nText.", "ARTICLE VI Conditions", "ORG"),
    ("Section 1.3 Effective Time. At the Closing, it files.", "Section 1.3 Effective Time", "ORG"),
    ("6.3 Waiver of Subrogation. Each party waives.", "6.3 Waiver of Subrogation", "PERSON"),
    ("6.3 Waiver of Subrogation. Each party waives.", "Waiver of Subrogation", "PERSON"),
    ("I. BACKGROUND\n\nIt began.\n\nII. FACTS", "I. BACKGROUND", "PERSON"),
    ("A. Breach\nText.\nB. Negligence\nIts negligence is clear.", "B. Negligence", "PERSON"),
    ("A. Text\nB. Conversion\nConversion is a tort. The conversion ended.", "B. Conversion\nConversion", "ORG"),
    ("> Section 2. Notices\n> Text.", "Section 2. Notices", "ORG"),
])
def test_a_heading_is_no_name(names, text, name, label):
    assert names(text, (name, label)) == []


@pytest.mark.parametrize(("text", "name", "label", "left"), [
    ("Section 4.2 Northgate Mills shall pay the rent.", "Section 4.2 Northgate Mills", "ORG", "Northgate Mills"),
    ("4 The Court assumes that it applies.", "4 The Court", "ORG", "The Court"),
    ("1. Parties\nJane Roe is the tenant.", "Parties\nJane Roe", "PERSON", "Jane Roe"),
    ("1. John Smith\n2. Mary Jones", "2. Mary Jones", "PERSON", "Mary Jones"),
])
def test_a_name_loses_its_label(names, text, name, label, left):
    assert names(text, (name, label)) == [left]


@pytest.mark.parametrize(("text", "name", "label"), [
    ("Signed by\nJ. Smith\nPresident", "J. Smith", "PERSON"),
    ("A. John Smith\nB. Mary Jones", "Mary Jones", "PERSON"),
    ("1. Acme Trust Corporation.\n2. Beta LLC.\nThe trust pays.", "Acme Trust Corporation", "ORG"),
    ("1. Minnesota\n2. Iowa", "Minnesota", "GPE"),
    ("3.1 The tenant shall comply with every rule of the National Labor\nRelations Board.",
     "the National Labor\nRelations Board", "ORG"),
    ("The parties met Jane Roe.", "Jane Roe", "PERSON"),
    ("See Section 5.2 of the lease with Acme Bank.", "Acme Bank", "ORG"),
])
def test_a_true_name_stays_whole(names, text, name, label):
    assert names(text, (name, label)) == [name]


def test_the_letters_of_a_transcript_are_no_initials(names):
    text = "     Q.   Please state your name.\n     A.   Harold James Whitcombe."
    assert names(text, ("Q.   Please", "PERSON"), ("A.   Harold James Whitcombe", "PERSON")) == ["Harold James Whitcombe"]


def test_dates_and_amounts_are_left_alone(names):
    assert names("1.1 Term. June 1, 2024.", ("1.1", "CARDINAL"), ("June 1, 2024", "DATE")) == ["1.1", "June 1, 2024"]


@pytest.mark.timeout(10)
def test_very_many_names_on_one_line_are_read_quickly(names):
    text = "x " * 1_000_000
    ents = [("x", start, start + 1, "ORG") for start in range(0, 200_000, 10)]
    assert entity_extractors._without_headings(text, ents) == ents


@pytest.mark.parametrize(("name", "label", "text"), [
    ("Mark Young", "PERSON", "1. Mark Young\n2. Ann Lee\nThe mark is hers."),
    ("Wells Fargo", "ORG", "1. Wells Fargo\n2. Acme\nThe wells are dry."),
    ("Will Hunt", "PERSON", "A. Will Hunt\nB. Ann Lee\nThe tenant will pay."),
])
def test_a_listed_name_that_holds_a_plain_word_stays(names, name, label, text):
    assert names(text, (name, label)) == [name]
