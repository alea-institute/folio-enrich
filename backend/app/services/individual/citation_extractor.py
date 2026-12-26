"""Pass 1 — Library-based legal citation extraction using Eyecite + CiteURL."""

from __future__ import annotations

import asyncio
import logging
import re
from bisect import bisect_left, bisect_right
from functools import partial
from itertools import accumulate
from uuid import uuid4

from app.models.annotation import Individual, IndividualClassLink, Span, StageEvent

logger = logging.getLogger(__name__)

# Citation type → FOLIO class label mapping
_CITATION_TYPE_MAP: dict[str, str] = {
    "FullCaseCitation": "Caselaw",
    "ShortCaseCitation": "Caselaw",
    "FullLawCitation": "Statute",
    "FullJournalCitation": "Legal Scholarship",
    "SupraCitation": "Caselaw",
    "IdCitation": "Caselaw",
    "UnknownCitation": "Legal Citation",
}


def _eyecite_type_name(citation) -> str:
    """Get the class name of an eyecite citation object."""
    return type(citation).__name__


def _extract_with_eyecite(text: str) -> list[Individual]:
    """Run eyecite extraction synchronously. Returns Individual objects."""
    try:
        from eyecite import get_citations
    except ImportError:
        logger.warning("eyecite not installed — skipping citation extraction")
        return []

    try:
        citations = get_citations(text)
    except Exception:
        logger.exception("eyecite extraction failed")
        return []

    individuals: list[Individual] = []
    for cite in citations:
        cite_type = _eyecite_type_name(cite)

        # Get matched text and span
        matched_text = cite.matched_text()
        if not matched_text:
            continue

        # Find span in original text
        token = cite.token
        start = token.start if hasattr(token, "start") else text.find(matched_text)
        end = token.end if hasattr(token, "end") else start + len(matched_text)

        if start < 0:
            continue

        # Determine FOLIO class label from citation type
        folio_label = _CITATION_TYPE_MAP.get(cite_type, "Legal Citation")

        # Build normalized form using eyecite's clean output methods
        if hasattr(cite, "corrected_citation_full"):
            full = cite.corrected_citation_full()
            normalized = full if full and full != matched_text else None
        elif hasattr(cite, "corrected_citation"):
            corr = cite.corrected_citation()
            normalized = corr if corr and corr != matched_text else None
        else:
            normalized = None

        individual = Individual(
            id=str(uuid4()),
            name=matched_text.strip(),
            mention_text=matched_text,
            individual_type="legal_citation",
            span=Span(start=start, end=end, text=matched_text),
            class_links=[
                IndividualClassLink(
                    folio_label=folio_label,
                    relationship="instance_of",
                    confidence=0.92,
                )
            ],
            confidence=0.92,
            source="eyecite",
            normalized_form=normalized,
            lineage=[
                StageEvent(
                    stage="individual_extraction",
                    action="created",
                    detail=f"eyecite: {cite_type}",
                    confidence=0.92,
                )
            ],
        )
        individuals.append(individual)

    return individuals


# CiteURL's list_cites cost grows superlinearly with input length (~16 s for a
# single 222 KB call vs <1 s as section-sized calls), so extraction runs per chunk.
_CITEURL_CHUNK_CHARS = 8000
# Overlap scanned past a forced (non-paragraph) split so a citation that starts
# before the cut is matched whole; only cites starting in the owned region count.
_CITEURL_LOOKAHEAD = 300

# Cached CiteURL state: the Citator is slow to build, so construct it once.
# _citeurl_state is None until the first attempt; afterwards it holds the status
# dict reported by citeurl_status() (and _citator holds the instance when ready).
_citator = None
_citeurl_state: dict | None = None


