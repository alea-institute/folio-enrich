from __future__ import annotations

import html
import json
from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple
from urllib.parse import urlsplit

from app.models.annotation import UNION_CONCEPT_FIELDS
from app.models.job import Job
from app.services.export.base import ExporterBase
from app.services.export.sanitize import strip_xml_illegal
from app.services.web_formats import HEX_COLOR, http_url


def _esc(value: str) -> str:
    """HTML-escape text after dropping control characters HTML disallows."""
    return html.escape(strip_xml_illegal(value))


# Added only when a mark needs it.
_ALSO_CSS = """\
.folio-also { padding: 0 3px; color: #1a4f8a; font-size: 0.75em; vertical-align: super; line-height: 1; text-decoration: none; cursor: pointer; }
.folio-also::after { content: "+"; }
"""


class _Mark(NamedTuple):
    """One highlight: the characters it covers and the tags that show it."""

    start: int
    end: int
    seq: int
    open_tag: str
    link: str
    tooltip: str


def _weave(chars: list[str], marks: list[_Mark]) -> str:
    """Put the tags of *marks* around the characters they cover.

    Highlights can overlap in part, and one tag can sit inside another. HTML
    allows neither crossed tags nor a link inside a link, and a browser "repairs"
    both by moving a highlight to other words. So a highlight that would cross
    another is split where the other ends, and text links to its innermost tag.
    A tag that is innermost nowhere, as when two cover the same words, could be
    neither read nor followed, so a small link of its own comes after its words.
    """
    starts: dict[int, list[_Mark]] = defaultdict(list)
    ends: set[int] = set()
    for mark in marks:
        if mark.start < mark.end:
            starts[mark.start].append(mark)
            ends.add(mark.end)

    covered = _covered(chars, starts, ends)
    parts: list[str] = []
    active: list[_Mark] = []  # from the outermost to the innermost
    shown: list[tuple[int, str]] = []  # the open tags, each with its mark's number
    done = 0
    for offset in sorted({*starts, *ends}):
        parts.extend(chars[done:offset])
        done = offset
        if offset in covered:
            # A link cannot hold another, so any link around this place stops here.
            keep = next((i for i, (_, tag) in enumerate(shown) if tag.startswith("<a ")), len(shown))
            parts.extend(_closing(shown[keep:]))
            shown = shown[:keep]
            parts.extend(map(_beside, covered[offset]))
        active = [mark for mark in active if mark.end > offset]
        active += _outermost_first(starts.get(offset, ()))

        linked = next((mark for mark in reversed(active) if mark.link), None)
        tags = [
            (mark.seq, tag) for mark in active
            for tag in (mark.open_tag, mark.link if mark is linked else "") if tag
        ]
        same = 0
        while same < min(len(tags), len(shown)) and tags[same] == shown[same]:
            same += 1
        parts.extend(_closing(shown[same:]))
        parts.extend(tag for _, tag in tags[same:])
        shown = tags
    parts.extend(chars[done:])
    return "".join(parts)


def _outermost_first(marks: Iterable[_Mark]) -> list[_Mark]:
    """The longest goes outermost. Of two equal spans, a later one wraps an earlier."""
    return sorted(marks, key=lambda mark: (-mark.end, -mark.seq))


def _closing(shown: list[tuple[int, str]]) -> list[str]:
    return ["</a>" if tag.startswith("<a ") else "</span>" for _, tag in reversed(shown)]


