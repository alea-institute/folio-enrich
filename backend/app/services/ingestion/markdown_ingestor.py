from __future__ import annotations

import re

from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_block.reference import reference
from markdown_it.rules_block.table import escapedSplit, getLine, table
from markdown_it.token import Token

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.html_ingestor import extract_html_text

_NOTE_LABEL = re.compile(r"\[\^([^\]\s]+)\]:[ \t]*")
_NOTE_MARK = re.compile(r"\[\^([^\]\s]+)\]")


def _note_or_reference(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """Leave "[^1]: Ibid." to the paragraph rule.

    Without this it is a link named "^1" to the address "Ibid.", and its text is
    gone.
    """
    if _NOTE_LABEL.match(state.src, state.bMarks[start] + state.tShift[start]):
        return False
    return reference(state, start, end, silent)


# Tags that Markdown files hold for formatting. A template's blank, such as
# "<Name of Party>" or "<Date>", has the same shape and is part of the text.
_INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "bdo", "big", "br", "cite", "code", "del", "dfn", "em", "font", "i",
    "img", "ins", "kbd", "mark", "q", "s", "small", "span", "strike", "strong", "sub", "sup",
    "tt", "u", "var", "wbr",
}
_BLOCK_TAGS = {
    "article", "aside", "blockquote", "body", "caption", "center", "col", "colgroup", "dd", "details",
    "div", "dl", "dt", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
    "head", "header", "hr", "html", "iframe", "li", "link", "main", "meta", "nav", "ol", "p",
    "picture", "pre", "script", "section", "source", "style", "summary", "svg", "table", "tbody", "td",
    "template", "tfoot", "th", "thead", "tr", "ul", "video",
}
_TAG_NAME = re.compile(r"</?([a-zA-Z][a-zA-Z0-9-]*)")
_TAG = re.compile(r"</?[a-zA-Z][^<>]*")


# These may stand alone. Any other tag without its end tag or an attribute, such as
# "<Section>", is a blank too.
_STAND_ALONE = {"body", "br", "dd", "dt", "hr", "html", "li", "p", "td", "th", "tr", "wbr"}


def _is_markup(tag: str, ended: set[str]) -> bool:
    """Whether *tag* formats the text. *ended* names the tags that the file ends."""
    name = _TAG_NAME.match(tag)
    if name is None:  # a comment, a declaration, or an instruction
        return True
    key = name[1].lower()
    return key in _INLINE_TAGS | _BLOCK_TAGS and (key in _STAND_ALONE | ended or "=" in tag)


def _ended_tags(content: str) -> set[str]:
    return {name.lower() for name in re.findall(r"</([a-zA-Z][a-zA-Z0-9-]*)\s*>", content)}


def _html_text(content: str, ended: set[str]) -> str:
    """The visible text of an HTML block, with the blanks of a template kept."""
    kept = _TAG.sub(lambda tag: tag[0] if _is_markup(tag[0], ended) else f"&lt;{tag[0][1:]}", content)
    return extract_html_text(kept)


def _whole_table(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """The parser's table rule, but a row keeps its cells beyond the header's.

    The rule drops them, and with them the document's words.
    """
    first = len(state.tokens)
    if not table(state, start, end, silent):
        return False
    cells: list[Token] = []
    for token in state.tokens[first:]:
        if token.type == "tr_open":
            cells = []
        elif token.type == "inline":
            cells.append(token)
        elif token.type == "tr_close" and cells and cells[0].map:
            source = escapedSplit(getLine(state, cells[0].map[0]).strip())
            if source[0] == "":
                source.pop(0)
            extra = [cell.strip() for cell in source[len(cells):]]
            cells[-1].content = "\n".join([cells[-1].content, *filter(None, extra)])
    return True


_MARKDOWN = MarkdownIt("commonmark").enable("table")
_MARKDOWN.block.ruler.at("table", _whole_table, {"alt": ["paragraph", "reference"]})
_MARKDOWN.block.ruler.at("reference", _note_or_reference)


def _note_labels(tokens: list[Token]) -> set[str]:
    """The labels of the notes that a paragraph's lines start."""
    starts = [
        token for before, token in zip([None, *tokens], tokens)
        if token.type == "text" and (before is None or before.type == "softbreak")
    ]
    return {label[1] for token in starts if (label := _NOTE_LABEL.match(token.content))}


def _inline_text(tokens: list[Token], notes: set[str], ended: set[str]) -> str:
    """The text without footnote marks. A mark with no note stays, as Markdown shows it."""
    parts: list[str] = []
    for token in tokens:
        if token.type == "text":
            text = token.content
            if not parts or parts[-1] == "\n":
                text = _NOTE_LABEL.sub("", text, count=1) if _NOTE_LABEL.match(text) else text
            parts.append(_NOTE_MARK.sub(lambda mark: "" if mark[1] in notes else mark[0], text))
        elif token.type == "code_inline":
            parts.append(token.content)
        elif token.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif token.type == "html_inline":
            if not _is_markup(token.content, ended):
                parts.append(token.content)
            elif re.match(r"<br\b", token.content, re.IGNORECASE):
                parts.append("\n")
        elif token.type == "image":
            parts.append(_inline_text(token.children or [], notes, ended))
    return "".join(parts)


class MarkdownIngestor(IngestorBase):
    def ingest(self, doc: DocumentInput) -> str:
        parts: list[str] = []
        previous_end = 0
        tokens = _MARKDOWN.parse(doc.content)
        notes = set().union(*(_note_labels(token.children or []) for token in tokens if token.type == "inline"))
        ended = _ended_tags(doc.content)
        lists: list[int | None] = []  # The next number of each open list. None is a bulleted one.
        number = ""
        for token in tokens:
            if token.type == "ordered_list_open":
                lists.append(int(token.attrs.get("start", 1)))
            elif token.type == "bullet_list_open":
                lists.append(None)
            elif token.type in {"ordered_list_close", "bullet_list_close"}:
                lists.pop()
            elif token.type == "list_item_open" and lists[-1] is not None:
                # Counted, because many files number every item "1."
                number = f"{lists[-1]}{token.markup} "
                lists[-1] += 1
            elif token.type == "list_item_open" or token.type == "list_item_close":
                number = ""

            if token.type == "inline":
                text = _inline_text(token.children or [], notes, ended)
            elif token.type in {"fence", "code_block"}:
                text = token.content
            elif token.type == "html_block":
                text = _html_text(token.content, ended)
            else:
                continue
            if not text or token.map is None:
                continue
            text, number = number + text, ""

            start, end = token.map
            if parts:
                # Adjacent blocks get a line break. A source gap gets a blank line.
                line_breaks = 2 if start > previous_end else 1
                previous_text = parts[-1]
                trailing_breaks = len(previous_text) - len(previous_text.rstrip("\n"))
                parts.append("\n" * max(0, line_breaks - trailing_breaks))
            parts.append(text)
            previous_end = end
        return "".join(parts)
