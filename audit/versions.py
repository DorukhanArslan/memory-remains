"""Separate changing upstream behavior from new Python differences."""

from __future__ import annotations

from collections import Counter

from .model import unique
from .probes import equal


def compare_cases(before: list, after: list) -> dict:
    left, right = unique(before), unique(after)
    outcomes = {}
    for key in sorted(set(left) | right.keys()):
        a, b = left.get(key), right.get(key)
        if not a or not b:
            result = "MISSING_CASE"
        elif any(row["status"] not in {"MATCH", "MISMATCH"} for row in (a, b)):
            result = "NO_VERDICT"
        elif not equal(a["input"], b["input"]) or a["contract"] != b["contract"]:
            result = "CHANGED_INPUT"
        elif not equal(a["python"], b["python"]):
            result = "PYTHON_DRIFT"
        elif equal(a["upstream"], b["upstream"]):
            result = "UNCHANGED"
        elif b["status"] == "MATCH":
            result = "NOW_ALIGNED"
        elif a["status"] == "MATCH":
            result = "NEW_DIVERGENCE"
        else:
            result = "CHANGED_DIVERGENCE"
        outcomes[key] = result
    return {"cases": outcomes, "counts": dict(Counter(outcomes.values()))}
