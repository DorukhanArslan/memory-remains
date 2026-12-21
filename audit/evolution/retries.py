"""Compare embedding retry floors and billing signals with deterministic delays."""

import json
import subprocess
import sys
from pathlib import Path

from memory_remains.index.embedding_policy import run_memory_embedding_retry_loop

from .frozen import PYTHON, REVISIONS, verify_product


def limited(ms: int) -> dict:
    return {"status": 429, "retryAfterMs": ms}


CASES = [
    ("just-below", "query", [limited(7999)]),
    ("exact", "query", [limited(8000)]),
    ("above", "query", [limited(8001)]),
    ("remaining-too-small", "query", [limited(5000), limited(3001)]),
    ("exhausted", "query", [limited(8000), limited(1)]),
    ("billing-code", "query", [{"status": 429, "errorCode": "billing_not_active"}]),
    ("billing-cause", "query", [{"status": 429, "cause": {"billingInactive": True}}]),
    ("quota-control", "query", [{"status": 429, "errorCode": "insufficient_quota"}]),
    ("index-control", "index", [limited(8001)]),
]


def python_attempts(case: dict) -> dict:
    attempts = 0
    waits = []
    failures = []
    for fields in case["failures"]:
        error = RuntimeError("provider failure")
        error.__dict__.update(fields)
        failures.append(error)

    def run():
        nonlocal attempts
        attempts += 1
        if attempts <= len(failures):
            raise failures[attempts - 1]

    try:
        run_memory_embedding_retry_loop(
            run, profile=case["profile"], random=lambda: 0.5, wait_for_retry=waits.append
        )
        outcome = "success"
    except RuntimeError as error:
        if error not in failures:
            raise
        outcome = "error"
    return {"attempts": attempts, "waits": waits, "outcome": outcome}


def replay(roots: list[str]) -> dict:
    if len(roots) != len(REVISIONS):
        raise SystemExit("Usage: python -m audit.evolution.retries PINNED STABLE HEAD")
    verify_product()
    cases = [
        {"case": name, "profile": profile, "failures": failures}
        for name, profile, failures in CASES
    ]
    for (name, sha), root in zip(REVISIONS.items(), roots, strict=True):
        output = subprocess.check_output(
            ["node", Path(__file__).with_suffix(".cjs"), root, sha, name],
            input=json.dumps(cases),
            text=True,
            timeout=45,
        )
        for case, result in zip(cases, json.loads(output), strict=True):
            case[name] = result
    for case in cases:
        result = python_attempts(case)
        case["python"] = result
        case["matches_python"] = {name: result == case[name] for name in REVISIONS}
    return {"openclaw": REVISIONS, "python": PYTHON, "random": 0.5, "cases": cases}


if __name__ == "__main__":
    print(json.dumps(replay(sys.argv[1:]), indent=2))
