"""A citation is found wherever its line breaks, as in a PDF or an email."""

import pytest

from app.services.individual.citation_extractor import CitationExtractor

CITATIONS = [
    "410 U.S. 113", "848 N.W.2d 539, 543", "42 U.S.C. § 1983", "Minn. Stat. § 504B.161", "12 C.F.R. § 1026.18",
    "Fed. R. Civ. P. 56(a)",
]


async def _cites(text: str) -> list[tuple[str, str]]:
    found = await CitationExtractor().extract(text)
    for item in found:
        assert text[item.span.start:item.span.end] == item.span.text == item.mention_text
    return [(item.name, item.normalized_form) for item in sorted(found, key=lambda item: item.span.start)]


@pytest.mark.parametrize("space", ["\n", " \n", "\r\n", "  ", "\u00a0", "\t"], ids=repr)
@pytest.mark.parametrize("citation", CITATIONS)
async def test_a_break_inside_a_citation(citation, space):
    whole = await _cites(f"See {citation} (2014). It applies.")
    assert [name for name, _ in whole] == [citation]
    words = citation.split(" ")
    for cut in range(1, len(words)):
        wrapped = " ".join(words[:cut]) + space + " ".join(words[cut:])
        assert await _cites(f"Loose  text\nabove.\nSee {wrapped} (2014). It\napplies.") == whole


async def test_a_blank_line_still_ends_a_citation():
    assert await _cites("The total is 410\n\nU.S. 113 employees agree.") == []


async def test_every_later_citation_keeps_its_place():
    text = "\n".join(f"Line {i}  of the brief cites 42 U.S.C.\n § 19{i}." for i in range(80, 90))
    assert [name for name, _ in await _cites(text)] == [f"42 U.S.C. § 19{i}" for i in range(80, 90)]
