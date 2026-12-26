"""A Word document keeps the section and list numbers that Word prints, so that they can be cited."""

import base64
import io

import pytest
from docx import Document
from docx.oxml import parse_xml

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
LEASE = [("decimal", "%1."), ("decimal", "%1.%2"), ("lowerLetter", "(%3)"), ("lowerRoman", "(%4)")]


def _level(index: int, fmt: str, text: str, extra: str = "", start: int = 1) -> str:
    return (f'<w:lvl w:ilvl="{index}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>{extra}'
            f'<w:lvlText w:val="{text}"/></w:lvl>')


def _document(*definitions, lists=None):
    """A document whose list N uses definition N, unless *lists* says otherwise."""
    document = Document()
    root = document.part.numbering_part.element
    for child in list(root):
        root.remove(child)
    for key, definition in enumerate(definitions, start=1):
        levels = definition if isinstance(definition, str) else "".join(
            _level(index, *level) for index, level in enumerate(definition))
        root.append(parse_xml(f'<w:abstractNum {W} w:abstractNumId="{key}">{levels}</w:abstractNum>'))
    for key, (definition, override) in enumerate(lists or [(key + 1, "") for key in range(len(definitions))], start=1):
        root.append(parse_xml(
            f'<w:num {W} w:numId="{key}"><w:abstractNumId w:val="{definition}"/>{override}</w:num>'))
    return document


def _add(document, text: str, level: int = 0, number: int = 1, style=None):
    paragraph = document.add_paragraph(text, style=style)
    paragraph._p.get_or_add_pPr().append(parse_xml(
        f'<w:numPr {W}><w:ilvl w:val="{level}"/><w:numId w:val="{number}"/></w:numPr>'))
    return paragraph


def _read(document) -> list[str]:
    out = io.BytesIO()
    document.save(out)
    content = base64.b64encode(out.getvalue()).decode()
    return ingest(DocumentInput(content=content, format=DocumentFormat.WORD)).split("\n\n")


def test_a_lease_keeps_its_section_numbers():
    document = _document(LEASE)
    for text, level in [("Rent", 0), ("Base Rent", 1), ("monthly", 2), ("in advance", 3), ("in full", 3),
                        ("yearly", 2), ("Late Fees", 1), ("Term", 0), ("Start", 1), ("on delivery", 2)]:
        _add(document, text, level)
    document.add_paragraph("Signed.")
    assert _read(document) == [
        "1. Rent", "1.1 Base Rent", "(a) monthly", "(i) in advance", "(ii) in full", "(b) yearly", "1.2 Late Fees",
        "2. Term", "2.1 Start", "(a) on delivery", "Signed.",
    ]


def test_headings_take_the_number_of_their_style():
    document = _document(
        _level(0, "upperRoman", "ARTICLE %1", '<w:pStyle w:val="Heading1"/>')
        + _level(1, "decimal", "%1.%2", '<w:pStyle w:val="Heading2"/><w:isLgl/>'))
    for name in ("Heading 1", "Heading 2"):
        document.styles[name].element.get_or_add_pPr().append(
            parse_xml(f'<w:numPr {W}><w:numId w:val="1"/></w:numPr>'))
    child = document.styles.add_style("Section", 1)
    child.base_style = document.styles["Heading 2"]
    document.add_heading("The Merger", 1)
    document.add_heading("Conditions", 1)
    document.add_heading("Consents", 2)
    document.add_paragraph("Notices", style=child)
    document.add_heading("Recitals", 1)._p.get_or_add_pPr().append(
        parse_xml(f'<w:numPr {W}><w:numId w:val="0"/></w:numPr>'))
    document.add_heading("Closing", 1)
    assert _read(document) == [
        "ARTICLE I The Merger", "ARTICLE II Conditions", "2.1 Consents", "2.2 Notices", "Recitals", "ARTICLE III Closing",
    ]


@pytest.mark.parametrize(("fmt", "numbers"), [
    ("upperLetter", {1: "A", 26: "Z", 27: "AA"}), ("lowerRoman", {4: "iv", 49: "xlix"}),
    ("decimalZero", {7: "07", 12: "12"}), ("ordinal", {1: "1st", 12: "12th", 22: "22nd"}),
    ("cardinalText", {1: "One", 21: "Twenty-one"}), ("ordinalText", {5: "Fifth", 20: "Twentieth", 32: "Thirty-second"}),
    ("somethingNew", {3: "3"}),
])
def test_number_formats(fmt, numbers):
    for start, number in numbers.items():
        document = _document(_level(0, fmt, "%1", start=start))
        _add(document, "Text")
        assert _read(document) == [f"{number} Text"]


