"""Each section in "28 U.S.C. §§ 1331 and 1343(a)(3)" is a citation, and not only the first."""

import asyncio
import time

import pytest

from app.services.individual.citation_extractor import CitationExtractor


def _citations(text: str) -> list[tuple[str, str | None]]:
    found = sorted(asyncio.run(CitationExtractor().extract(text)), key=lambda item: item.span.start)
    assert all(text[item.span.start:item.span.end] == item.mention_text for item in found)
    return [(item.mention_text, item.normalized_form) for item in found]


@pytest.mark.parametrize(("text", "later"), [
    ("Under 28 U.S.C. §§ 1331 and 1343(a)(3), because", [("1343(a)(3)", "28 U.S.C. § 1343(a)(3)")]),
    ("See 42 U.S.C. §§ 1981, 1983, and 1985(3).", [("1983", "42 U.S.C. § 1983"), ("1985(3)", "42 U.S.C. § 1985(3)")]),
    ("See 15 U.S.C. §§ 78j(b) & 78t(a).", [("78t(a)", "15 U.S.C. § 78t(a)")]),
    ("See 17 C.F.R. §§ 240.10b-5, 240.14a-9.", [("240.14a-9", "17 C.F.R. § 240.14a-9")]),
    ("See 28 U.S.C. §§ 1331\nand 1332.", [("1332", "28 U.S.C. § 1332")]),
])
def test_the_later_sections_are_read(text, later):
    assert _citations(text)[1:] == later


@pytest.mark.parametrize("text", [
    "Under 28 U.S.C. § 1331 and 1343 other rules, it is so.",
    "Under 28 U.S.C. §§ 1331, and 30 days later, it moved.",
    "Under 28 U.S.C. §§ 1331, 12 March 2024 being the date.",
    "Under 28 U.S.C. §§ 1331, 5.5% is due.",
    "Under 28 U.S.C. §§ 1331 et seq., and 5 people came.",
])
def test_other_numbers_are_no_sections(text):
    assert len(_citations(text)) == 1


def test_the_next_citation_keeps_its_volume():
    assert [name for name, _ in _citations("See 28 U.S.C. §§ 1331, 1332, 42 U.S.C. § 1983.")] == [
        "28 U.S.C. §§ 1331", "1332", "42 U.S.C. § 1983"]


def test_a_series_that_was_read_before_is_not_read_twice():
    names = [name for name, _ in _citations("See Minn. Stat. §§ 504B.161, 504B.165 and 504B.171.")]
    assert names == ["Minn. Stat. §§ 504B.161", "504B.165", "504B.171"]


@pytest.mark.timeout(60)
def test_a_very_long_series_is_read_in_time():
    text = "See 28 U.S.C. §§ 1331" + "".join(f", {number}" for number in range(1332, 3332)) + "."
    began = time.monotonic()
    assert len(_citations(text)) >= 2000
    assert time.monotonic() - began < 30


@pytest.mark.parametrize("text", [
    "Under 42 U.S.C. §§ 1983 and 1985, 5 plaintiffs sued.",
    "Under 42 U.S.C. §§ 1983 and 1985, and 14 officers were named.",
    "Under 42 U.S.C. §§ 1983 & 1985, 2020 filings rose.",
])
def test_the_section_after_and_ends_the_series(text):
    assert [name for name, _ in _citations(text)] == ["42 U.S.C. §§ 1983", "1985"]
