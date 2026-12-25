"""Committed per-entry baseline that turns the NER eval into a regression check.

The eval alone compares the flag OFF with the flag ON, so a pipeline change that
loses the same span in both arms passes. The baseline records what each scored gold
entry achieved in each arm; ``--check`` fails when any entry does worse.

It judges the pipeline, never the gold: entries added to or removed from the gold
set are reported and do not fail the check.
"""

from __future__ import annotations

import json
from pathlib import Path

ARMS = ("off", "on")

# Higher is better. A miss beats a wrong label, which costs precision as well.
_RANK = {"TP": 2, "TN": 2, "FN": 1, "FN+FP": 0, "FP": 0}


def load_baseline(path: str | Path) -> dict[str, dict[str, str]]:
    return json.loads(Path(path).read_text(encoding="utf-8"))["outcomes"]


def save_baseline(path: str | Path, report: dict) -> None:
    payload = {"mode": report["mode"], "outcomes": report["outcomes"]}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def compare(baseline: dict[str, dict[str, str]], current: dict[str, dict[str, str]]) -> dict:
    """Classify every scored entry against the baseline."""
    changes: dict[str, list[str]] = {"regressed": [], "improved": []}
    for gold_id in sorted(baseline.keys() & current.keys()):
        for arm in ARMS:
            before, after = baseline[gold_id][arm], current[gold_id][arm]
            if _RANK[after] != _RANK[before]:
                kind = "regressed" if _RANK[after] < _RANK[before] else "improved"
                changes[kind].append(f"{gold_id} (NER {arm}): {before} -> {after}")
    return {
        **changes,
        "added": sorted(current.keys() - baseline.keys()),
        "removed": sorted(baseline.keys() - current.keys()),
    }


def print_comparison(diff: dict) -> None:
    for kind in ("regressed", "improved", "added", "removed"):
        for line in diff[kind]:
            print(f"  {kind}: {line}")
    if diff["regressed"]:
        print(f"REGRESSION: {len(diff['regressed'])} outcome(s) below the baseline")
    else:
        print("No regression against the baseline")
        if diff["improved"] or diff["added"] or diff["removed"]:
            print("Record the new state with --update-baseline")