def _get_citator():
    """Return the shared CiteURL Citator, or None if citeurl is unavailable."""
    global _citator, _citeurl_state
    if _citeurl_state is None:
        try:
            from citeurl import Citator

            _citator = Citator()
            _citeurl_state = {"status": "ready"}
        except Exception as e:  # ImportError (e.g. missing 'markdown') or init failure
            _citator = None
            _citeurl_state = {
                "status": "error",
                "message": f"{type(e).__name__}: {e}",
            }
    return _citator


def citeurl_status() -> dict:
    """Report whether CiteURL imports and builds a Citator (for /health/detail)."""
    _get_citator()
    assert _citeurl_state is not None
    return dict(_citeurl_state)


def _reset_citeurl_cache() -> None:
    """Forget the cached Citator/status (used by tests)."""
    global _citator, _citeurl_state
    _citator = None
    _citeurl_state = None


def _split_long(text: str, offset: int, limit: int) -> list[tuple[int, int]]:
    """Split an over-long paragraph at newlines, then at whitespace near the limit.

    Returns absolute (start, end) pairs. A cut can still land inside a citation
    (e.g. between "42 U.S.C." and "§ 1983"); callers scan past each forced cut
    with ``_CITEURL_LOOKAHEAD`` chars of overlap to recover it.
    """
    pieces: list[tuple[int, int]] = []
    pos = 0
    n = len(text)
    while n - pos > limit:
        window = text[pos:pos + limit]
        # Prefer the last single newline, then the last whitespace, in the window
        cut = window.rfind("\n")
        if cut <= 0:
            cut = max(window.rfind(" "), window.rfind("\t"))
        if cut <= 0:
            cut = limit  # no whitespace at all — hard split
        pieces.append((offset + pos, offset + pos + cut))
        pos += cut
    if pos < n:
        pieces.append((offset + pos, offset + n))
    return pieces


def _chunk_text(text: str, limit: int = _CITEURL_CHUNK_CHARS) -> list[tuple[int, int, int]]:
    """Split text into (own_start, own_end, scan_end) regions at paragraph boundaries.

    Paragraphs (separated by blank lines) are grouped up to ``limit`` chars;
    a single paragraph over the limit is split further by ``_split_long``.
    Owned regions ``[own_start, own_end)`` tile ``text`` without overlap. CiteURL
    scans ``text[own_start:scan_end]``: paragraph-boundary chunks scan exactly
    what they own, while forced splits look ahead ``_CITEURL_LOOKAHEAD`` chars so
    a citation straddling the cut is still matched by the chunk it starts in.
    """
    # Paragraph boundaries: positions right after each "\n\n" run
    paragraphs: list[tuple[int, int]] = []
    pos = 0
    while pos < len(text):
        idx = text.find("\n\n", pos)
        if idx < 0:
            paragraphs.append((pos, len(text)))
            break
        # Swallow the full run of newlines into the current paragraph
        stop = idx
        while stop < len(text) and text[stop] == "\n":
            stop += 1
        paragraphs.append((pos, stop))
        pos = stop

    chunks: list[tuple[int, int, int]] = []
    cur: tuple[int, int] | None = None
    for p_start, p_end in paragraphs:
        if p_end - p_start > limit:
            if cur is not None:
                chunks.append((cur[0], cur[1], cur[1]))
                cur = None
            pieces = _split_long(text[p_start:p_end], p_start, limit)
            for i, (s, e) in enumerate(pieces):
                is_last = i == len(pieces) - 1
                scan_end = e if is_last else min(e + _CITEURL_LOOKAHEAD, p_end)
                chunks.append((s, e, scan_end))
            continue
        if cur is not None and p_end - cur[0] > limit:
            chunks.append((cur[0], cur[1], cur[1]))
            cur = None
        cur = (p_start, p_end) if cur is None else (cur[0], p_end)
    if cur is not None:
        chunks.append((cur[0], cur[1], cur[1]))
    return chunks


