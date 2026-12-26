"""Pass 2 — Custom regex/spaCy entity extractors for structured entities."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterator
from functools import partial
from uuid import uuid4

from app.models.annotation import Individual, IndividualClassLink, Span, StageEvent
from app.services.individual.heading_names import Headings

logger = logging.getLogger(__name__)

_BLANK_LINE = re.compile(r"\n\s*\n")


def _paragraphs(text: str) -> Iterator[tuple[int, int]]:
    """Yield the bounds of each stretch of *text* between blank lines."""
    start = 0
    for gap in _BLANK_LINE.finditer(text):
        yield start, gap.start()
        start = gap.end()
    yield start, len(text)


def _matches(pattern: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    """``pattern.finditer(text)``, except that no match crosses a blank line.

    A blank line separates paragraphs, headings, and signature blocks, so words
    on both sides of one never form one mention.
    """
    for start, end in _paragraphs(text):
        yield from pattern.finditer(text, start, end)


class EntityExtractor(ABC):
    """Base class for individual entity extractors."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def folio_label(self) -> str: ...

    @property
    def source(self) -> str:
        return "regex"

    @property
    def confidence(self) -> float:
        return 0.90

    @abstractmethod
    def extract_sync(self, text: str) -> list[Individual]: ...

    def _make_individual(
        self,
        text: str,
        matched: str,
        start: int,
        end: int,
        *,
        name: str | None = None,
        confidence: float | None = None,
        normalized: str | None = None,
        folio_label: str | None = None,
        source: str | None = None,
    ) -> Individual:
        # Patterns may end in whitespace that callers strip from the mention;
        # the span must cover the mention and nothing else.
        raw = text[start:end]
        if raw != matched and raw.strip() == matched:
            start += len(raw) - len(raw.lstrip())
            end = start + len(matched)
        conf = confidence or self.confidence
        return Individual(
            id=str(uuid4()),
            name=name or matched.strip(),
            mention_text=matched,
            individual_type="named_entity",
            span=Span(start=start, end=end, text=matched),
            class_links=[
                IndividualClassLink(
                    folio_label=folio_label or self.folio_label,
                    relationship="instance_of",
                    confidence=conf,
                )
            ],
            confidence=conf,
            source=source or self.source,
            normalized_form=normalized,
            lineage=[
                StageEvent(
                    stage="individual_extraction",
                    action="created",
                    detail=f"{self.source}: {self.name}",
                    confidence=conf,
                )
            ],
        )


# A number, matched from its first digit: never the "000" of "1,000" or the "5"
# of "0.5" or ".5". The first form is the European "1.234,56".
_DIGITS = (
    r"(?:(?<![\w.])\.\d+|(?<!\w)(?<!\d[.,/])"
    r"(?:\d{1,3}(?:\.\d{3})+,\d{1,2}|\d(?:[\d,]*\d)?(?:\.\d+)?))"
)
_SCALE = r"(?:hundred|thousand|million|billion|trillion)"
_NUMBER_WORD = (
    r"(?:(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety)\b"
    rf"|{_SCALE}\b(?:\s+and\b|(?<!hundred),)?)"
)
# "twenty-five", "two hundred and fifty", "one thousand, five hundred". The
# "million" of "$5 million, thirty days" ends another number, so it starts none
# here. The limit keeps a long run of number words from taking quadratic time.
_WORDS = (
    rf"\b(?!(?<=[\d)][\s-]){_SCALE}\b){_NUMBER_WORD}(?:[\s-]+{_NUMBER_WORD}){{0,20}}"
)


class MonetaryAmountExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "monetary_amount"

    @property
    def folio_label(self) -> str:
        return "Monetary Amount"

    @property
    def confidence(self) -> float:
        return 0.93

    # Scale words are case-insensitive and word-bounded; single-letter scale
    # suffixes are case-sensitive and must end the word, so "$10 more" or
    # "$20 Monthly" never absorb the next word's initial.
    _PATTERN = re.compile(
        r"(?:[$€£¥₹])\s*(?:\d{1,3}(?:\.\d{3})+,\d{1,2}\b|\.\d+|\d(?:[\d,]*\d)?(?:\.\d+)?)"
        r"(?:\s*(?:hundred|thousand|million|billion|trillion)\b(?:\s+dollars?\b)?"
        r"|(?-i:\s?(?:[KMBT]|MM|bn)|[kmb]|mm)\b)?|"
        rf"{_DIGITS}\s*(?:{_SCALE}\s+)?(?:dollars?|cents?|USD|EUR|GBP|JPY)\b|"
        rf"{_WORDS}(?:\s+and\s+(?:no|\d\d)/100)?\s+(?:dollars?|cents?|pounds?|euros?)\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            raw = m.group()
            matched = raw.strip()
            if len(matched) < 2:
                continue
            # Keep the span aligned with the stripped mention text.
            start = m.start() + (len(raw) - len(raw.lstrip()))
            results.append(
                self._make_individual(text, matched, start, start + len(matched))
            )
        return results


class DateExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "date"

    @property
    def folio_label(self) -> str:
        return "Date"

    @property
    def confidence(self) -> float:
        return 0.92

    _MONTHS = (
        r"January|February|March|April|May|June|July|August|"
        r"September|October|November|December|"
        r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec"
    )

    _PATTERN = re.compile(
        rf"(?:\b(?:{_MONTHS})\.?\s+\d{{1,2}},?\s+\d{{4}}\b)|"      # January 15, 2023
        rf"(?:\b\d{{1,2}}\s+(?:{_MONTHS})\.?\s+\d{{4}}\b)|"        # 15 January 2023
        # 01/15/2023, but not part of a docket number such as 12345/67/8901
        r"(?:(?<![\w/])\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})(?![\w/]))|"
        r"(?:(?<![\w-])\d{4}-\d{2}-\d{2}(?!-?\d))|"                 # 2023-01-15
        rf"(?:the\s+\d{{1,2}}(?:st|nd|rd|th)\s+day\s+of\s+(?:{_MONTHS})\.?,?\s+\d{{4}})",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


class DurationExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "duration"

    @property
    def folio_label(self) -> str:
        return "Duration"

    @property
    def confidence(self) -> float:
        return 0.90

    _PATTERN = re.compile(
        rf"(?:{_DIGITS}|{_WORDS})"
        r"(?:\s*\(\d+\))?"  # optional "(6)" clarifier
        r"\s+(?:(?:business|calendar|working|court)\s+)?"
        r"(?:second|minute|hour|day|week|month|year|decade)s?\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


class PercentageExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "percentage"

    @property
    def folio_label(self) -> str:
        return "Percentage"

    @property
    def confidence(self) -> float:
        return 0.93

    _PATTERN = re.compile(
        rf"{_DIGITS}\s*(?:%|per\s?cent\b|basis\s+points?\b)|"
        rf"{_WORDS}(?:\s*\(\d+(?:\.\d+)?\))?\s+(?:per\s?cent|basis\s+points?)\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


# A proper name's words, case-sensitive even inside an IGNORECASE pattern:
# "Hennepin County", "the Northern District of California", "St. Louis County".
# Only a linking word lets the name run onto the next line, so a caption's next
# line (a party, a docket number) stays out.
_NAME_WORD = r"(?:(?:St|Ste|Mt|Ft)\.[^\S\n]*)?[A-Z][\w'’-]*"
_PLACE_NAME = (
    r"(?-i:(?:the\s+)?(?:(?:state|county|city|town|commonwealth)\s+of\s+(?:the\s+)?)?"
    rf"{_NAME_WORD}"
    rf"(?:(?:\s+(?:of|for)\s+(?:the\s+)?|[^\S\n]+){_NAME_WORD})*)"
)
# States with more than one federal district, as reporters abbreviate them.
_DISTRICT_STATE = (
    r"(?:Ala|Ark|Cal|Fla|Ga|Ill|Ind|Iowa|Ky|La(?=\.)|Mich|Miss|Mo|N\.\s?C|N\.\s?Y|"
    r"Ohio|Okla|Pa|Tenn|Tex|Va|W\.\s?Va|Wash|Wis)(?:\.|\b)"
)


class CourtExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "court"

    @property
    def folio_label(self) -> str:
        return "Court"

    @property
    def confidence(self) -> float:
        return 0.91

    _PATTERN = re.compile(
        rf"(?:Supreme Court of {_PLACE_NAME})|"
        r"(?:United States (?:District|Circuit|Bankruptcy|Tax) Court)|"
        r"(?:(?:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|"
        r"Eleventh|D\.?C\.?) Circuit)|"
        rf"(?-i:\b[SNWCEM]\.\s?D\.\s*{_DISTRICT_STATE})|"  # S.D.N.Y., N.D. Cal.
        r"(?:Court of (?:Appeals?|Common Pleas|Claims|Chancery)"
        rf"(?:\s+(?:for|of)\s+{_PLACE_NAME})?)|"
        r"(?:(?:Superior|District|Circuit|Appellate|Family|Probate|Surrogate(?:'s)?|"
        rf"Municipal|Juvenile|Small Claims) Court(?:\s+(?:of|for)\s+{_PLACE_NAME})?)",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


class DefinitionExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "definition"

    @property
    def folio_label(self) -> str:
        return "Definition"

    @property
    def confidence(self) -> float:
        return 0.88

    _PATTERN = re.compile(
        r"""(?:[""\u201c])([A-Z][\w\s&/.,'’()-]{0,60}?)(?:[""\u201d])\s+"""
        r"(?:means?|shall mean|is defined as|refers to|shall refer to|"
        r"(?:has|shall\s+have) the meaning|hereby defined as)\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            full_match = m.group()
            defined_term = m.group(1).strip(", \n") if m.group(1) else full_match.strip()
            results.append(
                self._make_individual(
                    text,
                    full_match.strip(),
                    m.start(),
                    m.end(),
                    name=defined_term,
                )
            )
        return results


class ConditionExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "condition"

    @property
    def folio_label(self) -> str:
        return "Condition"

    @property
    def confidence(self) -> float:
        return 0.85

    _PATTERN = re.compile(
        r"\b(?:if|unless|provided\s+that|subject\s+to|"
        r"on\s+(?:the\s+)?condition\s+that|in\s+the\s+event\s+(?:that)?|"
        r"notwithstanding|except\s+(?:that|where|when|as)|"
        r"contingent\s+upon)\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


class ConstraintExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "constraint"

    @property
    def folio_label(self) -> str:
        return "Constraint"

    @property
    def confidence(self) -> float:
        return 0.85

    _PATTERN = re.compile(
        r"\b(?:no\s+more\s+than|no\s+less\s+than|no\s+fewer\s+than|"
        r"at\s+least|at\s+most|not\s+to\s+exceed|"
        r"(?:shall|must|will)\s+not\s+exceed|"
        rf"up\s+to(?:\s+and\s+including)?(?=\s+(?:[$€£¥₹]?\s*\d|{_NUMBER_WORD}))|"
        r"a\s+maximum\s+of|a\s+minimum\s+of|"
        r"not\s+(?:more|less|fewer)\s+than)\b",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


_STATE_NAMES = "|".join(
    name.replace(" ", r"\s+")
    for name in (
        "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
        "District of Columbia", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas",
        "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi",
        "Missouri", "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York",
        "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Puerto Rico",
        "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
        "Washington", "West Virginia", "Wisconsin", "Wyoming",
    )
)


class AddressExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "address"

    @property
    def folio_label(self) -> str:
        return "Address"

    @property
    def confidence(self) -> float:
        return 0.87

    _PATTERN = re.compile(
        # Not the end of a longer number, as in "2.1" or "1,200", nor an amount.
        r"(?<![\w$])(?<!\d[.,])\d{1,5}\s+[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*"
        r"\s+(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|"
        r"Lane|Ln|Way|Court|Ct|Place|Pl|Circle|Cir|Terrace|Ter|Pike|Highway|Hwy|"
        r"Parkway|Pkwy|Plaza|Mall|Trail|Square(?!\s+(?:Feet|Foot|Miles?|Yards?|Met(?:er|re)s?)\b))\b"
        r"\.?"
        r"(?:,?\s+(?:Suite|Ste|Apt|Unit|Floor|Fl|Room|Rm)\.?\s*\d+)?"
        r"(?:,?\s+[A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)*)?"
        rf"(?:,?\s+(?:[A-Z]{{2}}\b|(?:{_STATE_NAMES})\b))?"
        r"(?:\s+\d{5}(?:-\d{4})?)?",
        re.MULTILINE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            if len(matched) < 10:
                continue
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


class TrademarkExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "trademark"

    @property
    def folio_label(self) -> str:
        return "Trademark"

    @property
    def confidence(self) -> float:
        return 0.93

    # The words before a mark, matched on reversed text. A forward pattern
    # (words, then the mark) retries from every word of a run that has no mark,
    # which is quadratic in the run's length.
    _MARK = re.compile(r"[®™℠]")
    # A name can join its parts (Coca-Cola, AT&T, L'Oréal, Johnson & Johnson)
    # and end in "!" or "+" (Yahoo!, Disney+). \w leaves out combining accents.
    _WORD = r"[\w\u0300-\u036f]+(?:[-\u2010\u2011'’&][\w\u0300-\u036f]+)*"
    _WORDS_REVERSED = re.compile(rf"(?:[!+]|\s*){_WORD}(?:\s+(?:&\s+)?{_WORD})*")

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for previous_end, paragraph_end in _paragraphs(text):
            for mark in self._MARK.finditer(text, previous_end, paragraph_end):
                words = self._WORDS_REVERSED.match(text[previous_end:mark.start()][::-1])
                previous_end = mark.end()
                if words:
                    start = mark.start() - words.end()
                    results.append(
                        self._make_individual(text, text[start:mark.end()], start, mark.end())
                    )
        return results


class CopyrightExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "copyright"

    @property
    def folio_label(self) -> str:
        return "Copyright"

    @property
    def confidence(self) -> float:
        return 0.93

    _WORD = r"(?!All\s+[Rr]ights)[A-Z][\w&'’-]*"
    _SPACE = r"[^\S\n]+"
    _BREAK = r"[^\S\n]*\n[^\S\n]*"
    _JOIN = r"(?:of|and|the|for|&)"
    _PATTERN = re.compile(
        r"(?:©|Copyright\s*(?:\(c\)|©)?)\s*\d{4}(?:\s*[-–]\s*\d{4})?"
        # The owner: capitalized words, ending at a sentence's or line's end.
        rf"(?:\s+(?-i:(?:by\s+)?(?:the\s+)?[a-z]?{_WORD}"
        rf"(?:(?:\.?,?{_SPACE}(?:(?:Inc|LLC|LLP|LP|Ltd|Corp|Co|Company)\b)"
        # "Smith, Jones & Co.": a comma continues a name only on the way to an "&".
        r"|,[^\S\n]+(?=(?:[A-Z][\w'’-]*,?[^\S\n]+){1,6}&)[A-Z][\w'’-]*"
        r"|(?<=\b[A-Z])\.[^\S\n]*[A-Z][\w'’-]*"
        rf"|{_SPACE}(?:{_JOIN}{_SPACE})*{_WORD}"
        # The next line is often a heading, so the name goes on there only with a
        # sign that it does: a joining word at the break, a company's suffix that
        # starts the line, or "All rights reserved" after the name.
        rf"|(?:{_SPACE}|{_BREAK})(?:{_JOIN}(?:{_SPACE}|{_BREAK}))+{_WORD}"
        rf"|,?{_BREAK}(?:Inc|LLC|LLP|LP|Ltd|Limited|Corp|Corporation|Co|Company)\b"
        r"(?=[^\S\n]*(?:[.,]|$|\n|All\s+[Rr]ights))"
        rf"|{_BREAK}(?=(?:{_WORD}{_SPACE}){{0,4}}{_WORD}[.,]?{_SPACE}All\s+[Rr]ights){_WORD})"
        r")*(?:(?<=Inc)\.|(?<=Ltd)\.|(?<=Corp)\.|(?<=Co)\.)?))?",
        re.IGNORECASE,
    )

    def extract_sync(self, text: str) -> list[Individual]:
        results: list[Individual] = []
        for m in _matches(self._PATTERN, text):
            matched = m.group().strip()
            results.append(self._make_individual(text, matched, m.start(), m.end()))
        return results


# Latin legal phrases and legal terms that spaCy commonly misclassifies as
# named entities (PERSON, ORG, GPE).  Checked case-insensitively.
_SPACY_NER_STOP_PHRASES: set[str] = {
    # Latin standards of review / procedural terms
    "de novo",
    "de facto",
    "de jure",
    "de minimis",
    "ex parte",
    "ex rel",
    "habeas corpus",
    "in camera",
    "in forma pauperis",
    "in limine",
    "in personam",
    "in re",
    "in rem",
    "inter alia",
    "mens rea",
    "nolo contendere",
    "nunc pro tunc",
    "per curiam",
    "per se",
    "prima facie",
    "pro bono",
    "pro hac vice",
    "pro se",
    "pro tem",
    "pro tempore",
    "quantum meruit",
    "quasi",
    "res judicata",
    "stare decisis",
    "sua sponte",
    "sub judice",
    "sui generis",
    "voir dire",
    # Common legal role words spaCy may confuse
    "appellant",
    "appellee",
    "petitioner",
    "respondent",
    "plaintiff",
    "defendant",
    "amicus curiae",
    "amici curiae",
}


# Organizational suffixes — when spaCy misclassifies a company/firm as PERSON,
# the presence of one of these suffixes overrides the label to Organization.
_ORG_SUFFIX_RE = re.compile(
    r"\b(?:LLP|LLC|L\.L\.P\.|L\.L\.C\.|Inc|Corp|Corporation|Ltd|Limited|"
    r"P\.?C\.?|P\.?A\.?|P\.?L\.?L\.?C\.?|L\.?P\.?|LTD|PLC|GmbH|AG|S\.?A\.?|"
    r"Co\.|& Co|Associates|Partners|Group|Holdings|Foundation|"
    r"International|Bancorp|Bank|Trust)\b",
    re.IGNORECASE,
)


class SpaCyPersonExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "person"

    @property
    def folio_label(self) -> str:
        return "Person"

    @property
    def source(self) -> str:
        return "spacy_ner"

    @property
    def confidence(self) -> float:
        return 0.80

    def extract_sync(self, text: str) -> list[Individual]:
        ents = _spacy_entities(text)
        if ents is None:
            return []
        results: list[Individual] = []
        for ent_text, start, end, label in ents:
            if label == "PERSON":
                if ent_text.lower().strip() in _SPACY_NER_STOP_PHRASES:
                    continue
                # Reclassify as Organization if text contains an org suffix
                if _ORG_SUFFIX_RE.search(ent_text):
                    results.append(
                        self._make_individual(
                            text, ent_text, start, end,
                            folio_label="Organization",
                        )
                    )
                    continue
                results.append(
                    self._make_individual(text, ent_text, start, end)
                )
        return results


class SpaCyOrgExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "organization"

    @property
    def folio_label(self) -> str:
        return "Organization"

    @property
    def source(self) -> str:
        return "spacy_ner"

    @property
    def confidence(self) -> float:
        return 0.78

    def extract_sync(self, text: str) -> list[Individual]:
        ents = _spacy_entities(text)
        if ents is None:
            return []
        results: list[Individual] = []
        for ent_text, start, end, label in ents:
            if label == "ORG":
                if ent_text.lower().strip() in _SPACY_NER_STOP_PHRASES:
                    continue
                results.append(
                    self._make_individual(text, ent_text, start, end)
                )
        return results


class SpaCyLocationExtractor(EntityExtractor):
    @property
    def name(self) -> str:
        return "location"

    @property
    def folio_label(self) -> str:
        return "Location"

    @property
    def source(self) -> str:
        return "spacy_ner"

    @property
    def confidence(self) -> float:
        return 0.78

    def extract_sync(self, text: str) -> list[Individual]:
        ents = _spacy_entities(text)
        if ents is None:
            return []
        results: list[Individual] = []
        for ent_text, start, end, label in ents:
            if label in ("GPE", "LOC"):
                if ent_text.lower().strip() in _SPACY_NER_STOP_PHRASES:
                    continue
                results.append(
                    self._make_individual(text, ent_text, start, end)
                )
        return results


# ── spaCy singleton ────────────────────────────────────────────────────

def _get_spacy_nlp():
    """Get the shared spaCy model singleton."""
    try:
        from app.services.nlp.spacy_singleton import get_spacy_nlp
        return get_spacy_nlp()
    except Exception:
        logger.warning("spaCy model not available — NER extractors disabled")
        return None


# The three NER extractors run back to back on the same text; parse it once
# and share the (small) entity tuples instead of three full spaCy passes.
_ents_lock = threading.Lock()
_ents_cache: tuple[str, list[tuple[str, int, int, str]]] | None = None


_NEXT_QUOTED_LINE = re.compile(r"\s*\n[ \t]*>[>\s]*\Z")


def _without_headings(text: str, ents: list[tuple[str, int, int, str]]) -> list[tuple[str, int, int, str]]:
    headings = Headings(text, _ORG_SUFFIX_RE.search)
    kept = []
    for name, start, end, label in ents:
        if label in ("PERSON", "ORG", "GPE", "LOC"):
            place = headings.trim(start, end, label)
            if place is None:
                continue
            if place != (start, end):
                start, end = place
                name = text[start:end]
        kept.append((name, start, end, label))
    return kept


def _spacy_entities(text: str) -> list[tuple[str, int, int, str]] | None:
    """Return ``(text, start, end, label)`` for every spaCy entity in *text*.

    Long texts are parsed in chunks (spaCy's max_length guard) with offsets
    mapped back to *text*. Returns None when the spaCy model is unavailable.
    """
    global _ents_cache
    with _ents_lock:
        cached = _ents_cache
    if cached is not None and cached[0] == text:
        return cached[1]
    nlp = _get_spacy_nlp()
    if nlp is None:
        return None
    from app.services.dependency.parser import iter_spacy_chunks

    ents: list[tuple[str, int, int, str]] = []
    for offset, chunk in iter_spacy_chunks(text):
        doc = nlp(chunk)
        for ent in doc.ents:
            # An email's signature line runs into the ">" that begins the next one.
            name = _NEXT_QUOTED_LINE.sub("", ent.text)
            if name:
                start = ent.start_char + offset
                ents.append((name, start, start + len(name), ent.label_))
    ents = _without_headings(text, ents)
    with _ents_lock:
        _ents_cache = (text, ents)
    return ents


# ── Registry of all extractors ─────────────────────────────────────────

ALL_EXTRACTORS: list[EntityExtractor] = [
    MonetaryAmountExtractor(),
    DateExtractor(),
    DurationExtractor(),
    PercentageExtractor(),
    CourtExtractor(),
    DefinitionExtractor(),
    ConditionExtractor(),
    ConstraintExtractor(),
    AddressExtractor(),
    TrademarkExtractor(),
    CopyrightExtractor(),
    SpaCyPersonExtractor(),
    SpaCyOrgExtractor(),
    SpaCyLocationExtractor(),
]


class EntityExtractorRunner:
    """Runs all entity extractors on text."""

    def __init__(self, extractors: list[EntityExtractor] | None = None) -> None:
        self.extractors = extractors or ALL_EXTRACTORS

    async def extract(self, text: str) -> list[Individual]:
        """Run all extractors in executor (they're sync)."""
        loop = asyncio.get_event_loop()
        all_individuals: list[Individual] = []
        for extractor in self.extractors:
            try:
                individuals = await loop.run_in_executor(
                    None, partial(extractor.extract_sync, text)
                )
                all_individuals.extend(individuals)
            except Exception:
                logger.warning("Extractor %s failed", extractor.name, exc_info=True)
        logger.info(
            "Entity extractors found %d individuals across %d extractors",
            len(all_individuals),
            len(self.extractors),
        )
        return all_individuals