def _covered(chars: list[str], starts: dict[int, list[_Mark]], ends: set[int]) -> dict[int, list[_Mark]]:
    """The marks that others cover, but for spaces, by the place where their words end."""
    active: list[_Mark] = []
    innermost: set[int] = set()
    offsets = sorted({*starts, *ends})
    for offset, end in zip(offsets, offsets[1:]):
        active = [mark for mark in active if mark.end > offset] + _outermost_first(starts.get(offset, ()))
        if active and any(not char.isspace() for char in chars[offset:end]):
            innermost.add(active[-1].seq)
    every = sorted((mark for marks in starts.values() for mark in marks), key=lambda mark: mark.seq)
    told = {(mark.start, mark.end, mark.link, mark.tooltip) for mark in every if mark.seq in innermost}
    covered: dict[int, list[_Mark]] = defaultdict(list)
    for mark in every:
        key = (mark.start, mark.end, mark.link, mark.tooltip)
        if key not in told:
            told.add(key)
            covered[mark.end].append(mark)
    return dict(covered)


def _beside(mark: _Mark) -> str:
    """A link or note for a covered mark. CSS draws its sign, so the document's text stays as it is."""
    label = f'aria-label="{mark.tooltip}"'
    if mark.link:
        return f"{mark.link[:-1]} {label}></a>".replace('class="folio-link"', 'class="folio-also"')
    return f'<span class="folio-also" role="img" title="{mark.tooltip}" {label}></span>'


