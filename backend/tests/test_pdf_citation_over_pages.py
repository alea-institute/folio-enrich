"""A citation that a page break cuts after an abbreviation stays one citation."""

import asyncio

import pytest

from app.services.individual.citation_extractor import CitationExtractor
from app.services.ingestion.pdf_ingestor import _join_pages


def _read(end: str, start: str) -> str:
    return _join_pages([(1, end), (2, start)])


@pytest.mark.parametrize(("end", "start", "citation"), [
    ("The rule is settled. See Celotex Corp. v. Catrett, 477 U.S.", "317, 322 (1986). It governs.", "477 U.S. 317, 322"),
    ("The rule is settled. See Specht v. Netscape, 306 F.3d", "17, 31 (2d Cir. 2002). It governs.", "306 F.3d 17, 31"),
    ("The court has jurisdiction under 28 U.S.C.", "§ 1331, as pleaded.", "28 U.S.C. § 1331"),
    ("The court has jurisdiction under 28 U.S.C. §", "1331, as pleaded.", "28 U.S.C. § 1331"),
])
def test_the_citation_is_whole(end, start, citation):
    text = _read(end, start)
    assert "\n\n" not in text
    found = asyncio.run(CitationExtractor().extract(" ".join(text.split())))
    assert citation in [item.mention_text for item in found]


@pytest.mark.parametrize(("end", "start"), [
    ("The motion fails under Fed. R. Civ. P.", "56(a), and the claim stands."),
    ("The court relied on Celotex Corp. v.", "Catrett, which governs."),
])
def test_a_rule_and_a_case_name_go_on(end, start):
    assert _read(end, start) == f"{end}\n{start}"


@pytest.mark.parametrize(("end", "start"), [
    ("The claim arises under 28 U.S.C.", "12. The plaintiff lives in Iowa."),
    ("The lease ended in May.", "317 people came."),
    ("It was signed by 5 Acme Inc", "12 boxes came."),
    ("The parties signed the lease with Acme Inc.", "12 boxes came."),
])
def test_other_pages_stay_apart(end, start):
    assert _read(end, start) == f"{end}\n\n{start}"
