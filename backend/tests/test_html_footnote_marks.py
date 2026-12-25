"""A footnote's raised number does not run into the sentence that cites it."""

import pytest

from app.models.document import DocumentFormat, DocumentInput
from app.services.ingestion.registry import ingest


def _read(html: str) -> str:
    return ingest(DocumentInput(content=html, format=DocumentFormat.HTML))


@pytest.mark.parametrize("mark", [
    '<sup><a href="#fn1">1</a></sup>', '<a href="#fn1"><sup>1</sup></a>', '<sup id="r1"><a href="#n">[12]</a></sup>',
    '<sup><a class="sdfootnoteanc" name="a" href="#sdfootnote1sym"><sup>1</sup></a></sup>',
    '<a href="opinion.html#fn1"><sup>*</sup></a>', '<sup><a href="#a">1</a>, <a href="#b">2</a></sup>',
])
def test_a_mark_leaves_the_sentence_whole(mark):
    assert _read(f"<p>It moves for judgment on all claims.{mark} For these reasons, it wins.</p>") == (
        "It moves for judgment on all claims. For these reasons, it wins.")


def test_the_notes_own_number_stays():
    assert _read('<p>Text.<a href="#n1"><sup>1</sup></a></p><p><sup><a href="#r1">1</a></sup> See ECF No. 69.</p>'
                 '<p>x<br><a href="#r2"><sup>2</sup></a> Ibid.</p>') == "Text.\n1 See ECF No. 69.\nx\n2 Ibid."


@pytest.mark.parametrize("html", [
    "an area of 10 m<sup>2</sup> or more", 'the 5<sup>th</sup> Circuit', 'see <a href="#s4">4</a> below',
    'x<sup><a href="https://example.com/a">2</a></sup>', 'the 14<sup><a href="#n">th</a></sup> floor',
])
def test_other_raised_text_and_links_stay(html):
    import re

    assert _read(f"<p>{html}</p>") == re.sub("<[^>]+>", "", html)


@pytest.mark.timeout(5)
def test_many_marks_read_quickly():
    mark = '<sup><a href="#1">1</a></sup><i> </i>'
    assert _read(f"<p>{mark * 12000}</p>").strip() == "1"
