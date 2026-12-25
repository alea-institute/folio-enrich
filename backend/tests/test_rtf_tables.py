"""An RTF table reads like the same table in Word or HTML: one cell per line."""

import base64

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest
from app.services.normalization.normalizer import normalize_whitespace

ROW = r"\trowd\cellx3000\cellx6000\intbl {%s}\cell %s\cell\row"


def _read(rtf: str) -> str:
    return ingest(DocumentInput(content=rtf, format=DocumentFormat.RTF))


@pytest.mark.parametrize("encode", [str, lambda rtf: base64.b64encode(rtf.encode()).decode()],
                         ids=["raw", "base64"])
def test_each_cell_is_a_line(encode):
    rtf = (
        r"{\rtf1\ansi Before.\par" + ROW % ("Party", "Obligation")
        + ROW % ("Tenant", "Breach of contract") + r"\pard After.\par}"
    )
    assert _read(encode(rtf)).split("\n") == [
        "Before.", "Party", "Obligation", "Tenant", "Breach of contract", "After.", "",
    ]


def test_nested_cells_are_lines_too():
    rtf = r"{\rtf1\ansi\intbl\itap2 Inner one\nestcell Inner two\nestcell{\*\nesttableprops\nestrow}\intbl Outer\cell\row}"
    assert normalize_whitespace(_read(rtf)) == "Inner one\nInner two\nOuter"


def test_literal_text_is_untouched():
    assert _read(r"{\rtf1\ansi A | B and C:\\cell\\row stay.}") == r"A | B and C:\cell\row stay."
