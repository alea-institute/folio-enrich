"""The blank line above a signature is no subject or object of a sentence."""

import pytest

from app.services.dependency.parser import DependencyParser, _is_blank

pytest.importorskip("en_core_web_sm")

SIGNATURES = (
    "IN WITNESS WHEREOF, the parties have caused this Agreement to be executed.\n\n"
    "SOLSTICE HEALTH PARTNERS, LLC\n\nBy: ______________________\n\nName: Priscilla Vandermeer\n\n"
    "BRAMWELL DATA SERVICES, INC.\n\nBy: ______________________\n\nName: Osagie Trent\n\n"
    "This Statement of Work No. 1 is issued under the Master Services Agreement. "
    "Provider shall complete acceptance testing."
)


def test_no_triple_is_about_a_blank():
    triples, _, _ = DependencyParser().extract_triples_and_pos(SIGNATURES)
    assert [t for t in triples if not any(c.isalnum() for c in t.subject) or not any(c.isalnum() for c in t.object)] == []
    assert ("Provider", "complete", "acceptance testing") in [(t.subject, t.predicate, t.object) for t in triples]


@pytest.mark.parametrize(("text", "blank"), [
    ("_", True), ("____\n", True), (".", True), ("\u2026", True), ("[agent]", False), ("$", False), ("\u00a7", False), ("5", False), ("A_1", False),
])
def test_what_is_blank(text, blank):
    assert _is_blank(text) is blank
