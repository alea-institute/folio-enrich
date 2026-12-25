"""Read and write a job's JSON one item at a time.

Pydantic holds the interpreter lock for one whole call. On a job with thousands
of tags that is a second or more, and it stops the event loop even when a worker
thread makes the call. Here each tag, mention, triple, and metadata item is its
own call, so other threads get their turn in between.

The text is byte for byte what ``model_dump_json`` writes, and a parsed job
equals what ``model_validate_json`` returns.
"""

from __future__ import annotations

import gc
import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from threading import Lock
from typing import AnyStr

from pydantic_core import from_json, to_json

from app.models.annotation import Annotation, Individual, PropertyAnnotation, SPOTriple
from app.models.job import Job

# Every list of a result that grows with the document, in field order.
_DUMPED = ("annotations", "individuals", "properties", "triples", "propositions")
# Propositions migrate as one list, so they are parsed with the rest of the job.
_PARSED = {
    "annotations": Annotation,
    "individuals": Individual,
    "properties": PropertyAnnotation,
    "triples": SPOTriple,
}

# One search of a 60 MB text holds the lock for 0.1 s, so search a window at a time.
_WINDOW = 1_000_000

_COLLECTOR_LOCK = Lock()
_collector_pauses = 0


@contextmanager
def _collector_paused() -> Iterator[None]:
    """Build a job without a garbage collection of it.

    A job is about a million objects. They set off full collections, and one takes
    0.6 s with the interpreter lock held. None of the objects form cycles, so there
    is nothing to collect. Freezing and unfreezing then files them, unscanned, with
    the old objects, which the next collections leave alone.
    """
    global _collector_pauses
    with _COLLECTOR_LOCK:
        if _collector_pauses == 0 and not gc.isenabled():
            owned = False  # Someone else turned it off, so leave it off.
        else:
            owned = True
            _collector_pauses += 1
            gc.disable()
    try:
        yield
    finally:
        if owned:
            with _COLLECTOR_LOCK:
                _collector_pauses -= 1
                if _collector_pauses == 0:
                    if gc.get_freeze_count() == 0:
                        gc.freeze()
                        gc.unfreeze()
                    gc.enable()


def _find(text: AnyStr, needle: AnyStr, start: int, end: int) -> int:
    """``text.find(needle, start, end)``, in windows."""
    while start < end:
        found = text.find(needle, start, min(start + _WINDOW + len(needle), end))
        if found >= 0:
            return found
        start += _WINDOW
    return -1


def _index(text: AnyStr, needle: AnyStr, start: int, end: int) -> int:
    found = _find(text, needle, start, end)
    if found < 0:
        raise ValueError(f"no {needle!r} in this part of the job")
    return found


def dump_job(job: Job, *, indent: int | None = None) -> str:
    """Return ``job.model_dump_json(indent=indent)``."""
    result = job.result
    rest = job.model_copy(update={"result": result.model_copy(
        update={**{name: [] for name in _DUMPED}, "metadata": {}},
    )}).model_dump_json(indent=indent)
    colon = ":" if indent is None else ": "

    # The input comes first and has no "result" key, and a quote inside a string
    # is escaped, so each first match is the field itself.
    at = rest.index(f'"result"{colon}')
    out = []
    for name in _DUMPED:
        key = f'"{name}"{colon}'
        end = rest.index(f"{key}[]", at) + len(key)
        items = (item.model_dump_json(indent=indent) for item in list(getattr(result, name)))
        out += [rest[at:end] if out else rest[:end], _join(items, "[]", 2, indent)]
        at = end + 2
    key = f'"metadata"{colon}'
    end = rest.index(f"{key}{{}}", at) + len(key)
    fields = (
        f"{_json(name, None)}{colon}{_dump_value(value, indent)}"
        for name, value in list(result.metadata.items())
    )
    out += [rest[at:end], _join(fields, "{}", 2, indent), rest[end + 2:]]
    return "".join(out)


def _json(value, indent: int | None) -> str:
    return to_json(value, indent=indent, inf_nan_mode="null").decode()


def _dump_value(value, indent: int | None) -> str:
    if isinstance(value, list):
        return _join((_json(item, indent) for item in list(value)), "[]", 0, indent)
    return _json(value, indent)


def _join(items: Iterator[str], brackets: str, depth: int, indent: int | None) -> str:
    """Join JSON values into a list or object that sits *depth* levels deep."""
    if indent is None:
        return brackets[0] + ",".join(items) + brackets[1]
    # A line break inside a string is escaped, so every real one is layout.
    outer = "\n" + " " * (indent * depth)
    inner = outer + " " * indent
    body = ("," + inner).join(item.replace("\n", inner) for item in items)
    return f"{brackets[0]}{inner}{body}{outer}{brackets[1]}" if body else brackets


def parse_job(text: str) -> Job:
    """Return ``Job.model_validate_json(text)``."""
    try:
        with _collector_paused():
            return _parse_in_pieces(text)
    except Exception:  # noqa: BLE001
        # Another layout, or a job that is not valid. Parsing it whole reads the
        # first, and reports the second with its place in the file.
        return Job.model_validate_json(text)


