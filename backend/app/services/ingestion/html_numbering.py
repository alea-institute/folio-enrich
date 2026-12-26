"""The numbers that a web page's style sheet writes before its paragraphs.

Google Docs exports "2.1" as a CSS counter, and many contract pages number their
sections that way. The number is in the file, but not in its text.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from bs4.element import CData, NavigableString, Tag

_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)", re.DOTALL)
_STRING = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
_MARK = re.compile(rf"\\.|{_STRING}|[{{}};]")  # An escape and a string are taken whole, so what they hold ends nothing.
_COMPOUND = re.compile(r"([a-zA-Z][\w-]*|\*)?((?:[.#][\w-]+)*)")
_CONTENT = re.compile(
    rf"({_STRING})|(counters?)\(\s*([\w-]+)\s*(?:,\s*({_STRING})\s*)?(?:,\s*([\w-]+)\s*)?\)", re.IGNORECASE)
_ESCAPE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})\s?|(.))")
_COUNTER_CHANGE = re.compile(r"([a-zA-Z_-][\w-]*)(?:\s+(-?\d{1,9}))?(?=\s|$)")
_WANTED = {"counter-reset", "counter-set", "counter-increment", "content", "list-style", "list-style-type", "display"}
_COUNTER_CHANGES = ("counter-reset", "counter-increment", "counter-set")
# No page numbers its paragraphs this deep, and a hostile one must not take long.
_DEEPEST = 50
_MOST_COUNTERS = 20  # Google Docs uses nine in one value, one for each level.
_LONGEST_VALUE = 1000
_LONGEST_NUMBER = 100
_MOST_CHECKS = 2_000_000  # Rules tried on tags, over a whole page.
_BEFORE = 0  # Stands for the text before a tag, which is no tag and has no id.

Style = dict[str, str]


@dataclass
class _Rule:
    parts: list[tuple[str, str, frozenset[str], frozenset[str]]]  # combinator, tag, ids, classes; the last part first
    declarations: Style
    before: bool

    @property
    def weight(self) -> tuple[int, int, int]:
        return (
            sum(len(part[2]) for part in self.parts), sum(len(part[3]) for part in self.parts),
            sum(bool(part[1]) for part in self.parts) + self.before,
        )

    @property
    def key(self) -> str:
        """The rarest name that a fitting tag must have, so that few rules are tried on each tag."""
        _, name, ids, classes = self.parts[0]
        if ids or classes:
            return f"#{min(ids)}" if ids else f".{min(classes)}"
        # Google Docs gives each list its own class, and one rule for the items right inside it.
        if len(self.parts) > 1 and self.parts[1][0] == ">" and self.parts[1][3]:
            return f".{min(self.parts[1][3])}>{name or '*'}"
        return name or "*"

    def fits(self, tag: Tag, sheet: StyleSheet) -> bool:
        holder: Tag | None = tag
        sheet.checks += 1
        for index, (combinator, *part) in enumerate(self.parts):
            if index:
                holder = holder.parent
                if combinator == " ":
                    for _ in range(_DEEPEST):
                        sheet.checks += 1
                        if holder is None or _is_match(holder, *part):
                            break
                        holder = holder.parent
            if holder is None or not _is_match(holder, *part):
                return False
        return True


@dataclass
class StyleSheet:
    """The rules of a page that bear on its numbers."""

    rules: dict[str, list[tuple[tuple, _Rule]]] = field(default_factory=lambda: defaultdict(list))
    counts: bool = False  # Whether the page writes counters that this module can follow.
    seen: dict[tuple, tuple[Style, Style]] = field(default_factory=dict)
    checks: int = 0

    def styles(self, tag: Tag) -> tuple[Style, Style]:
        """What the sheet says about *tag*, and about the text it puts before it."""
        if not self.rules or self.checks > _MOST_CHECKS:
            return {}, {}
        classes = _classes(tag)
        kind = (id(tag.parent), tag.name, tag.get("id"), *classes)  # Alike siblings look alike.
        if kind in self.seen:
            return self.seen[kind]
        keys = [tag.name, "*", *(f".{name}" for name in set(classes)), f"#{tag.get('id')}"]
        if tag.parent is not None:
            keys += [f".{name}>{key}" for name in set(_classes(tag.parent)) for key in keys[:2]]
        found = sorted(
            ((rank, rule) for key in keys for rank, rule in self.rules.get(key, ()) if rule.fits(tag, self)),
            key=lambda pair: pair[0],
        )
        own: Style = {}
        before: Style = {}
        for _, rule in found:
            (before if rule.before else own).update(rule.declarations)
        self.seen[kind] = own, before
        return own, before


def read_style_sheet(css: str) -> StyleSheet:
    sheet = StyleSheet()
    if not re.search(r"counter|list-style|display", css, re.IGNORECASE):
        return sheet
    unknown = False
    order = 0
    for selectors, body in _blocks(_COMMENT.sub(" ", css)):
        declarations = parse_declarations(body)
        if not declarations:
            continue
        counts = any("counter" in f"{name}{value}" for name, value in declarations.items())
        if counts and any(
            len(value) > _LONGEST_VALUE or len(_read_value(name, value)) > _MOST_COUNTERS
            for name, value in declarations.items()
        ):
            unknown = True
            continue
        for selector in _split_outside_strings(selectors):
            rule = _read_selector(selector, declarations)
            if rule is None:
                unknown = unknown or counts
                continue
            sheet.rules[rule.key].append(((*rule.weight, order), rule))
            order += 1
            sheet.counts = sheet.counts or (rule.before and "counter" in declarations.get("content", ""))
    # One rule left out can make every later number wrong, and a wrong number is worse than none.
    sheet.counts = sheet.counts and not unknown
    return sheet


def parse_declarations(body: str) -> Style:
    """The properties in *body* that bear on numbers. The last of each name wins."""
    style: Style = {}
    start = 0
    for end in [*(mark.start() for mark in _MARK.finditer(body) if mark[0] == ";"), len(body)]:
        name, _, value = body[start:end].partition(":")
        if (name := name.strip().lower()) in _WANTED:
            style[name] = value.replace("!important", "").strip()
        start = end + 1
    return style


def _read_value(name: str, value: str) -> list[tuple[str, ...]]:
    """The counters that a property names, and the texts between them."""
    if len(value) > _LONGEST_VALUE:
        return []
    if name in _COUNTER_CHANGES:
        return _COUNTER_CHANGE.findall(value)
    return _CONTENT.findall(value) if name == "content" else []


def write_counters(root: Tag, sheet: StyleSheet) -> set[int]:
    """Write the sheet's numbers into the text of *root*. Return the ids of the tags that got one."""
    counters: dict[str, list[list]] = defaultdict(list)  # name: [value, the parent of the tag that began it]
    opened: dict[int, list[str]] = defaultdict(list)
    numbered: set[int] = set()
    waiting: list[tuple[Tag, str]] = []  # Numbers whose text has not come yet.
    writes: list[tuple[NavigableString, str]] = []
    values: dict[tuple[str, str], list[tuple[str, ...]]] = {}  # Many tags share a rule, so each value is read once.

    def read(style: Style, name: str) -> list[tuple[str, ...]]:
        key = (name, style.get(name, ""))
        if key not in values:
            values[key] = _read_value(*key)
        return values[key]

    def change(style: Style, own: int, parent: int) -> None:
        """Follow what *style* does to the counters.

        A new counter reaches the later siblings too, unless their parent has one of that name.
        """
        for kind in _COUNTER_CHANGES:
            for name, number in read(style, kind):
                if name == "none":
                    continue
                stack = counters[name]
                value = int(number) if number else int(kind == "counter-increment")
                if kind == "counter-reset" or not stack:
                    if not stack or stack[-1][1] != parent:
                        opened[own if stack else parent].append(name)
                        stack.append([0, parent])
                    stack[-1][0] = value
                elif kind == "counter-increment":
                    stack[-1][0] += value
                else:
                    stack[-1][0] = value

    nodes: list[tuple[object, bool]] = [(root, False)]
    while nodes:
        node, is_end = nodes.pop()
        if is_end:
            for name in opened.pop(id(node), ()):
                counters[name].pop()
            if waiting and waiting[-1][0] is node:
                waiting.pop()
            continue
        if not isinstance(node, Tag):
            if waiting and type(node) in (NavigableString, CData) and node.strip():
                writes.append((node, " ".join(number for _, number in waiting)))
                waiting.clear()
            continue
        own, before = sheet.styles(node)
        own = own | parse_declarations(node.get("style") or "")
        if own.get("display", "").lower() == "none":  # What a page hides, it does not count.
            continue
        change(own, id(node), id(node.parent))
        content = before.get("content", "none")
        if content.lower() not in ("none", "normal") and before.get("display", "").lower() != "none":
            # Text such as "*" counts too, though only a number is written here.
            change(before, _BEFORE, id(node))
            number = _content(read(before, "content"), counters) if "counter" in content else ""
            for name in opened.pop(_BEFORE, ()):
                counters[name].pop()
            if number.strip():
                waiting.append((node, number.strip()))
                numbered.add(id(node))
        nodes.append((node, True))
        nodes.extend((child, False) for child in reversed(node.contents))
    if sheet.checks > _MOST_CHECKS:  # The later tags went without their rules.
        return set()
    for text, number in writes:
        text.replace_with(NavigableString(f"{number} {text.lstrip()}"))
    return numbered


