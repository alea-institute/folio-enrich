"""A number that an HTML file writes for its reader, such as "1.1", reaches the text once."""

import time

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(body: str, css: str = "") -> list[str]:
    page = f"<html><head><style>{css}</style></head><body>{body}</body></html>"
    return ingest(DocumentInput(content=page, format=DocumentFormat.HTML)).splitlines()


GOOGLE_DOCS = """
ol.lst-a-0.start{counter-reset:lst-ctn-a-0 0}ol.lst-a-1.start{counter-reset:lst-ctn-a-1 0}
.lst-a-0>li{counter-increment:lst-ctn-a-0}
.lst-a-1>li{counter-increment:lst-ctn-a-1}ol.lst-a-0{list-style-type:none}ol.lst-a-1{list-style-type:none}
.lst-a-0>li:before{content:"" counter(lst-ctn-a-0,decimal) ". "}
.lst-a-1>li:before{content:"" counter(lst-ctn-a-0,decimal) "." counter(lst-ctn-a-1,decimal) " "}
"""
NESTED = "<ol><li>Rent<ol><li>Base</li><li>Late</li></ol></li><li>Term<ol><li>First</li></ol></li></ol>"
OUTLINE = ["1 Rent", "1.1 Base", "1.2 Late", "2 Term", "2.1 First"]


def test_a_libreoffice_page_that_writes_its_numbers():
    label = '<span style="display:block;float:left;min-width:0cm;">{}</span>'
    assert _read(
        f"<ol><li><p>{label.format('1.')}Rent</p><ol><li><p>{label.format('1.1')}Base</p></li></ol></li></ol>",
        "li { list-style: none; margin:0; padding:0;}",
    ) == ["1. Rent", "1.1 Base"]


def test_a_google_docs_outline():
    assert _read(
        '<ol class="lst-a-0 start" start="1"><li><span>Rent</span></li></ol>'
        '<ol class="lst-a-1 start" start="1"><li><span>Base</span></li><li><span>Late</span></li></ol>'
        '<ol class="lst-a-0" start="2"><li><span>Term</span></li></ol>'
        '<ol class="lst-a-1 start" start="1"><li><span>First</span></li></ol>', GOOGLE_DOCS,
    ) == ["1. Rent", "1.1 Base", "1.2 Late", "2. Term", "2.1 First"]


@pytest.mark.parametrize("css", [
    'ol{counter-reset:item;list-style:none}li{counter-increment:item}li:before{content:counters(item,".") " "}',
    "OL { counter-reset : item } li {display:block} li::before {content: counters( item , '.' ) ' '; counter-increment: item}",
    '/* x{} */ @media screen { ol{counter-reset:item} } li{list-style-type:none;counter-increment:item 1}'
    ' ol > li:before{content:counters(item,"\\2e ") "\\a0" !important}',
    'ol{counter-reset:item} li{list-style:none;counter-increment:item} li:before{content:counters(item,".")}'
    ' @media print{li:before{content:""}}',
], ids=["usual", "in-before", "escaped", "print"])
def test_nested_counters(css):
    assert _read(NESTED, css) == OUTLINE


def test_numbered_headings():
    assert _read(
        "<h1>Rent</h1><h2>Base</h2><h2>Late</h2><h1>Term</h1><h2>First</h2>",
        'body{counter-reset:a}h1{counter-increment:a;counter-reset:s}h2{counter-increment:s}'
        'h1:before{content:"ARTICLE " counter(a,upper-roman) " "}h2:before{content:"Section " counter(a) "." counter(s) " "}',
    ) == ["ARTICLE I Rent", "Section 1.1 Base", "Section 1.2 Late", "ARTICLE II Term", "Section 2.1 First"]


@pytest.mark.parametrize(("css", "lines"), [
    ("ol{list-style:none}", ["x", "y"]), (".k li{list-style:none}", ["x", "y"]),
    ("ol{list-style:lower-roman}", ["i. x", "ii. y"]), ("#other{list-style:none}", ["1. x", "2. y"]),
    ("ol{list-style:none} ol.k{list-style:upper-alpha}", ["A. x", "B. y"]),
])
def test_the_sheets_list_style(css, lines):
    assert _read('<ol class="k"><li>x</li><li>y</li></ol>', css) == lines


def test_no_number_is_guessed_from_a_rule_that_cannot_be_read():
    css = 'li{list-style:none;counter-increment:i}li:nth-child(2){counter-reset:i 7}li:before{content:counter(i) " "}'
    assert _read("<ol><li>x</li><li>y</li></ol>", css) == ["x", "y"]