class HTMLExporter(ExporterBase):
    @property
    def format_name(self) -> str:
        return "html"

    @property
    def content_type(self) -> str:
        return "text/html"

    def export(self, job: Job) -> str:
        if job.result.canonical_text is None:
            return "<html><body><p>No content</p></body></html>"

        full_text = job.result.canonical_text.full_text

        # Escape and sanitize per character so list indices stay equal to the
        # document's character offsets (escaping the whole string first turns
        # "&" into five list items and shifts every later tag).
        n = len(full_text)
        chars = [_esc(c) for c in full_text]
        marks: list[_Mark] = []

        def add_mark(start: int, end: int, open_tag: str, tooltip: str, link: str = "") -> None:
            marks.append(_Mark(max(0, start), min(end, n), len(marks), open_tag, link, tooltip))

        for ann in job.result.annotations:
            if not ann.concepts:
                continue
            concept = ann.concepts[0]
            branch_str = concept.branches[0] if concept.branches else ""
            branch_part = f" ({branch_str})" if branch_str else ""
            tooltip = _esc(
                f"{concept.folio_label or concept.concept_text}"
                f"{branch_part}"
                f" - {concept.folio_definition or 'No definition'}"
            )

            # Confidence-based styling
            conf = concept.confidence
            if conf >= 0.90:
                border_color = "#228B22"  # green
            elif conf >= 0.60:
                border_color = "#FFD700"  # gold
            elif conf >= 0.45:
                border_color = "#FF8C00"  # orange
            else:
                border_color = "#D3D3D3"  # gray

            # Branch color for background tint
            branch_color = concept.branch_color or ""
            if not HEX_COLOR.fullmatch(branch_color):
                branch_color = "#2196F3"
            if len(branch_color) == 4:
                branch_color = "#" + "".join(digit * 2 for digit in branch_color[1:])
            if len(branch_color) == 7:
                branch_color += "18"
            style = f"border-bottom-color: {border_color}; background-color: {branch_color};"

            link = ""
            open_tag = (
                f'<span class="folio-annotation" '
                f'style="{_esc(style)}" '
                f'data-iri="{_esc(concept.folio_iri or "#")}" '
                f'data-branch="{_esc(branch_str)}" '
                f'data-confidence="{_esc(format(conf, ".2f"))}"'
            )
            if url := http_url(concept.folio_iri):
                target = urlsplit(url)
                href = _esc(target._replace(path=f"{target.path}/html").geturl())
                open_tag += ">"
                link = f'<a href="{href}" title="{tooltip}" class="folio-link">'
            else:
                open_tag += f' title="{tooltip}">'

            add_mark(ann.span.start, ann.span.end, open_tag, tooltip, link)

        # Individual spans (top border style)
        for ind in job.result.individuals:
            primary = ind.primary_class_link
            class_label = primary.folio_label if primary else ind.individual_type
            tooltip = _esc(f"{ind.name} ({class_label})")
            border_color = "#009688" if ind.individual_type == "legal_citation" else "#FF9800"

            style = f"border-top: 2px solid {border_color}; background-color: {border_color}12;"
            open_tag = (
                f'<span class="folio-individual" '
                f'style="{_esc(style)}" '
                f'data-type="individual" '
                f'data-individual-type="{_esc(ind.individual_type)}" '
                f'title="{tooltip}">'
            )
            add_mark(ind.span.start, ind.span.end, open_tag, tooltip)

        # Property spans (purple wavy underline)
        for prop in job.result.properties:
            label = prop.folio_label or prop.property_text
            tooltip = _esc(f"{label} — {prop.folio_definition or 'OWL ObjectProperty'}")

            open_tag = (
                f'<span class="folio-property" '
                f'style="text-decoration: underline wavy #9C27B0; text-underline-offset: 3px;" '
                f'data-type="property" '
                f'data-iri="{_esc(prop.folio_iri or "#")}" '
                f'title="{tooltip}">'
            )
            add_mark(prop.span.start, prop.span.end, open_tag, tooltip)

        body = _weave(chars, marks)
        also_css = _ALSO_CSS if 'class="folio-also"' in body else ""

        # Build triples table HTML
        triples_html = ""
        if job.result.triples:
            triples_rows = ""
            for t in job.result.triples:
                has_link = bool(t.subject_links or t.object_links or t.predicate_links)
                link_badge = '<span style="color:#009688;font-weight:bold;">&#x2713;</span>' if has_link else ""
                triples_rows += (
                    f"<tr><td>{_esc(t.subject)}</td>"
                    f"<td><em>{_esc(t.predicate)}</em></td>"
                    f"<td>{_esc(t.object)}</td>"
                    f"<td>{_esc(t.voice)}</td>"
                    f"<td>{t.confidence:.2f}</td>"
                    f"<td>{link_badge}</td></tr>\n"
                )
            triples_html = f"""
<hr>
<h2>Extracted Triples ({len(job.result.triples)})</h2>
<table border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse;width:100%;font-size:0.9em;">
<tr style="background:#f5f5f5;"><th>Subject</th><th>Predicate</th><th>Object</th><th>Voice</th><th>Confidence</th><th>FOLIO</th></tr>
{triples_rows}</table>"""

        both_html = ""
        if job.result.ontology_id == "both":
            both_html = "<h2>Concept regions and peers</h2><ul>"
            for ann in job.result.annotations:
                for concept in ann.concepts:
                    details = {k: v for k, v in concept.model_dump().items()
                               if k in ("folio_iri", *UNION_CONCEPT_FIELDS)}
                    both_html += "<li>" + html.escape(json.dumps(details)) + "</li>"
            both_html += "</ul><h2>bridges</h2><pre>" + html.escape(json.dumps(job.result.bridges or [], indent=2)) + "</pre>"
        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>FOLIO Enrich - Annotated Document</title>
<style>
.folio-annotation {{ background-color: #e8f4fd; border-bottom: 2px solid #2196F3; cursor: pointer; }}
.folio-annotation:hover {{ background-color: #bbdefb; }}
.folio-individual {{ border-top: 2px solid #009688; cursor: pointer; }}
.folio-individual:hover {{ background-color: rgba(0,150,136,0.15); }}
.folio-property {{ text-decoration: underline wavy #9C27B0; cursor: pointer; }}
.folio-property:hover {{ background-color: rgba(156,39,176,0.15); }}
.folio-link {{ color: inherit; text-decoration: none; }}
{also_css}body {{ font-family: 'Georgia', serif; line-height: 1.6; max-width: 800px; margin: 40px auto; padding: 0 20px; }}
</style>
</head>
<body>
<pre style="white-space: pre-wrap; font-family: inherit;">{body}</pre>
{triples_html}{both_html}
</body>
</html>"""
