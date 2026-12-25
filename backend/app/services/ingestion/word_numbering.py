"""The numbers that Word prints before headings and list items.

A paragraph stores only a link to its list, so "Section 2.1" is nowhere in the
document's text. The numbers are counted here as Word counts them.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import NamedTuple

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_LEVELS = 9
_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORDINALS = {
    "one": "first", "two": "second", "three": "third", "five": "fifth",
    "eight": "eighth", "nine": "ninth", "twelve": "twelfth",
}
_ROMAN = (
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
    (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
)


def _roman(number: int) -> str:
    if not 0 < number < 4000:
        return str(number)
    text = ""
    for value, letters in _ROMAN:
        text += letters * (number // value)
        number %= value
    return text


def _letter(number: int) -> str:
    """a to z, then aa, bb, and so on."""
    if not 0 < number <= 26 * 30:
        return str(number)
    return chr(ord("a") + (number - 1) % 26) * ((number - 1) // 26 + 1)


def _suffixed(number: int) -> str:
    teen = number % 100 in (11, 12, 13)
    return f"{number}{'th' if teen else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')}"


def _words(number: int) -> str:
    if not 0 <= number < 1000:
        return str(number)
    if number >= 100:
        rest = f" {_words(number % 100)}" if number % 100 else ""
        return f"{_ONES[number // 100]} hundred{rest}"
    if number >= 20:
        return _TENS[number // 10] + (f"-{_ONES[number % 10]}" if number % 10 else "")
    return _ONES[number]


def _ordinal_words(number: int) -> str:
    words = _words(number)
    if words.isdigit() or number < 0:
        return _suffixed(number)
    start, last = re.fullmatch(r"(.*?)([a-z]+)", words).groups()
    if last.endswith("y"):
        return f"{start}{last[:-1]}ieth"
    return start + _ORDINALS.get(last, f"{last}th")


_FORMATS: dict[str, Callable[[int], str]] = {
    "none": lambda number: "",
    "bullet": lambda number: "",
    "lowerRoman": _roman,
    "upperRoman": lambda number: _roman(number).upper(),
    "lowerLetter": _letter,
    "upperLetter": lambda number: _letter(number).upper(),
    "decimalZero": lambda number: f"{number:02d}",
    "ordinal": _suffixed,
    "cardinalText": lambda number: _words(number).capitalize(),
    "ordinalText": lambda number: _ordinal_words(number).capitalize(),
}


def _value(element, name: str) -> str | None:
    child = None if element is None else element.find(_W + name)
    return None if child is None else child.get(_W + "val")


def _number(text: str | None, default: int | None = None) -> int | None:
    try:
        number = default if text is None else int(text)
    except ValueError:
        return default
    # Word stores 32-bit numbers. A longer one comes from a damaged file.
    return number if number is None or abs(number) < 2**31 else default


class _Level(NamedTuple):
    start: int
    format: str
    text: str
    restart: int | None  # The level whose number restarts this one; 0 means none.
    legal: bool  # Prints every number in digits, so "II" reads "2.1" one level below.
    style: str | None

    @classmethod
    def read(cls, element) -> _Level:
        legal = element.find(_W + "isLgl")
        return cls(
            start=_number(_value(element, "start"), 0),
            format=_value(element, "numFmt") or "decimal",
            text=(_value(element, "lvlText") or "")[:255],  # A damaged file could repeat a huge one.
            restart=_number(_value(element, "lvlRestart")),
            legal=legal is not None and legal.get(_W + "val", "1") not in ("0", "false", "off"),
            style=_value(element, "pStyle"),
        )


class _List(NamedTuple):
    counter: str  # Lists made from one definition share its count.
    levels: dict[int | None, _Level]
    restarts: dict[int, int]  # The levels that this list starts afresh, and at which number.

    def start(self, level: int) -> int:
        return self.restarts.get(level, self.levels[level].start)


class _StyleLink(NamedTuple):
    list_id: str | None
    level: int | None
    fixed: bool  # The list itself names the style that uses this level.


class WordNumbering:
    """Counts a document's numbered paragraphs, which must arrive in order."""

    def __init__(self, root, style_chain: Callable[[str | None], Iterable], default_style: str | None):
        self._style_chain = style_chain
        self._default_style = default_style
        self._lists: dict[str, _List] = {}
        self._style_links: dict[str | None, _StyleLink] = {}
        self._counts: dict[str, list[int | None]] = {}
        self._started: set[tuple[str, int]] = set()
        if root is not None:
            self._read(root)

    def _read(self, root) -> None:
        definitions = {item.get(_W + "abstractNumId"): item for item in root.findall(_W + "abstractNum")}
        linked = {_value(item, "styleLink"): key for key, item in definitions.items()}
        for item in root.findall(_W + "num"):
            key = _value(item, "abstractNumId")
            if key not in definitions:
                continue
            # A definition can point to a list style, whose own definition holds the levels.
            link = _value(definitions[key], "numStyleLink")
            key = linked.get(link, key) if link else key
            levels = {_number(level.get(_W + "ilvl")): _Level.read(level)
                      for level in definitions[key].findall(_W + "lvl")}
            restarts = {}
            for override in item.findall(_W + "lvlOverride"):
                index = _number(override.get(_W + "ilvl"))
                if index is None:
                    continue
                level = override.find(_W + "lvl")
                if level is not None:
                    levels[index] = _Level.read(level)
                start = _number(_value(override, "startOverride"))
                if start is not None:
                    restarts[index] = start
            self._lists[item.get(_W + "numId")] = _List(key, levels, restarts)

    def _from_style(self, style_id: str | None) -> tuple[str | None, int | None]:
        """The list and level that a paragraph style asks for."""
        known = self._style_links
        if style_id not in known:
            found = _StyleLink(None, None, False)
            passed = []
            for style in self._style_chain(style_id):
                own = style.get(_W + "styleId")
                if own in known:
                    found = known[own]
                    break
                properties = style.find(f"{_W}pPr/{_W}numPr")
                list_id = _value(properties, "numId")
                level = _number(_value(properties, "ilvl"))
                if list_id is not None:
                    # A level can name the style that uses it, and then that level counts.
                    levels = self._lists[list_id].levels if list_id in self._lists else {}
                    named = next((index for index, item in levels.items() if item.style == own), None)
                    found = _StyleLink(list_id, level if named is None else named, named is not None)
                    known[own] = found
                    break
                passed.append((own, level))
            for own, level in reversed(passed):  # Each style adds its own level to what it inherits.
                if level is not None and not found.fixed:
                    found = found._replace(level=level)
                known[own] = found
            known.setdefault(style_id, found)
        return known[style_id][:2]

    def next_number(self, para) -> str:
        """Count *para*, and return the number that Word prints before it, or ""."""
        if not self._lists:
            return ""
        properties = para.find(_W + "pPr")
        list_id, level = self._from_style(_value(properties, "pStyle") or self._default_style)
        own = None if properties is None else properties.find(_W + "numPr")
        if own is not None:
            own_list = _value(own, "numId")
            level = _number(_value(own, "ilvl"), level if own_list is None else 0)
            list_id = list_id if own_list is None else own_list
        level = level or 0
        found = self._lists.get(list_id)
        if found is None or level not in found.levels or not 0 <= level < _LEVELS:
            return ""  # List 0 switches a style's number off.

        counts = self._counts.setdefault(found.counter, [None] * _LEVELS)
        if (list_id, level) not in self._started:  # A list can begin below its first level.
            self._started.add((list_id, level))
            if level in found.restarts:
                counts[level] = None
        if counts[level] is None:
            counts[level] = found.start(level)
        else:
            counts[level] += 1
        for above in range(level):  # A skipped level counts as used.
            if counts[above] is None and above in found.levels:
                counts[above] = found.start(above)
        for below in range(level + 1, _LEVELS):
            restart = found.levels[below].restart if below in found.levels else None
            if restart is None or restart > level:
                counts[below] = None
        return self._print(found, level, counts)

    def _print(self, found: _List, level: int, counts: list[int | None]) -> str:
        own = found.levels[level]
        if own.format == "bullet":
            return ""

        def show(match: re.Match[str]) -> str:
            index = int(match[1]) - 1
            item = found.levels.get(index)
            if item is None or index > level:
                return ""
            style = "decimal" if own.legal and item.format not in ("none", "bullet") else item.format
            return _FORMATS.get(style, str)(counts[index])

        return re.sub(r"%([1-9])", show, own.text).strip()
