from __future__ import annotations

import re

from bs4 import BeautifulSoup
from bs4.element import CData, NavigableString, PageElement, Tag

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase

_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_LIST_TAGS = {"li"}
_TABLE_CELL_TAGS = {"td", "th"}
_ELEMENT_TAGS = _HEADING_TAGS | _LIST_TAGS | _TABLE_CELL_TAGS | {"p"}
_BLOCK_TAGS = _ELEMENT_TAGS | {
    "address", "article", "aside", "blockquote", "caption", "dd", "details",
    "dialog", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer",
    "form", "header", "hgroup", "hr", "main", "menu", "nav", "noscript", "ol", "pre",
    "section", "summary", "table", "tbody", "tfoot", "thead", "tr", "ul",
}
_HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.IGNORECASE)
_HTML_WHITESPACE = re.compile(r"[ \t\r\n\f]+")


def extract_html_text(content: str) -> str:
    """Extract visible text while preserving inline words and line boundaries."""
    return _extract_text(_parse_html(content))


def _parse_html(content: str) -> BeautifulSoup:
    soup = BeautifulSoup(content, "html.parser")
    for element in soup(["script", "style", "head", "template"]):
        element.decompose()
    for element in soup.find_all(_is_hidden):
        # Removing a parent removes its children, which this list may also hold.
        if not element.decomposed:
            element.decompose()
    return soup


def _is_hidden(tag: Tag) -> bool:
    """True if the page itself hides *tag*, as filings do with their data block.

    A page that hides its whole body shows it again by script, so that counts as
    visible.
    """
    if tag.name in {"html", "body"}:
        return False
    return tag.has_attr("hidden") or bool(_HIDDEN_STYLE.search(tag.get("style") or ""))


def _extract_text(root: Tag) -> str:
    return "\n".join(_extract_lines(root))


def _extract_lines(root: Tag, *, preformatted: bool = False) -> list[str]:
    lines: list[str] = []
    parts: list[str] = []
    nodes: list[PageElement | None] = list(reversed(root.contents))

    while nodes:
        node = nodes.pop()
        if node is None or (isinstance(node, Tag) and node.name == "br"):
            parts.append("\n")
        elif isinstance(node, Tag):
            if node.name == "pre" and not preformatted:
                lines.extend(_clean_lines(parts))
                parts.clear()
                lines.extend(_extract_lines(node, preformatted=True))
                continue
            if node.name in _BLOCK_TAGS:
                parts.append("\n")
                nodes.append(None)  # End the block after its children.
            nodes.extend(reversed(node.contents))
        elif type(node) in (NavigableString, CData):
            # Inline nodes supply only the whitespace present in their text.
            text = str(node)
            if node.find_parent("pre") is None:
                text = _HTML_WHITESPACE.sub(" ", text)
                if parts and parts[-1].endswith(" "):
                    text = text.lstrip(" ")
            if text:
                parts.append(text)

    if preformatted:
        return "".join(parts).splitlines()
    lines.extend(_clean_lines(parts))
    return lines


def _clean_lines(parts: list[str]) -> list[str]:
    lines = (line.strip(" \t\f") for line in "".join(parts).splitlines())
    return [line for line in lines if line.strip()]


class HTMLIngestor(IngestorBase):
    def ingest(self, doc: DocumentInput) -> str:
        return extract_html_text(doc.content)

    def ingest_with_elements(self, doc: DocumentInput) -> tuple[str, list[TextElement]]:
        soup = _parse_html(doc.content)

        elements: list[TextElement] = []
        section_path: list[str] = []

        for tag in soup.find_all(_ELEMENT_TAGS):
            tag_name = tag.name
            text_content = _extract_text(tag)
            if not text_content:
                continue

            if tag_name in _HEADING_TAGS:
                level = int(tag_name[1])
                # Update section path: trim to this level, then add
                section_path = section_path[:level - 1]
                section_path.append(text_content)
                elements.append(TextElement(
                    text=text_content,
                    element_type="heading",
                    section_path=list(section_path),
                    level=level,
                ))
            elif tag_name in _LIST_TAGS:
                elements.append(TextElement(
                    text=text_content,
                    element_type="list_item",
                    section_path=list(section_path),
                ))
            elif tag_name in _TABLE_CELL_TAGS:
                elements.append(TextElement(
                    text=text_content,
                    element_type="table_cell",
                    section_path=list(section_path),
                ))
            elif tag_name == "p":
                elements.append(TextElement(
                    text=text_content,
                    element_type="paragraph",
                    section_path=list(section_path),
                ))

        return _extract_text(soup), elements
