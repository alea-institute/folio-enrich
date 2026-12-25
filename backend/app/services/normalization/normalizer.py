from __future__ import annotations

import functools
import logging
import re

from app.config import settings
from app.models.document import CanonicalText, DocumentFormat, TextChunk

logger = logging.getLogger(__name__)

# C0 controls (minus \t, \n, \r) and DEL: invalid in XML 1.0 and rejected by
# Excel writers. Spans index the normalized text, so replacing them with a space
# (collapsed below like any other whitespace) keeps every offset consistent.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Characters a reader never sees that split a word for every matcher: soft
# hyphen, zero-width space, word joiner, and byte-order mark. A soft hyphen that
# ends a line marks a broken word, so the line break goes too. Zero-width joiners
# stay, because Persian, Indic scripts, and emoji need them.
_INVISIBLE_CHARS = re.compile(r"\u00ad[^\S\n]*\n[^\S\n]*(?=[^\W\d_])|[\u00ad\u200b\u2060\ufeff]")
# PDFs often hold "fi" and similar pairs as one character.
_LIGATURES = str.maketrans({
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "st", "\ufb06": "st",
})

# Codes 80-9F are controls in Unicode and quotation marks, dashes, and "€" in
# Windows-1252. Text labeled Latin-1 almost always means the latter, as the HTML
# standard also assumes. 85 stays a line break, which Unicode text does use.
_WINDOWS_1252 = str.maketrans({
    code: bytes([code]).decode("cp1252", "replace").replace("\ufffd", " ")
    for code in range(0x80, 0xA0) if code != 0x85
})


def normalize_whitespace(text: str) -> str:
    text = _INVISIBLE_CHARS.sub("", text).translate(_LIGATURES).translate(_WINDOWS_1252)
    text = _CONTROL_CHARS.sub(" ", text)
    # Collapse runs of whitespace (except newlines) to single space
    text = re.sub(r"[^\S\n]+", " ", text)
    # Collapse 3+ newlines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Remove spaces adjacent to newlines
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def split_sentences(text: str) -> list[str]:
    """Sentence splitter using NuPunkt for legal-domain accuracy.

    NuPunkt handles legal citations (e.g., "42 U.S.C. § 1983", "No. 12-345")
    without incorrectly splitting at abbreviation periods.
    Falls back to regex if nupunkt is not installed.
    """
    tokenizer = _get_sentence_tokenizer()
    if tokenizer is not None:
        sentences = tokenizer.tokenize(text)
        return [s for s in sentences if s.strip()]
    # Fallback to regex if nupunkt not installed
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    return [p for p in parts if p.strip()]


@functools.lru_cache(maxsize=1)
def _get_sentence_tokenizer():
    """Load NuPunkt's default legal model once (nupunkt >= 0.6 API)."""
    try:
        from nupunkt import load_default_model
    except ImportError:
        logger.warning(
            "nupunkt is unavailable; falling back to a regex sentence splitter "
            "that breaks at legal abbreviations (e.g. 'Stat.', 'v.')"
        )
        return None
    return load_default_model()


def build_sentence_index(text: str) -> list[tuple[int, int, str]]:
    """Build a list of (start, end, sentence_text) for all sentences in text.

    Uses the same NuPunkt splitter as the pipeline, so sentence boundaries
    are consistent with the normalization stage.
    """
    sentences = split_sentences(text)
    index: list[tuple[int, int, str]] = []
    position = 0
    for sent in sentences:
        start = text.find(sent, position)
        if start == -1:
            start = position
        end = start + len(sent)
        index.append((start, end, sent))
        position = end
    return index


def find_sentence_for_span(
    sentence_index: list[tuple[int, int, str]],
    span_start: int,
    span_end: int,
) -> str | None:
    """Return the sentence containing the given character span, or None."""
    for sent_start, sent_end, sent_text in sentence_index:
        if sent_start <= span_start and span_end <= sent_end:
            return sent_text
    # Fallback: find the sentence whose overlap with the span is largest
    best = None
    best_overlap = 0
    for sent_start, sent_end, sent_text in sentence_index:
        overlap_start = max(sent_start, span_start)
        overlap_end = min(sent_end, span_end)
        overlap = max(0, overlap_end - overlap_start)
        if overlap > best_overlap:
            best_overlap = overlap
            best = sent_text
    return best


def chunk_text(
    text: str,
    max_chars: int | None = None,
    overlap: int | None = None,
) -> list[TextChunk]:
    if max_chars is None:
        max_chars = settings.max_chunk_chars
    if overlap is None:
        overlap = settings.chunk_overlap_chars

    if len(text) <= max_chars:
        return [
            TextChunk(
                text=text,
                start_offset=0,
                end_offset=len(text),
                chunk_index=0,
            )
        ]

    sentences = build_sentence_index(text)
    chunks: list[TextChunk] = []
    first_sentence = 0

    for next_sentence, (_, chunk_end, _) in enumerate(sentences, start=1):
        chunk_start = sentences[first_sentence][0]
        if (
            next_sentence < len(sentences)
            and sentences[next_sentence][1] - chunk_start <= max_chars
        ):
            continue

        chunks.append(
            TextChunk(
                text=text[chunk_start:chunk_end],
                start_offset=chunk_start,
                end_offset=chunk_end,
                chunk_index=len(chunks),
            )
        )
        # Keep the longest whole-sentence suffix that fits the overlap.
        while (
            first_sentence < next_sentence
            and chunk_end - sentences[first_sentence][0] > overlap
        ):
            first_sentence += 1

    return chunks


def normalize_and_chunk(
    raw_text: str, source_format: DocumentFormat = DocumentFormat.PLAIN_TEXT
) -> CanonicalText:
    normalized = normalize_whitespace(raw_text)
    chunks = chunk_text(normalized)

    # Populate sentence boundaries on each chunk
    for chunk in chunks:
        chunk.sentences = split_sentences(chunk.text)

    return CanonicalText(
        full_text=normalized,
        chunks=chunks,
        source_format=source_format,
    )
