"""Shared handling for batches of LLM requests and the rows they return."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, TypeVar

T = TypeVar("T")

# Max requests in flight per batch. A 1 MB document is ~350 chunks; firing them
# all at once trips provider rate limits (429), and a failed request contributes
# nothing.
MAX_CONCURRENT_REQUESTS = 8


async def gather_bounded(calls: Iterable[Callable[[], Awaitable[T]]]) -> list[T | Exception]:
    """Run *calls* a few at a time; a failed call yields its exception in place."""
    slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def run(call: Callable[[], Awaitable[T]]) -> T | Exception:
        async with slots:
            try:
                return await call()
            except Exception as err:
                return err

    return await asyncio.gather(*(run(call) for call in calls))


def result_rows(result: Any, key: str) -> list[dict]:
    """The usable rows under *key*, without the malformed ones.

    One bad row must not cost its whole chunk. A reply that is no object at all
    raises, so the caller counts the request as failed.
    """
    if not isinstance(result, dict):
        raise TypeError(f"LLM reply is a {type(result).__name__}, not an object")
    rows = result.get(key)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def row_confidence(row: dict, default: float = 0.5) -> float:
    """The row's confidence within 0..1, or *default* if it holds no number."""
    try:
        value = float(row.get("confidence", default))
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, value)) if math.isfinite(value) else default


def row_text(row: dict, key: str) -> str:
    """The string under *key*, or an empty string."""
    value = row.get(key)
    return value if isinstance(value, str) else ""


def row_strings(row: dict, key: str) -> list[str]:
    """The strings in the list under *key*."""
    value = row.get(key)
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []
