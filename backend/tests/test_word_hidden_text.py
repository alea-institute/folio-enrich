"""Text that a Word document hides stays out of the document's text."""

import base64
import io

from docx import Document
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
