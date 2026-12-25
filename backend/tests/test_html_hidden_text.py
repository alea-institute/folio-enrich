"""Text the page hides from its readers is not the document's text."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest_with_elements


def _read(html: str) -> tuple[str, list[str]]:
    text, elements = ingest_with_elements(DocumentInput(content=html, format=DocumentFormat.HTML))
    return text, [e.text for e in elements]


@pytest.mark.parametrize(
    "hidden",
    [
        '<div style="display:none"><p>0001234 USD <b>us-gaap</b></p></div>',
        '<div style="color: red; DISPLAY : NONE !important"><p>0001234</p></div>',
        '<p style="visibility:hidden">0001234</p>',
        "<p hidden>0001234</p>",
        '<div hidden=""><p style="display:none">0001234</p></div>',
        "<template><p>0001234</p></template>",
    ],
)
def test_hidden_text_is_left_out(hidden):
    text, elements = _read(f"<body><p>The tenant pays.</p>{hidden}<p>Rent is due.</p></body>")
    assert text == "The tenant pays.\nRent is due."
    assert elements == ["The tenant pays.", "Rent is due."]


@pytest.mark.parametrize(
    "style", ["display:block", "display: inline-none-such", "margin:0", "x-display:none", ""]
)
def test_visible_text_stays(style):
    assert _read(f'<p style="{style}">The tenant pays.</p>')[0] == "The tenant pays."


@pytest.mark.parametrize("attribute", ["hidden", 'style="visibility:hidden"', 'style="display:none"'])
def test_a_page_that_shows_its_body_by_script_keeps_its_text(attribute):
    assert _read(f"<html><body {attribute}><p>The tenant pays.</p></body></html>")[0] == "The tenant pays."


def test_a_noscript_block_does_not_join_its_neighbor():
    assert _read("<div>Rent<noscript>Enable scripts</noscript>Due</div>")[0] == "Rent\nEnable scripts\nDue"
