from __future__ import annotations

import base64
import io
from collections.abc import Iterator
from typing import TYPE_CHECKING

from app.models.document import DocumentInput
from app.services.ingestion.base import IngestorBase
from app.services.ingestion.word_numbering import WordNumbering

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument


class WordIngestor(IngestorBase):
    # WordprocessingML main namespace
    _W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    _MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"

    def ingest(self, doc: DocumentInput) -> str:
        from docx import Document

        # Content is base64-encoded docx bytes. Never hand the request content
        # to Document() directly: python-docx treats a str as a filesystem path,
        # so a body like "/etc/passwd" would be opened on the server.
        docx_bytes = b""
        try:
            docx_bytes = base64.b64decode(doc.content)
            document = Document(io.BytesIO(docx_bytes))
        except Exception as exc:
            if docx_bytes.startswith(b"PK"):  # a real .docx, which is a ZIP package
                raise ValueError(
                    "Could not read the Word document: the .docx file is damaged or incomplete."
                ) from exc
            raise ValueError(
                "Could not read the Word document: expected base64-encoded .docx content."
            ) from exc

        return self._extract_all_text(document)

    def _extract_all_text(self, document: DocxDocument) -> str:
        """Gather paragraph text and inline controls in document order.

        Iterating python-docx ``document.paragraphs`` skips paragraphs nested
        inside ``w:sdt``/``w:sdtContent`` (block-level content controls), so
        documents that wrap their body in content controls extract as empty
        (and the pipeline then mis-detects the raw ZIP bytes as plain text).
        Walking the parsed ``word/document.xml`` tree for all ``w:p`` elements —
        ``iter`` recurses through ``w:sdt``, tables, and text boxes — captures
        that text regardless of nesting.

        Each ``w:p`` is visited once by the top-level ``iter``; ``_para_text``
        prunes any *nested* ``w:p`` (e.g. a text box's ``w:txbxContent`` inside a
        run) so its text is emitted once — by its own visit — instead of being
        both glued onto the host paragraph and re-emitted (which corrupted output
        for docs containing text boxes / pull-quotes).

        NOTE: table-cell text (``w:tbl/w:tc/w:p``) is now included (it was
        excluded by ``document.paragraphs``). This is deliberate — legal
        documents carry substantive text in tables.
        """
        self._load_styles(document)
        body = document.element.body  # lxml element for <w:body>
        paragraphs = self._paragraphs(body, self._numbering(document))
        for kind in ("footnote", "endnote"):
            paragraphs.extend(self._note_paragraphs(document, body, kind))
        return "\n\n".join(paragraphs)

    def _numbering(self, document: DocxDocument) -> WordNumbering:
        """A fresh count of the document's lists. The body and each kind of note have their own."""
        from docx.oxml import parse_xml

        part = self._related_part(document, "numbering")
        root = None if part is None else parse_xml(part.blob)
        return WordNumbering(root, self._style_chain, self._default_styles.get("paragraph"))

    def _related_part(self, document: DocxDocument, kind: str):
        return next(
            (
                rel.target_part
                for rel in document.part.rels.values()
                if not rel.is_external and rel.reltype.endswith(f"/{kind}")
            ),
            None,
        )

    def _is_gone(self, para) -> bool:
        """Whether a paragraph with no text left is itself deleted, moved away, or hidden."""
        w = self._W_NS
        mark = para.find(f"{{{w}}}pPr/{{{w}}}rPr")
        if mark is not None and any(mark.find(f"{{{w}}}{tag}") is not None for tag in ("del", "moveFrom")):
            return True
        own = self._vanish(para.find(f"{{{w}}}pPr"))
        return self._style_hides(para, "pPr", "pStyle", "paragraph") if own is None else own

    def _paragraphs(self, root, numbering: WordNumbering) -> list[str]:
        """The text of every non-empty paragraph under *root*, after its number if it has one."""
        paragraphs: list[str] = []
        for para in root.iter(f"{{{self._W_NS}}}p"):
            if self._skip_fallback_paragraph(para):
                continue
            text = self._para_text(para)
            if not text and self._is_gone(para):
                continue
            number = numbering.next_number(para)  # An empty paragraph also takes a number.
            if text:
                paragraphs.append(f"{number} {text}" if number else text)
        return paragraphs

    def _note_paragraphs(self, document: DocxDocument, body, kind: str) -> list[str]:
        """The document's footnotes or endnotes, in the order the body cites them.

        Notes live in their own package part. Following the body's references
        leaves out Word's separator notes and any note whose reference is gone.
        """
        from docx.oxml import parse_xml

        w = self._W_NS
        part = self._related_part(document, f"{kind}s")
        if part is None:
            return []
        notes = {
            note.get(f"{{{w}}}id"): note
            for note in parse_xml(part.blob).iter(f"{{{w}}}{kind}")
        }
        cited = dict.fromkeys(
            ref.get(f"{{{w}}}id")
            for ref in body.iter(f"{{{w}}}{kind}Reference")
            if next(ref.iterancestors(f"{{{w}}}moveFrom", f"{{{w}}}del"), None) is None
        )
        numbering = self._numbering(document)
        return [
            text
            for note_id in cited
            if note_id in notes
            for text in self._paragraphs(notes[note_id], numbering)
        ]

    def _skip_fallback_paragraph(self, para) -> bool:
        """Skip fallback paragraphs unless they supply an otherwise missing text box."""
        w = self._W_NS
        mc = self._MC_NS
        for fallback in para.iterancestors(f"{{{mc}}}Fallback"):
            alternate_content = fallback.getparent()
            if (
                alternate_content.tag != f"{{{mc}}}AlternateContent"
                or next(para.iterancestors(f"{{{w}}}txbxContent"), None) is None
                or alternate_content.find(
                    f"./{{{mc}}}Choice//{{{w}}}txbxContent//{{{w}}}p"
                ) is not None
            ):
                return True
        return False

    def _load_styles(self, document: DocxDocument) -> None:
        """Index the styles, so that a run's hidden setting can be looked up in them."""
        w = self._W_NS
        self._hiding_styles: dict[str | None, bool] = {}
        self._last_paragraph: tuple = (None, False)
        try:
            root = document.styles.element
        except (KeyError, AttributeError):  # A file may have no styles part.
            self._styles, self._default_styles, self._hidden_by_default = {}, {}, False
            return
        styles = root.findall(f"{{{w}}}style")
        self._styles = {style.get(f"{{{w}}}styleId"): style for style in styles}
        self._default_styles = {
            style.get(f"{{{w}}}type"): style.get(f"{{{w}}}styleId")
            for style in styles if style.get(f"{{{w}}}default") in ("1", "true", "on")
        }
        self._hidden_by_default = bool(self._vanish(root.find(f"{{{w}}}docDefaults/{{{w}}}rPrDefault")))

    def _style_chain(self, style_id: str | None) -> Iterator:
        """A style, then each style that it is based on."""
        w = self._W_NS
        seen = set()  # A damaged file can base a style on itself.
        while style_id in self._styles and style_id not in seen:
            seen.add(style_id)
            style = self._styles[style_id]
            yield style
            based_on = style.find(f"{{{w}}}basedOn")
            style_id = None if based_on is None else based_on.get(f"{{{w}}}val")

    def _vanish(self, element) -> bool | None:
        """The hidden-text setting (Font > Hidden) of a run or style, or None if it has none."""
        w = self._W_NS
        vanish = None if element is None else element.find(f"{{{w}}}rPr/{{{w}}}vanish")
        return None if vanish is None else vanish.get(f"{{{w}}}val", "1") not in ("0", "false", "off")

    def _style_hides(self, element, properties: str, reference: str, kind: str) -> bool:
        """Whether the style of a run or paragraph hides text. The nearest setting counts."""
        w = self._W_NS
        named = element.find(f"{{{w}}}{properties}/{{{w}}}{reference}")
        style_id = self._default_styles.get(kind) if named is None else named.get(f"{{{w}}}val")
        known = self._hiding_styles
        if style_id not in known:
            hides, passed = None, [style_id]
            for style in self._style_chain(style_id):
                passed.append(style.get(f"{{{w}}}styleId"))
                hides = known.get(passed[-1], self._vanish(style))
                if hides is not None:
                    break
            known.update(dict.fromkeys(passed, bool(hides)))  # Each style on the way inherits it.
        return known[style_id]

    def _is_hidden(self, run) -> bool:
        """Whether Word hides the run, by its own setting or by a style.

        The run's own setting wins. Otherwise a paragraph style and a character
        style that both hide text cancel out, as the file format demands.
        """
        own = self._vanish(run)
        if own is not None:
            return own
        para = next(run.iterancestors(f"{{{self._W_NS}}}p"), None)
        if para is not self._last_paragraph[0]:  # Its runs come together, so look at it once.
            self._last_paragraph = (para, para is not None and self._style_hides(para, "pPr", "pStyle", "paragraph"))
        by_paragraph = self._last_paragraph[1]
        return self._hidden_by_default or by_paragraph != self._style_hides(run, "rPr", "rStyle", "character")

    def _para_text(self, para) -> str:
        """Collect a paragraph's text, skipping any descendant ``w:p``.

        Descendant paragraphs (text boxes, nested content) are handled by their
        own top-level visit, so pruning them here avoids double emission and the
        boundary-merge that glued nested text onto the host paragraph.
        """
        w = self._W_NS
        parts: list[str] = []

        def walk(el) -> None:
            for child in el:
                tag = child.tag
                if tag == f"{{{w}}}p":
                    continue  # nested paragraph handled by its own visit
                if tag == f"{{{w}}}moveFrom":
                    continue  # tracked move: the text now sits in w:moveTo
                if tag == f"{{{w}}}r" and self._is_hidden(child):
                    continue
                if tag == f"{{{w}}}t":
                    if child.text:
                        parts.append(child.text)
                elif tag == f"{{{w}}}noBreakHyphen":
                    parts.append("\u2011")
                elif tag == f"{{{w}}}tab":
                    parts.append("\t")
                elif tag in (f"{{{w}}}br", f"{{{w}}}cr"):
                    parts.append("\n")
                else:
                    walk(child)

        walk(para)
        return "".join(parts).strip()
