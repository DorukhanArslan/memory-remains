"""Independent safety invariants. Never infer safe deletion from matching the oracle."""

from __future__ import annotations

from .evolution.forget import execute
from .model import unique
from .sources import HERE, digest, read

# Frozen safety.json at d51d9a60. Hash the ID and required preview/apply/retry
# bytes, independently of observed SDK behavior or the current PR's catalog.
REQUIRED_DIGEST = "42a1e6410ad7e7f637fb90abb92a2964f7be7dd7059bb6768bd672be958317d7"
PHASES = ("preview", "apply", "repeat")


def check_files(row: dict, source: str, expected: str, known: dict) -> dict:
    actual = {k: row[k]["file"] for k in PHASES}
    safe = {"preview": source, "apply": expected, "repeat": expected}
    status = "PASS" if safe == actual else "KNOWN_UNSAFE" if actual == known else "REGRESSION"
    return {"status": status, "observed": actual, "required": safe}


def _controls():
    for case in read(HERE / "evolution/forget.json")["cases"]:
        known = {k: case["python"][k]["file"] for k in PHASES}
        ending = "LF" if case["ending"] == "\n" else "CRLF"
        key = "RISK-001/" + case["case"] + "/" + ending
        yield key, case["content"], case["retained"], known
    saved = read(HERE / "reviews/evidence/lifecycle.json")
    source = saved["input"]["notes"]["emptyId"]
    known = {
        phase: x["content"]
        for phase, x in zip(PHASES, saved["sdk"]["emptyId"], strict=True)
    }
    yield "LIFE-001/emptyId", source, "Session ID:\nKeep this.\n# End\n", known


def controls() -> dict:
    catalog = {}
    for name, source, retained, known in _controls():
        if name in catalog:
            raise ValueError("Duplicate safety control " + name)
        catalog[name] = (source, retained, known)
    required = {
        name: {"preview": source, "apply": retained, "repeat": retained}
        for name, (source, retained, _) in catalog.items()
    }
    if digest(required) != REQUIRED_DIGEST:
        raise ValueError("Frozen deletion controls changed")
    return catalog


def validate(rows: list) -> dict:
    catalog = controls()
    current = unique(rows)
    if current.keys() != catalog.keys():
        raise ValueError("Incomplete deletion safety controls")
    for name, row in current.items():
        observed = {phase: {"file": value} for phase, value in row["observed"].items()}
        expected = check_files(observed, *catalog[name])
        if row != {"id": name, **expected}:
            raise ValueError("Inconsistent deletion evidence for " + name)
    return current


def replay() -> list:
    return [
        {"id": name, **check_files(execute(source), source, retained, known)}
        for name, (source, retained, known) in controls().items()
    ]
