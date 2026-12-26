"""A contract's own section numbers are never recorded as statutes that nobody cited."""

import pytest

from app.services.individual.citation_extractor import CitationExtractor


async def _cites(text: str) -> list[tuple[str, str | None]]:
    found = await CitationExtractor().extract(text)
    for item in found:
        assert text[item.span.start:item.span.end] == item.span.text == item.mention_text
    return [(item.mention_text, item.normalized_form) for item in sorted(found, key=lambda item: item.span.start)]


async def test_a_merger_agreements_sections_stay_its_own():
    assert await _cites(
        "The parties shall file a certificate under 8 Del. C. § 251.\n\nSection 3.3 SEC Documents. The Company has "
        "filed all reports. Except as set forth in Section 3.4 of the Company Disclosure Letter, none is pending."
    ) == [("8 Del. C. § 251", "8 Del. Code § 251"), ("Section 3.3", None), ("Section 3.4", None)]


async def test_a_section_the_statute_does_not_have_keeps_its_whole_number():
    found = await _cites("Reports under 15 U.S.C. § 78a are filed. Except as in Section 3.4.1 of the Letter, none.")
    assert found == [("15 U.S.C. § 78a", None), ("Section 3.4.1", None)]


async def test_a_heading_number_is_no_citation():
    found = await _cites("Tenant shall comply with Minn. Stat. § 504B.161.\n\n4.3 Hazardous Materials. None are allowed.")
    assert found == [("Minn. Stat. § 504B.161", None)]


async def test_a_bare_section_sign_is_no_citation():
    assert await _cites("(Compl. ¶ 14, Ex. A § 5.2.) The motion is denied.") == []


@pytest.mark.parametrize(("text", "short", "authority"), [
    ("See 42 U.S.C. § 1983. Section 1983 applies.", "Section 1983", "42 U.S.C. § 1983"),
    ("See 42 U.S.C. § 1983. Section 1983(b) applies.", "Section 1983(b)", "42 U.S.C. § 1983(b)"),
    ("See 42 U.S.C. § 1983. Fees follow under § 1988.", "§ 1988", "42 U.S.C. § 1988"),
    ("See 42 U.S.C. § 1983. Id. § 1985.", "Id. § 1985", "42 U.S.C. § 1985"),
    ("See Minn. Stat. § 504B.161. Section 504B.165 differs.", "Section 504B.165", "Minn. Stat. § 504B.165"),
    ("See Minn. Stat. §§ 504B.161, 504B.165 and 504B.171.", "504B.171", "Minn. Stat. § 504B.171"),
    ("See Fed. R. Civ. P. 56(a). Rule 12(b)(6) differs.", "Rule 12(b)(6)", "Fed. R. Civ. P. 12(b)(6)"),
])
async def test_a_true_short_form_keeps_its_authority(text, short, authority):
    assert (short, authority) in await _cites(text)


async def test_a_section_that_citeurl_cannot_name_stays():
    text = "Under Va. Code Ann. § 8.01-581.1, the claim fails. Under Section 1983, it stands. So does § 402A."
    found = [item.mention_text for item in await CitationExtractor().extract(text)]
    assert found == ["Va. Code Ann. § 8.01-581.1", "Section 1983", "§ 402A"]