_SECTION_WORD = re.compile(r"(?:§|sec)", re.IGNORECASE)
_DECIMALS = re.compile(r"(?:\.\d+)*")
_SERIES_GAP = re.compile(r"[\s,;]*(?:and|or|to|through|&|[-\u2013\u2014])?\s*", re.IGNORECASE)


def _names_authority(cite, full_names: list[str], series_end: int | None, text: str) -> bool:
    """Whether a CiteURL hit points to the statute or rule that CiteURL gives for it.

    After "8 Del. C. § 251", CiteURL reads any later section number as Delaware
    Code. In a contract, "Section 3.3" is the contract's own, so a short form
    counts only with a sign that it continues the earlier citation.
    """
    short = cite.text.strip()
    if cite.parent is None or short.lower().startswith(("id", "rule")):
        return True
    if cite.name and any(re.match(re.escape(name) + r"(?![\w.-])", cite.name) for name in full_names):
        return True  # "Section 1983" after "42 U.S.C. § 1983"
    if series_end is not None and _SERIES_GAP.fullmatch(text[series_end:cite.span[0]]):
        return True  # "§§ 504B.161, 504B.165 and 504B.171"
    chapter = cite.tokens.get("chapter")
    if chapter is not None and chapter == cite.parent.tokens.get("chapter"):
        return True  # "Section 504B.165" after "Minn. Stat. § 504B.161"
    # Contracts number sections "3.3", and statutes "1988".
    return bool(_SECTION_WORD.match(short)) and bool(re.search(r"\d{3}", short)) and "." not in cite.text


# The next number of "28 U.S.C. §§ 1331, 1332(a), and 1343(a)(3)".
_NEXT_SECTION = re.compile(
    r"(?:\s*[,;]\s*(?:and|or|&)?|\s*&|\s+(?:and|or|to|through))\s*"
    r"(?P<section>\d[\w:]*(?:[.\-\u2011]\w+)*(?:\((?:\d{1,2}|[A-Za-z]|[ivx]{2,5})\)(?:\s?\((?:\d{1,2}|[A-Za-z]|[ivx]{2,5})\))*)?)"
    # Not the volume of the next citation, a date, or an amount.
    r"(?![\w%/]|[.,]\d|\s+(?:[A-Z]|\((?:18|19|20)\d\d\)\s*[A-Z]|percent\b|dollars\b|days?\b|weeks?\b|months?\b|years?\b|hours?\b|times\b"
    r"|other\b|others\b|more\b|(?:business|calendar)\b))"
)
_LAST_OF_SERIES = re.compile(r"\b(?:and|or)\b|&")
_SECTIONS = re.compile(r"(?P<code>.*?)\s*§§\s*(?P<first>\S+.*)", re.DOTALL)


def _rest_of_series(text: str, found: list[Individual], citator) -> list[Individual]:
    """The sections after the first in "28 U.S.C. §§ 1331 and 1343", which name no code of their own."""
    ends = {ind.span.start: ind.span.end for ind in found}
    more: list[Individual] = []
    for ind in found:
        series = _SECTIONS.fullmatch(ind.mention_text)
        if series is None or not series["code"]:
            continue
        end = ind.span.end
        while following := _NEXT_SECTION.match(text, end):
            is_last = _LAST_OF_SERIES.search(text[end:following.start("section")])
            start, end = following.span("section")
            if start in ends:  # CiteURL read this one itself.
                end = max(end, ends[start])
                if is_last:
                    break
                continue
            section = text[start:end]
            cite = citator.cite(f"{series['code']} § {section}")
            if cite is None or not cite.name:
                break
            ends[start] = end
            more.append(Individual(
                id=str(uuid4()),
                name=section,
                mention_text=section,
                individual_type="legal_citation",
                span=Span(start=start, end=end, text=section),
                class_links=[
                    IndividualClassLink(folio_label="Legal Citation", relationship="instance_of", confidence=0.90)
                ],
                confidence=0.90,
                source="citeurl",
                normalized_form=cite.name,
                url=cite.URL,
                lineage=[
                    StageEvent(
                        stage="individual_extraction",
                        action="created",
                        detail=f"citeurl: next section after {ind.mention_text}",
                        confidence=0.90,
                    )
                ],
            ))
            if is_last:  # "§§ 1331 and 1332, 5 plaintiffs" counts people next.
                break
    return more