@pytest.mark.timeout(10)
def test_a_page_with_very_many_lists_reads_quickly():
    lists = range(3000)
    css = "".join(f".k{i}>li:before{{content:counter(c{i}) '. '}}.k{i}>li{{counter-increment:c{i}}}" for i in lists)
    text = _read("".join(f"<ol class=k{i}><li>x</li><li>y</li></ol>" for i in lists), f"ol{{list-style:none}}{css}")
    assert text == ["1. x", "2. y"] * 3000


def test_a_large_first_letter_stays_in_its_word():
    assert _read('<p><span style="float:left;font-size:3em">T</span>he tenant pays.</p>') == ["The tenant pays."]


HEADINGS = "h3{counter-increment:s}h3::before{content:counters(s,'.') ' '}"


@pytest.mark.parametrize(("css", "body", "lines"), [
    ("body,h2{counter-reset:s}" + HEADINGS, "<h2>A</h2><h3>B</h3><h2>C</h2><h3>D</h3>", ["A", "1 B", "C", "2 D"]),
    ("h2{counter-reset:s}" + HEADINGS, "<h2>A</h2><h3>B</h3><h2>C</h2><h3>D</h3>", ["A", "1 B", "C", "1 D"]),
    ("ol{counter-reset:s;list-style:none}" + HEADINGS, "<ol><li>A<ol><li>B</li></ol><h3>C</h3></li></ol><h3>D</h3>",
     ["A", "B", "1 C", "2 D"]),
    ("body{counter-reset:s}h3::before{counter-increment:s;content:counter(s) ' '}h3.x::before{content:'* '}",
     "<h3>A</h3><h3 class=x>B</h3><h3>C</h3>", ["1 A", "B", "3 C"]),
    ("body{counter-reset:s}h3::before{counter-increment:s;content:counter(s) ' '}h3.x::before{content:none}",
     "<h3>A</h3><h3 class=x>B</h3><h3>C</h3>", ["1 A", "B", "2 C"]),
], ids=["page-and-heading", "heading", "after-a-list", "plain-text-counts", "no-text"])
def test_the_count_is_the_one_a_browser_shows(css, body, lines):
    """Chromium 159 shows these numbers."""
    assert _read(body, css) == lines


MANY = 20_000
NUMBERED = "p::before{counter-increment:a;content:counter(a) ' '}"


@pytest.mark.timeout(20)
@pytest.mark.parametrize(("css", "body"), [
    ("p::before{content:" + "counter(a) " * MANY + "}", "<p>x</p>" * 4000),
    ("p{counter-reset:" + "a " * MANY + "}" + NUMBERED, "<p>x</p>" * 4000),
    ("p::before{content:'" + "z" * MANY + "' counter(a)}", "<p>x</p>" * 4000),
    ("p{counter-reset:" + "a:" * MANY + "'}" + NUMBERED, "<p>x</p>"),
    ("p{" + " " * MANY + "}" + NUMBERED, "<p>x</p>"),
    ("counter" + "/* " * MANY, "<p>x</p>"),
    ("".join(f"p{{counter-reset:c{i}}}" for i in range(4000)) + NUMBERED,
     "".join(f"<p class=c{i}>x</p>" for i in range(4000))),
], ids=["content", "names", "text", "colons", "spaces", "comments", "rules"])
def test_a_very_long_style_sheet_reads_quickly(css, body):
    began = time.monotonic()
    lines = _read(body, css)
    assert len(lines) == body.count("</p>")
    assert time.monotonic() - began < 10


def test_twenty_counters_in_one_rule_still_count():
    names = " ".join(f"c{number}" for number in range(20))
    assert _read("<p>A</p><p>B</p>", f"body{{counter-reset:{names}}}p::before{{counter-increment:c19;content:counter(c19)}}") == [
        "1 A", "2 B"]


@pytest.mark.parametrize(("css", "lines"), [
    ("@import 'x.css';" + NUMBERED, ["1 A", "2 B"]),
    ("b{};" + NUMBERED, ["A", "B"]),
    ("p{content:'a;b}'}" + NUMBERED, ["1 A", "2 B"]),
], ids=["import", "stray-semicolon", "marks-in-a-string"])
def test_where_a_rule_begins(css, lines):
    """As Chromium 159 reads it."""
    assert _read("<div><p>A</p><p>B</p></div>", "div{counter-reset:a}" + css) == lines
