from __future__ import annotations

from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_block.table import escapedSplit, getLine, table
from markdown_it.token import Token

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase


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


_MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")
_MARKDOWN.block.ruler.at("table", _whole_table, {"alt": ["paragraph", "reference"]})


def _inline_text(tokens: list[Token]) -> str:
    parts: list[str] = []
    for token in tokens:
        if token.type in {"text", "code_inline"}:
            parts.append(token.content)
        elif token.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif token.type == "image":
            parts.append(_inline_text(token.children or []))
    return "".join(parts)


class MarkdownIngestor(IngestorBase):
    def ingest(self, doc: DocumentInput) -> str:
        parts: list[str] = []
        previous_end = 0
        for token in _MARKDOWN.parse(doc.content):
            if token.type == "inline":
                text = _inline_text(token.children or [])
            elif token.type in {"fence", "code_block"}:
                text = token.content
            else:
                continue
            if not text or token.map is None:
                continue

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
