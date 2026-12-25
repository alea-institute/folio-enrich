"""Whole-word phrase containment."""

from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=4096)
def _whole_phrase(phrase: str) -> re.Pattern[str]:
    before = r"(?<!\w)(?<!\d[.,])" if re.match(r"\w", phrase) else ""
    after = r"(?!\w)(?![.,]\d)" if re.search(r"\w$", phrase) else ""
    return re.compile(before + re.escape(phrase) + after)


def contains_phrase(text: str, phrase: str) -> bool:
    """True if *phrase* occurs in *text* as whole words.

    "if" does not occur in "plaintiff", nor "$5" in "$5,000". Both arguments
    must already share one letter case.
    """
    return bool(phrase) and phrase in text and bool(_whole_phrase(phrase).search(text))
