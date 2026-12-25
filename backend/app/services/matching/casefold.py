"""Case-insensitive matching that keeps document offsets valid."""

from __future__ import annotations


def lower_same_length(text: str) -> str:
    """Lowercase *text* without moving any character.

    ``"İ".lower()`` (U+0130) is the one lowercase mapping that yields two code
    points, so every offset found in ``text.lower()`` past an ``İ`` points one
    character too far into the original. Fold it to a plain ``i`` instead.
    """
    return text.replace("İ", "i").lower()
