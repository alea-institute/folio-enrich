from __future__ import annotations

import re

from bs4 import BeautifulSoup
from bs4.element import CData, NavigableString, PageElement, Tag

from app.models.document import DocumentInput, TextElement
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.html_numbering import (
    StyleSheet,
    number_in_style,
    parse_declarations,
    read_style_sheet,
    write_counters,
)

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
_NOTE_MARK = re.compile(r"[(\[]?(?:\d{1,3}|[*\u2020\u2021]{1,3}|[a-z])[)\]]?")
_LISTS = ["ol", "ul", "menu"]
_TYPES = {"1": "decimal", "a": "lower-alpha", "A": "upper-alpha", "i": "lower-roman", "I": "upper-roman"}
_FLOATS = re.compile(r"(?:^|;)\s*float\s*:\s*(?:left|right)\b", re.IGNORECASE)
_TYPED_NUMBER = re.compile(r"\s*[(\[]?(\w+)(?:[.)\]](?!\d)|(?:\.\d+)+\.?\s+[A-Z])")
_HTML_WHITESPACE = re.compile(r"[ \t\r\n\f]+")


def extract_html_text(content: str) -> str:
    """Extract visible text while preserving inline words and line boundaries."""
    return _extract_text(_parse_html(content))


def _parse_html(content: str) -> BeautifulSoup:
    soup = BeautifulSoup(content, "html.parser")
    sheet = read_style_sheet("\n".join(style.get_text() for style in soup("style")))
    for element in soup(["script", "style", "head", "template"]):
        element.decompose()
    for element in soup.find_all(_is_hidden):
        # Removing a parent removes its children, which this list may also hold.
        if not element.decomposed:
            element.decompose()
    _drop_note_marks(soup)
    # LibreOffice floats a list's number beside its text, with no space between them.
    for label in soup.find_all("span", style=_FLOATS):
        if re.search(r"[\d.)\]]", label.get_text()):  # A large first letter floats too, and stays in its word.
            label.append(" ")
    numbered = write_counters(soup, sheet) if sheet.counts else set()
    _number_lists(soup, sheet, numbered)
    return soup


def _drop_note_marks(soup: BeautifulSoup) -> None:
    """Take out the raised links to footnotes, as the Word ingestor does.

    "on all claims.<sup>1</sup> For" would read "claims.1 For", which hides the
    end of the sentence. The number that begins the note itself stays.
    """
    in_block = False  # Whether text has come before in the same block.
    after_text: set[int] = set()
    links: list[Tag] = []
    for node in soup.descendants:
        if isinstance(node, Tag):
            if node.name in _BLOCK_TAGS or node.name == "br":
                in_block = False
            elif node.name in ("a", "sup") and in_block:
                after_text.add(id(node))
            if node.name == "a" and node.get("href"):
                links.append(node)
        elif type(node) in (NavigableString, CData) and node.strip():
            in_block = True

    for link in links:
        if "#" not in link["href"] or not _NOTE_MARK.fullmatch(link.get_text().strip()):
            continue
        raised = link.find_parent("sup") or (link if link.find("sup") else None)
        if raised is None or id(raised) not in after_text:
            continue
        if all(map(_NOTE_MARK.fullmatch, re.split(r"[,;\s]+", raised.get_text().strip()))):
            raised.clear()  # Taking the tag itself out would search all its neighbors.


def _number_lists(soup: BeautifulSoup, sheet: StyleSheet, numbered: set[int]) -> None:
    """Write each number that a browser shows before a list item into the item's text."""
    # The nearest list or item around each tag, itself included. One pass finds them
    # all, because asking each tag for its parents takes too long in a deep list.
    holders: dict[int, Tag | None] = {id(soup): None}
    in_menu: dict[int, bool] = {id(soup): False}
    owners: dict[int, Tag | None] = {}
    items: dict[int, tuple[Tag, list[Tag]]] = {}
    texts: dict[int, NavigableString] = {}  # the first text of each item
    for node in soup.descendants:
        holder = holders[id(node.parent)]
        if not isinstance(node, Tag):
            if holder is not None and type(node) in (NavigableString, CData) and node.strip():
                texts.setdefault(id(holder), node)
            continue
        in_menu[id(node)] = in_menu[id(node.parent)] or node.name == "nav"
        holders[id(node)] = node if node.name == "li" or node.name in _LISTS else holder
        if node.name != "li":
            continue
        # An item left open holds the ones after it.
        owner = owners[id(holder)] if holder is not None and holder.name == "li" else holder
        owners[id(node)] = owner
        if owner is not None and owner.name == "ol" and not in_menu[id(owner)]:
            items.setdefault(id(owner), (owner, []))[1].append(node)
    for owner, own_items in items.values():
        backward = owner.has_attr("reversed")
        count = _whole_number(owner.get("start"), len(own_items) if backward else 1)
        for item in own_items:
            count = _whole_number(item.get("value"), count)
            marker = "" if id(item) in numbered else _marker(item, owner, count, sheet)
            count += -1 if backward else 1
            text = texts.get(id(item))
            if marker and text is not None and not _is_numbered(text, marker):
                text.replace_with(NavigableString(f"{marker}. {text.lstrip()}"))


def _is_numbered(text: str, marker: str) -> bool:
    """Whether an author typed the number. Such a page hides the browser's own numbers.

    "1. Term" and "1.1 Term" are numbered. "1.5 million dollars" is not.
    """
    typed = _TYPED_NUMBER.match(text)
    return typed is not None and typed[1] == marker


def _marker(item: Tag, owner: Tag, count: int, sheet: StyleSheet) -> str:
    """The number in the style that the item, its list, or the style sheet asks for. "" means none."""
    kind = ""
    for tag in (item, owner):
        style = sheet.styles(tag)[0] | parse_declarations(tag.get("style") or "")
        if tag is item and style.get("display", "list-item").lower() != "list-item":
            return ""  # Only a list item has a number.
        named = f"{style.get('list-style', '')} {style.get('list-style-type', '')}".lower().split()
        kind = next((word for word in reversed(named) if number_in_style(1, word) is not None), "")
        kind = kind or _TYPES.get(tag.get("type") or "", "")
        if kind:
            break
    return number_in_style(count, kind) or ""


def _whole_number(value: str | None, default: int) -> int:
    return int(value) if value and re.fullmatch(r"\s*-?[0-9]{1,9}\s*", value) else default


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