def number_in_style(count: int, style: str) -> str | None:
    """*count* as CSS writes it. None for a style that this module does not know."""
    if style in ("disc", "circle", "square", "none"):
        return ""
    if style in ("decimal", "") or style in _LETTERS | _ROMANS and count < 1:
        return str(count)
    if style == "decimal-leading-zero":
        return f"{count:02d}"
    if style in _LETTERS and count <= 26 * 27:
        high, low = divmod(count - 1, 26)
        text = (chr(96 + high) if high else "") + chr(97 + low)
    elif style in _ROMANS and count < 4000:
        text = ""
        for value, digits in _ROMAN:
            text += digits * (count // value)
            count %= value
    elif style in _LETTERS | _ROMANS:
        return str(count)
    else:
        return None
    return text.upper() if style.startswith("upper") else text


_LETTERS = {"lower-alpha", "lower-latin", "upper-alpha", "upper-latin"}
_ROMANS = {"lower-roman", "upper-roman"}
_ROMAN = (
    (1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
    (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"),
)


def _content(value: list[tuple[str, ...]], counters: dict[str, list[list]]) -> str:
    parts: list[str] = []
    for text, function, name, separator, style in value:
        if text:
            parts.append(_unquote(text))
            continue
        stack = counters.get(name) or [[0, None]]
        if len(stack) > _DEEPEST:
            return ""
        if function.lower() == "counter":
            stack = stack[-1:]
        numbers = [number_in_style(count, (style or "decimal").lower()) for count, _ in stack]
        if None in numbers:
            return ""
        parts.append(_unquote(separator).join(numbers))
    number = "".join(parts)
    return number if len(number) <= _LONGEST_NUMBER else ""


def _unquote(text: str) -> str:
    def plain(match: re.Match[str]) -> str:
        code = int(match[1], 16) if match[1] else 0
        return match[2] or "" if not match[1] else chr(code) if 0 < code < 0xD800 or 0xDFFF < code < 0x110000 else ""

    return _ESCAPE.sub(plain, text[1:-1])


def _blocks(css: str):
    """Each rule's selectors and body. Rules for the screen count, and those for print do not."""
    start = place = 0
    printing: list[bool] = []
    at_rule = re.compile(r"\s*@")
    head_seen = -1  # Where the last ";" outside a rule looked for "@import …;". Once is enough for each start.
    for match in _MARK.finditer(css):
        mark = match[0]
        if mark == ";" and not place:
            if start != head_seen and at_rule.match(css, start):
                start = match.end()
            head_seen = start
        elif mark == "{":
            head = css[start:match.start()].strip()
            if head[:1] == "@":
                printing.append(not re.match(r"@(?:media|supports|layer)\b(?!\s*print\b)", head, re.IGNORECASE))
                start = match.end()
            else:
                place = match.end()
        elif mark == "}":
            if place:
                if not any(printing):
                    yield css[start:place - 1].strip(), css[place:match.start()]
                place = 0
            elif printing:
                printing.pop()
            start = match.end()


def _split_outside_strings(selectors: str) -> list[str]:
    return [selector.strip() for selector in selectors.split(",")]


def _read_selector(selector: str, declarations: Style) -> _Rule | None:
    before = re.search(r"::?before$", selector, re.IGNORECASE)
    selector = selector[:before.start()] if before else selector
    parts = []
    combinator = " "
    for word in selector.replace(">", " > ").split():
        if word == ">":
            combinator = ">"
            continue
        match = _COMPOUND.fullmatch(word)
        if match is None:
            return None
        names = re.findall(r"([.#])([\w-]+)", match[2])
        tag = "" if match[1] in (None, "*") else match[1].lower()
        parts.append([combinator, tag, *(frozenset(name for mark, name in names if mark == kind) for kind in "#.")])
        combinator = " "
    if not parts:
        return None
    # Read from the right, each part's combinator is the one that led to the part after it.
    links = [" ", *(part[0] for part in reversed(parts[1:]))]
    return _Rule([(link, *part[1:]) for link, part in zip(links, reversed(parts), strict=True)], declarations, bool(before))


def _classes(tag: Tag) -> list[str]:
    names = tag.get("class") or []
    return names if isinstance(names, list) else names.split()


def _is_match(tag: Tag, name: str, ids: frozenset[str], classes: frozenset[str]) -> bool:
    return (
        (not name or tag.name == name) and (not ids or ids == {tag.get("id")})
        and (not classes or classes.issubset(_classes(tag)))
    )