def _normalize_with_citeurl(text: str, individuals: list[Individual]) -> list[Individual]:
    """Run CiteURL normalization on existing individuals + find additional citations."""
    citator = _get_citator()
    if citator is None:
        # Loud failure: without CiteURL, statute/regulation citations (Minn. Stat.,
        # C.F.R., U.S.C.) are never extracted. Eyecite results still flow through.
        logger.error(
            "CiteURL unavailable (%s) — statute/regulation citation extraction is "
            "DEGRADED; returning eyecite citations only",
            (_citeurl_state or {}).get("message", "unknown error"),
        )
        return individuals

    # Try to normalize existing eyecite individuals
    read: dict[str, object] = {}  # A document repeats its citations, and each reading is slow.
    for ind in individuals:
        try:
            if ind.mention_text not in read:
                read[ind.mention_text] = citator.cite(ind.mention_text)
            cite = read[ind.mention_text]
            if cite:
                if cite.URL:
                    ind.url = cite.URL
                # Citation.name is CiteURL's canonical form; str(cite) is the matched text
                normalized = cite.name
                if normalized and normalized != ind.mention_text:
                    ind.normalized_form = normalized
        except Exception:
            pass  # CiteURL couldn't parse this particular citation

    # Also run CiteURL's own extraction for anything eyecite missed, per chunk
    # Looked up by place: comparing each hit with every other one is quadratic in their number.
    by_start = sorted(individuals, key=lambda ind: ind.span.start)
    starts = [ind.span.start for ind in by_start]
    reach = list(accumulate((ind.span.end for ind in by_start), max))  # The farthest end up to each start.
    citeurl_starts: list[int] = []  # In order, and no two of these spans overlap.
    citeurl_ends: list[int] = []
    # Eyecite individuals superseded by a longer CiteURL span. Eyecite often emits a
    # bare "§" for Minn. Stat. cites; left in place, the deduplicator (eyecite
    # outranks citeurl) folds every statute hit into that "§" record.
    superseded: set[str] = set()

    def _covered(start: int, end: int) -> bool:
        # Skip only when an existing span contains this one and is at least as long.
        count = bisect_right(starts, start)
        return count > 0 and end <= reach[count - 1]

    extra: list[Individual] = []
    for own_start, own_end, scan_end in _chunk_text(text):
        chunk = text[own_start:scan_end]
        if not chunk.strip():
            continue
        try:
            citeurl_citations = citator.list_cites(chunk)
        except Exception:
            logger.debug("CiteURL list_cites failed on chunk at %d", own_start, exc_info=True)
            continue

        full_names = list(dict.fromkeys(
            cite.name for cite in citeurl_citations if cite.parent is None and cite.name
        ))
        series_end: int | None = None
        for cite in citeurl_citations:
            try:
                named = _names_authority(cite, full_names, series_end, chunk)
                series_end = cite.span[1] if named else None
                if not named and not _SECTION_WORD.match(cite.text.strip()):
                    continue  # A bare "4.3" is a heading's number.
                start = own_start + cite.span[0]
                end = own_start + cite.span[1]
                # CiteURL sometimes includes surrounding whitespace (e.g. " 56.01")
                while start < end and text[start].isspace():
                    start += 1
                while end > start and text[end - 1].isspace():
                    end -= 1
                if not named:  # CiteURL stops "Section 3.4" at "3" if no statute is numbered so.
                    end = _DECIMALS.match(text, end).end()
                # Lookahead text belongs to the next chunk; it reports its own cites
                if start >= end or not (own_start <= start < own_end):
                    continue
                if _covered(start, end):
                    continue
                # A forced split can leave a fragment of a cite already matched
                # by the previous chunk's lookahead; never emit overlapping hits
                place = bisect_left(citeurl_starts, end)
                if place and start < citeurl_ends[place - 1]:
                    continue

                for ind in by_start[bisect_left(starts, start):bisect_right(starts, end)]:
                    if ind.span.end <= end and end - start > ind.span.end - ind.span.start:
                        superseded.add(ind.id)

                matched = text[start:end]
                url = cite.URL if named else None
                normalized = cite.name if named and cite.name and cite.name != matched else None

                individual = Individual(
                    id=str(uuid4()),
                    name=matched,
                    mention_text=matched,
                    individual_type="legal_citation",
                    span=Span(start=start, end=end, text=matched),
                    class_links=[
                        IndividualClassLink(
                            folio_label="Legal Citation",
                            relationship="instance_of",
                            confidence=0.90,
                        )
                    ],
                    confidence=0.90,
                    source="citeurl",
                    normalized_form=normalized,
                    url=url,
                    lineage=[
                        StageEvent(
                            stage="individual_extraction",
                            action="created",
                            detail="citeurl: additional citation",
                            confidence=0.90,
                        )
                    ],
                )
                extra.append(individual)
                citeurl_starts.insert(place, start)
                citeurl_ends.insert(place, end)
            except Exception:
                logger.debug("Skipping unparseable CiteURL citation", exc_info=True)
                continue

    # A "§" that no longer citation replaced names nothing.
    kept = [ind for ind in individuals if ind.id not in superseded and ind.mention_text.strip(" §")]
    found = kept + extra
    return found + _rest_of_series(text, found, citator)


