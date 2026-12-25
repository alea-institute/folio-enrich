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
_NOTE_MARK = re.compile(r"[(\[]?(?:\d{1,3}|[*\u2020\u2021]{1,3}|[a-z])[)\]]?")
_LISTS = ["ol", "ul", "menu"]
_LIST_STYLE = re.compile(r"(?:^|;)\s*list-style(?:-type)?\s*:([^;]*)", re.IGNORECASE)
_CSS_NUMBERS = {
    "none": "", "disc": "", "circle": "", "square": "", "decimal": "1", "lower-alpha": "a", "lower-latin": "a",
    "upper-alpha": "A", "upper-latin": "A", "lower-roman": "i", "upper-roman": "I",
}
_ROMAN = (
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
    (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
)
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
    _drop_note_marks(soup)
    _number_lists(soup)
    return soup


def _drop_note_marks(soup: BeautifulSoup) -> None:
    """Take out the raised links to footnotes, as the Word ingestor does.

    "on all claims.<sup>1</sup> For" would read "claims.1 For", which hides the
    end of the sentence. The number that begins the note itself stays.
    """
    for link in soup.find_all("a", href=True):
        if link.decomposed or not _NOTE_MARK.fullmatch(link.get_text().strip()):
            continue
        raised = link.find_parent("sup") or (link if link.find("sup") else None)
        if raised is None or "#" not in link["href"]:
            continue
        marks = re.split(r"[,;\s]+", raised.get_text().strip())
        if all(map(_NOTE_MARK.fullmatch, marks)) and _follows_text(raised):
            raised.decompose()


def _follows_text(tag: Tag) -> bool:
    """Whether text comes before *tag* in its own block."""
    for node in tag.previous_elements:
        if isinstance(node, Tag):
            if node.name in _BLOCK_TAGS or node.name == "br":
                return False
        elif type(node) in (NavigableString, CData) and node.strip():
            return True
    return False


def _number_lists(soup: BeautifulSoup) -> None:
    """Write each number that a browser shows before a list item into the item's text."""
    items: dict[int, tuple[Tag, list[Tag]]] = {}
    owners: dict[int, Tag | None] = {}
    for item in soup.find_all("li"):
        owner = item.find_parent([*_LISTS, "li"])
        if owner is not None and owner.name == "li":  # An item left open holds the ones after it.
            owner = owners[id(owner)]
        owners[id(item)] = owner
        if owner is not None and owner.name == "ol" and owner.find_parent("nav") is None:
            items.setdefault(id(owner), (owner, []))[1].append(item)
    for owner, numbered in items.values():
        backward = owner.has_attr("reversed")
        count = _whole_number(owner.get("start"), len(numbered) if backward else 1)
        for item in numbered:
            count = _whole_number(item.get("value"), count)
            marker = _marker(item, owner, count)
            count += -1 if backward else 1
            text = next((
                node for node in item.descendants
                if type(node) in (NavigableString, CData) and node.strip() and node.find_parent([*_LISTS, "li"]) is item
            ), None)
            # An author who numbers items by hand hides the browser's own numbers.
            if marker and text is not None and not re.match(rf"\s*[(\[]?{re.escape(marker)}[.)\]]", text):
                text.replace_with(NavigableString(f"{marker}. {text.lstrip()}"))


def _marker(item: Tag, owner: Tag, count: int) -> str:
    """The number in the style that the item or its list asks for. "" means none."""
    for tag in (item, owner):
        styles = _LIST_STYLE.findall(tag.get("style") or "")
        named = next((word for style in styles for word in style.lower().split() if word in _CSS_NUMBERS), None)
        kind = _CSS_NUMBERS[named] if named else tag.get("type")
        if kind is not None:
            break
    if kind == "" or count < 1:
        return "" if kind == "" else str(count)
    if kind in ("a", "A") and count <= 26 * 27:
        high, low = divmod(count - 1, 26)
        letters = (chr(96 + high) if high else "") + chr(97 + low)
    elif kind in ("i", "I") and count < 4000:
        letters, rest = "", count
        for value, digits in _ROMAN:
            letters += digits * (rest // value)
            rest %= value
    else:
        return str(count)
    return letters.upper() if kind.isupper() else letters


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
