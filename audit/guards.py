"""Independent safety invariants. Never infer safe deletion from matching the oracle."""

from __future__ import annotations

from .evolution.forget import execute
from .sources import HERE, read


def check_files(row: dict, source: str, expected: str, known: dict) -> dict:
    actual = {k: row[k]["file"] for k in ("preview", "apply", "repeat")}
    safe = {"preview": source, "apply": expected, "repeat": expected}
    status = "PASS" if safe == actual else "KNOWN_UNSAFE" if actual == known else "REGRESSION"
    return {"status": status, "observed": actual, "required": safe}


def replay() -> list:
    results = []
    for case in read(HERE / "evolution/forget.json")["cases"]:
        known = {k: case["python"][k]["file"] for k in ("preview", "apply", "repeat")}
        actual = execute(case["content"])
        result = check_files(actual, case["content"], case["retained"], known)
        ending = "LF" if case["ending"] == "\n" else "CRLF"
        results.append({"id": "RISK-001/" + case["case"] + "/" + ending, **result})
    saved = read(HERE / "reviews/evidence/lifecycle.json")
    source = saved["input"]["notes"]["emptyId"]
    known = {
        phase: x["content"]
        for phase, x in zip(("preview", "apply", "repeat"), saved["sdk"]["emptyId"], strict=True)
    }
    result = check_files(execute(source), source, "Session ID:\nKeep this.\n# End\n", known)
    results.append({"id": "LIFE-001/emptyId", **result})
    return results
