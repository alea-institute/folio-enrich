"""In the HTML export each highlight covers its own words, however highlights overlap."""

from html.parser import HTMLParser

import pytest

from app.models.annotation import Annotation, ConceptMatch, Individual, PropertyAnnotation, Span
from app.services.export.html_exporter import HTMLExporter
from tests.test_sweep_u7_exports import make_job

TEXT = "The Security deposit covers a breach of contract by the Tenant."


def _span(text: str) -> Span:
    start = TEXT.index(text)
    return Span(start=start, end=start + len(text), text=text)


def _tag(text: str, label: str, iri: bool = True) -> Annotation:
    return Annotation(span=_span(text), concepts=[ConceptMatch(
        concept_text=text, folio_iri=f"https://x/{label}" if iri else None, folio_label=label, confidence=0.9)])


def _name(text: str) -> Individual:
    return Individual(name=text, mention_text=text, individual_type="named_entity", span=_span(text))


class _Reader(HTMLParser):
    """The text under each highlight and link, for tags that nest as HTML demands."""

    def __init__(self, job):
        super().__init__(convert_charrefs=True)
        self.open: list[tuple[str, str]] = []
        self.highlights: dict[str, str] = {}
        self.links: dict[str, str] = {}
        out = HTMLExporter().export(job)
        self.feed(out[out.index("<pre"):out.index("</pre>")])
        assert [tag for tag, _ in self.open] == ["pre"]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            assert "a" not in [name for name, _ in self.open], "a link inside a link"
        self.open.append((tag, attrs.get("href") or attrs.get("data-iri") or "name"))

    def handle_endtag(self, tag):
        assert self.open.pop()[0] == tag

    def handle_data(self, data):
        for tag, key in self.open:
            if tag != "pre":
                found = self.links if tag == "a" else self.highlights
                found[key] = found.get(key, "") + data


def test_a_tag_inside_another_has_its_own_link():
    read = _Reader(make_job(text=TEXT, annotations=[_tag("breach of contract", "Breach"), _tag("contract", "Contract")]))
    assert read.highlights == {"https://x/Breach": "breach of contract", "https://x/Contract": "contract"}
    assert read.links == {"https://x/Breach/html": "breach of ", "https://x/Contract/html": "contract"}


@pytest.mark.parametrize("first", ["tag", "name"])
def test_highlights_that_overlap_in_part(first):
    tag, name = ("The Security", "Security deposit") if first == "tag" else ("Security deposit", "The Security")
    read = _Reader(make_job(text=TEXT, annotations=[_tag(tag, "Tag")], individuals=[_name(name)]))
    assert read.highlights == {"https://x/Tag": tag, "name": name}
    assert read.links == {"https://x/Tag/html": tag}


def test_a_tag_with_no_link_leaves_the_outer_link():
    read = _Reader(make_job(
        text=TEXT, annotations=[_tag("breach of contract", "Breach"), _tag("contract", "Contract", iri=False)]))
    assert read.links == {"https://x/Breach/html": "breach of contract"}


def test_adjacent_tags_stay_apart():
    out = HTMLExporter().export(make_job(text=TEXT, annotations=[_tag("breach of ", "Same"), _tag("contract", "Same")]))
    assert out.count('data-iri="https://x/Same"') == 2


def test_three_kinds_at_once():
    prop = PropertyAnnotation(property_text="deposit covers", folio_iri="https://x/covers", span=_span("deposit covers"))
    read = _Reader(make_job(
        text=TEXT, annotations=[_tag("Security deposit", "Deposit"), _tag("covers a breach", "Cover")],
        individuals=[_name("The Security deposit covers a")], properties=[prop]))
    assert read.highlights == {
        "https://x/Deposit": "Security deposit", "https://x/Cover": "covers a breach",
        "name": "The Security deposit covers a", "https://x/covers": "deposit covers",
    }
