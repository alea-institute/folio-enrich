"""Text that a Word document hides stays out of the document's text."""

import base64
import io

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _read(document) -> str:
    out = io.BytesIO()
    document.save(out)
    content = base64.b64encode(out.getvalue()).decode()
    return ingest(DocumentInput(content=content, format=DocumentFormat.WORD))


def test_a_hidden_run_stays_out():
    document = Document()
    paragraph = document.add_paragraph("The rent ")
    paragraph.add_run("secret ").font.hidden = True
    paragraph.add_run("is due.")
    document.add_paragraph().add_run("All hidden.").font.hidden = True
    assert _read(document) == "The rent is due."


def test_a_run_set_to_show_stays():
    document = Document()
    document.add_paragraph("The rent ").add_run("is due.").font.hidden = False
    assert _read(document) == "The rent is due."


def test_a_hidden_run_in_a_link_or_table_stays_out():
    document = Document()
    paragraph = document.add_table(1, 1).cell(0, 0).paragraphs[0]
    paragraph.add_run("See ")
    paragraph._p.append(parse_xml(
        f"<w:hyperlink {W}><w:r><w:t>Exhibit A</w:t></w:r>"
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t> draft</w:t></w:r></w:hyperlink>"
    ))
    assert _read(document) == "See Exhibit A"


def _style(document, name: str, kind=WD_STYLE_TYPE.PARAGRAPH, base=None, hidden=None):
    style = document.styles.add_style(name, kind)
    style.base_style = base
    style.font.hidden = hidden
    return style


def test_a_paragraph_style_hides_its_text():
    document = Document()
    note = _style(document, "Drafting Note", hidden=True)
    document.add_paragraph("Ask the client about this.", style=note)
    document.add_paragraph("Still hidden.", style=_style(document, "Child Note", base=note))
    document.add_paragraph("The rent is due.")
    assert _read(document) == "The rent is due."


def test_a_character_style_hides_its_text():
    document = Document()
    paragraph = document.add_paragraph("The rent ")
    paragraph.add_run("secret ", style=_style(document, "Secret", WD_STYLE_TYPE.CHARACTER, hidden=True))
    paragraph.add_run("is due.")
    assert _read(document) == "The rent is due."


def test_the_nearest_setting_counts():
    document = Document()
    note = _style(document, "Drafting Note", hidden=True)
    document.add_paragraph("Shown by its style.", style=_style(document, "Shown Note", base=note, hidden=False))
    document.add_paragraph(style=note).add_run("Shown by the run.").font.hidden = False
    assert _read(document) == "Shown by its style.\n\nShown by the run."


def test_two_hiding_styles_cancel_out():
    # ECMA-376 part 1, 17.7.3: such a setting toggles between style levels.
    document = Document()
    note = _style(document, "Drafting Note", hidden=True)
    secret = _style(document, "Secret", WD_STYLE_TYPE.CHARACTER, hidden=True)
    document.add_paragraph(style=note).add_run("Shown.", style=secret)
    assert _read(document) == "Shown."


def test_the_default_style_reaches_a_paragraph_that_names_none():
    document = Document()
    document.styles["Normal"].font.hidden = True
    document.add_paragraph("Hidden.")
    document.add_paragraph().add_run("Shown.").font.hidden = False
    assert _read(document) == "Shown."


def test_a_style_based_on_itself_or_missing_is_read():
    document = Document()
    loop = _style(document, "Loop")
    loop.element.append(parse_xml(f'<w:basedOn {W} w:val="{loop.style_id}"/>'))
    document.add_paragraph("One.", style=loop)
    document.add_paragraph("Two.")._p.get_or_add_pPr().append(parse_xml(f'<w:pStyle {W} w:val="Gone"/>'))
    assert _read(document) == "One.\n\nTwo."


@pytest.mark.timeout(20)
def test_a_long_chain_of_styles_is_read_once():
    depth = 3000
    document = Document()
    base = _style(document, "S0", hidden=True)
    names = "".join(
        f'<w:style w:type="paragraph" w:styleId="C{i}"><w:basedOn w:val="{base.style_id if i == 0 else f"C{i - 1}"}"/></w:style>'
        for i in range(depth)
    )
    for style in parse_xml(f"<w:styles {W}>{names}</w:styles>"):
        document.styles.element.append(style)
    for _ in range(3000):
        document.add_paragraph("x")._p.get_or_add_pPr().append(parse_xml(f'<w:pStyle {W} w:val="C{depth - 1}"/>'))
    document.add_paragraph("Shown.")
    assert _read(document) == "Shown."


@pytest.mark.timeout(5)
def test_a_paragraph_with_very_many_runs_reads_quickly():
    document = Document()
    paragraph = document.add_paragraph()
    for _ in range(30000):
        paragraph.add_run("a ")
    assert len(_read(document).split()) == 30000