def _parse_in_pieces(text: str) -> Job:
    """Parse a file that has the store's layout: two spaces for each level.

    A line break inside a string is escaped, so a real one, and the spaces after
    it, always show the level.
    """
    start = _index(text, '\n  "result": {\n', 0, len(text))
    end = _index(text, "\n  }", start, len(text))
    rest: list[str] = []  # The file without the items of the lists cut from it.
    at = 0

    def cut(opened: int, level: int) -> list[str]:
        """Take the items of the list whose bracket is at *opened*."""
        nonlocal at
        pad = "\n" + " " * level
        closed = _index(text, pad + "]", opened, end)
        rest.append(text[at:opened + 1])
        at = closed + len(pad)
        items = []
        item = opened + 1
        while (brace := _find(text, f"{pad}  }},", item, closed)) >= 0:
            comma = brace + len(pad) + 3
            items.append(text[item:comma])
            item = comma + 1
        items.append(text[item:closed])
        return items

    lists = {}
    for name in _PARSED:
        head = f'\n    "{name}": ['
        found = _find(text, head + "\n", max(at, start), end)
        if found >= 0:
            lists[name] = cut(found + len(head) - 1, 4)

    metadata = {}
    found = _find(text, '\n    "metadata": {\n', max(at, start), end)
    if found >= 0:
        last = _index(text, "\n    }", found, end)
        cursor = found
        while (cursor := _find(text, ": [\n", cursor, last)) >= 0:
            line = text.rindex("\n", 0, cursor) + 1
            if text.startswith('      "', line):  # Not a list inside a value.
                metadata[from_json(text[line:cursor])] = cut(cursor + 2, 6)
                cursor = at
            else:
                cursor += 1
    rest.append(text[at:])

    job = Job.model_validate_json("".join(rest))
    for name, items in lists.items():
        parse = _PARSED[name].model_validate_json
        setattr(job.result, name, [parse(item) for item in items])
    for name, items in metadata.items():
        job.result.metadata[name] = _parse_items(items)
    return job


# Given the text of every tag, which ones an edit needs. Too many does no harm.
PickTags = Callable[[list[bytes]], Iterable[int]]

_TAGS = b'\n    "annotations": ['
_TAG_END = b"\n      }"


class TagTexts:
    """A job file with its tags still as text, so that an edit parses only the tags it needs.

    It works on bytes, because decoding and encoding a long job takes longer than the rest.
    """

    def __init__(self, data: bytes) -> None:
        """Raise ValueError when *data* does not have the store's layout, or has no tags."""
        start = _index(data, b'\n  "result": {\n', 0, len(data))
        end = _index(data, b"\n  }", start, len(data))
        opened = _index(data, _TAGS + b"\n", start, end) + len(_TAGS)
        closed = _index(data, b"\n    ]", opened, end)
        *items, last = data[opened:closed].split(_TAG_END + b",")
        self.items = [item + _TAG_END for item in items] + [last]
        self._before, self._after = data[:opened], data[closed:]
        inside = data.index(b"{", start) + 1
        self.job = Job.model_validate_json(data[:inside] + data[end:])  # Without its result.

    def parse(self, picked: list[int]) -> list[Annotation]:
        return [Annotation.model_validate_json(self.items[index]) for index in picked]

    def data_with(self, picked: list[int], tags: list[Annotation]) -> bytes:
        """The file with *tags* in the places *picked*."""
        pad = "\n      "
        for index, tag in zip(picked, tags, strict=True):
            self.items[index] = (pad + tag.model_dump_json(indent=2).replace("\n", pad)).encode()
        return b"".join([self._before, b",".join(self.items), self._after])


def _tags_with(key: str, value: str) -> PickTags:
    # A job stopped by a sweep is saved by json.dumps, which escapes other letters.
    fields = {f'"{key}": {text}'.encode() for text in (_json(value, None), json.dumps(value))}
    return lambda items: [index for index, item in enumerate(items) if any(field in item for field in fields)]


def tags_by_id(tag_id: str) -> PickTags:
    return _tags_with("id", tag_id)


def tags_by_concept(iri: str) -> PickTags:
    return _tags_with("folio_iri", iri)


def tag_and_others_like_it(tag_id: str) -> PickTags:
    """The tag, and every tag that has its first concept."""
    def pick(items: list[bytes]) -> Iterable[int]:
        picked = set(tags_by_id(tag_id)(items))
        for index in list(picked):
            concepts = Annotation.model_validate_json(items[index]).concepts
            if concepts and concepts[0].folio_iri:
                picked.update(tags_by_concept(concepts[0].folio_iri)(items))
        return picked
    return pick


def _parse_items(items: list[str]) -> list:
    try:
        return [from_json(item) for item in items]
    except ValueError:  # A text or number before an object stays joined to it.
        return from_json(f"[{','.join(items)}]")