# One line break with the spaces around it, or other space that is not one plain space.
_LOOSE_SPACE = re.compile(r"(?<!\n)[^\S\n]*\n[^\S\n]*(?=[^\s])|[^\S\n]{2,}|[^\S\n ]")


def _with_single_spaces(text: str) -> tuple[str, list[int], list[int]]:
    """A copy whose lines are joined, and the places where its offsets drift from *text*.

    Both citation libraries expect "410 U.S. 113" on one line with single spaces.
    A blank line stays, because no citation crosses it.
    """
    parts: list[str] = []
    places, drifts = [0], [0]
    copied = length = 0
    for space in _LOOSE_SPACE.finditer(text):
        parts += (text[copied:space.start()], " ")
        length += space.start() - copied + 1
        copied = space.end()
        places.append(length)
        drifts.append(copied - length)
    parts.append(text[copied:])
    return "".join(parts), places, drifts


def _place_in(text: str, individual: Individual, places: list[int], drifts: list[int]) -> None:
    """Move *individual* from the copy to *text*. Its name keeps the single spaces."""
    span = individual.span
    start = span.start + drifts[bisect_right(places, span.start) - 1]
    end = span.end - 1 + drifts[bisect_right(places, span.end - 1) - 1] + 1
    individual.mention_text = text[start:end]
    individual.span = Span(start=start, end=end, text=text[start:end])


class CitationExtractor:
    """Extracts legal citations using Eyecite + CiteURL."""

    async def extract(self, text: str) -> list[Individual]:
        """Extract citations from text. Runs sync libraries in executor."""
        loop = asyncio.get_event_loop()
        source = text
        text, places, drifts = _with_single_spaces(source)

        # Run eyecite in executor (sync library)
        individuals = await loop.run_in_executor(
            None, partial(_extract_with_eyecite, text)
        )

        # Run citeurl normalization + additional extraction in executor
        individuals = await loop.run_in_executor(
            None, partial(_normalize_with_citeurl, text, individuals)
        )

        for individual in individuals:
            _place_in(source, individual, places, drifts)

        logger.info("Citation extraction found %d citations", len(individuals))
        return individuals