def test_a_bullet_adds_nothing():
    document = _document([("bullet", "\uf0b7")])
    _add(document, "Point")
    assert _read(document) == ["Point"]


def test_a_restarted_list_begins_again_and_a_continued_one_goes_on():
    restart = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    document = _document(LEASE, lists=[(1, ""), (1, restart), (1, "")])
    for text, number in [("a", 1), ("b", 1), ("c", 2), ("d", 2), ("e", 3)]:
        _add(document, text, 0, number)
    assert _read(document) == ["1. a", "2. b", "1. c", "2. d", "3. e"]


def test_a_level_that_never_restarts():
    document = _document(
        _level(0, "upperRoman", "Article %1") + _level(1, "decimal", "Section %2", '<w:lvlRestart w:val="0"/>'))
    for text, level in [("A", 0), ("b", 1), ("C", 0), ("d", 1)]:
        _add(document, text, level)
    assert _read(document) == ["Article I A", "Section 1 b", "Article II C", "Section 2 d"]


def test_a_list_style_link_is_followed():
    document = _document('<w:numStyleLink w:val="Outline"/>', '<w:styleLink w:val="Outline"/>' + _level(0, "decimal", "§ %1"))
    _add(document, "Scope")
    assert _read(document) == ["§ 1 Scope"]


def test_only_a_paragraph_that_is_gone_takes_no_number():
    document = _document(LEASE)
    _add(document, "First")
    _add(document, "")
    for mark in ("<w:del w:id='1' w:author='a'/>", "<w:vanish/>"):
        _add(document, "")._p.get_or_add_pPr().append(parse_xml(f"<w:rPr {W}>{mark}</w:rPr>"))
    _add(document, "Last")
    assert _read(document) == ["1. First", "3. Last"]


def test_damaged_numbering_costs_only_the_number():
    document = _document(_level(0, "decimal", "%1.%9", start=1) + '<w:lvl w:ilvl="x"/>')
    _add(document, "One")
    _add(document, "Two", 7)
    _add(document, "Three", 0, 99)
    assert _read(document) == ["1. One", "Two", "Three"]


def test_a_document_without_lists_reads_as_before():
    document = Document()
    document.add_paragraph("Plain.")
    assert _read(document) == ["Plain."]


def test_a_start_number_too_large_for_word_counts_from_zero():
    document = _document(_level(0, "decimal", "%1.", start="9" * 4000))
    _add(document, "Rent")
    assert _read(document) == ["0. Rent"]


@pytest.mark.timeout(5)
def test_very_many_styles_based_on_each_other_read_quickly():
    document = _document([("decimal", "%1."), ("lowerLetter", "(%2)")])
    links = {0: '<w:ilvl w:val="0"/><w:numId w:val="1"/>', 1000: '<w:ilvl w:val="1"/>'}
    styles = "".join(
        f'<w:style w:type="paragraph" w:styleId="C{i}"><w:basedOn w:val="C{i - 1}"/>'
        f'<w:pPr><w:numPr>{links.get(i, "")}</w:numPr></w:pPr></w:style>' for i in range(3000))
    for style in parse_xml(f"<w:styles {W}>{styles}</w:styles>"):
        document.styles.element.append(style)
    for i in range(3000):
        document.add_paragraph("x")._p.get_or_add_pPr().append(parse_xml(f'<w:pStyle {W} w:val="C{i}"/>'))
    lines = _read(document)
    assert (lines[0], lines[999], lines[1000], lines[1001]) == ("1. x", "1000. x", "(a) x", "(b) x")


def test_a_list_that_starts_afresh_can_begin_below_its_first_level():
    restart = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
    document = _document([("decimal", "%1."), ("lowerLetter", "(%2)")], lists=[(1, ""), (1, restart)])
    for level, number in [(0, 1), (0, 1), (1, 2), (0, 2), (0, 2)]:
        _add(document, "x", level, number)
    assert _read(document) == ["1. x", "2. x", "(a) x", "1. x", "2. x"]
