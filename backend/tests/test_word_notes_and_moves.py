"""Word extraction keeps notes and reads a tracked move once."""

from __future__ import annotations

import base64
import io

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml

from app.models.document import DocumentInput
from app.services.ingestion.word_ingestor import WordIngestor

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _note(kind: str, note_id: int, text: str, attrs: str = "") -> str:
    return (
        f'<w:{kind} w:id="{note_id}" {attrs}><w:p><w:r><w:{kind}Ref/></w:r>'
        f"<w:r><w:t>{text}</w:t></w:r></w:p></w:{kind}>"
    )


def _docx(*paragraphs: str, **notes: str) -> DocumentInput:
    document = Document()
    for xml in paragraphs:
        document.element.body.insert(-1, parse_xml(f"<w:p {W}>{xml}</w:p>"))
    for kind, xml in notes.items():
        part = Part(
            PackURI(f"/word/{kind}.xml"),
            f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml",
            f"<w:{kind} {W}>{xml}</w:{kind}>".encode(),
            document.part.package,
        )
        document.part.relate_to(part, getattr(RT, kind.upper()))
    buffer = io.BytesIO()
    document.save(buffer)
    return DocumentInput(content=base64.b64encode(buffer.getvalue()).decode(), filename="a.docx")


def _run(text: str) -> str:
    return f"<w:r><w:t>{text}</w:t></w:r>"


def test_cited_notes_follow_the_body_in_citation_order():
    doc = _docx(
        _run("Rent is due.") + '<w:r><w:footnoteReference w:id="3"/></w:r>',
        _run("The term ends.") + '<w:r><w:footnoteReference w:id="2"/></w:r>'
        '<w:r><w:endnoteReference w:id="2"/></w:r>',
        footnotes=_note("footnote", 0, "separator", 'w:type="separator"')
        + _note("footnote", 2, "See Smith.")
        + _note("footnote", 3, "Payable monthly.")
        + _note("footnote", 4, "Orphan."),
        endnotes=_note("endnote", 2, "As amended."),
    )

    assert WordIngestor().ingest(doc) == (
        "Rent is due.\n\nThe term ends.\n\nPayable monthly.\n\nSee Smith.\n\nAs amended."
    )


def test_tracked_move_appears_once_at_its_destination():
    doc = _docx(
        _run("First.") + f'<w:moveFrom w:id="1" w:author="a">{_run("Moved clause.")}</w:moveFrom>',
        _run("Second. ") + f'<w:moveTo w:id="2" w:author="a">{_run("Moved clause.")}</w:moveTo>',
    )

    assert WordIngestor().ingest(doc) == "First.\n\nSecond. Moved clause."


def test_deleted_note_reference_drops_its_note():
    doc = _docx(
        _run("Rent is due.") + '<w:del w:id="1" w:author="a"><w:r><w:footnoteReference w:id="2"/></w:r></w:del>',
        footnotes=_note("footnote", 2, "Deleted note."),
    )

    assert WordIngestor().ingest(doc) == "Rent is due."
