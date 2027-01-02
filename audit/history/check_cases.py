"""Compare collected release test IDs to the reviewed catalog, without executing tests."""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys

from equivalence.targets.current.coverage import SUITES

from .archive import ROOT

CATALOG = Path(__file__).with_name("release-cases.json")


def changes(expected: set[str], actual: list[str]) -> dict[str, list[str]]:
    counts = Counter(actual)
    return {
        "removed": sorted(expected - counts.keys()),
        "added": sorted(counts.keys() - expected),
        "duplicate": sorted(k for k, n in counts.items() if n > 1),
    }


def catalog() -> dict[str, str]:
    """Keep the historical release catalog separate from reviewed SDK additions."""
    historical = json.loads(CATALOG.read_bytes())["cases"]
    # PR #160 expanded the SDK-only foreground admission test. These variants
    # did not run in the original release comparison.
    test = (
        "tests/integration/test_queued_checkpoint_recovery.py::"
        "test_queued_checkpoint_recovery_publishes_with_the_foreground_admission"
    )
    variants = (
        "cancel-after-write", "cancel-before-write", "flush-first", "predicted",
        "replaced", "same-cycle", "summary-failure",
    )
    recovery = {f"{test}[recovery-{mode}]": "sdk_only" for mode in variants}
    # Each probe executes the pinned TypeScript plugin and the SDK on shared inputs.
    active = {
        "tests/integration/test_active_hook_source.py::test_registered_active_memory_hook": "both_runtimes",
        "tests/integration/test_active_memory_source.py::test_active_memory_against_pinned_plugin": "both_runtimes",
    }
    return historical | recovery | active


def main() -> int:
    files = sorted(
        {f"tests/integration/test_{name}.py" for group in SUITES.values() for name in group}
    )
    process = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *files],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
        text=True,
        timeout=120,
    )
    ids = [
        line
        for line in process.stdout.splitlines()
        if line.startswith("tests/integration/") and "::" in line
    ]
    if process.returncode or not ids:
        print(json.dumps({"status": "collection_failed", "exit": process.returncode}))
        return 2
    diff = changes(set(catalog()), ids)
    print(json.dumps({"collected": len(ids), "changes": diff}))
    return int(any(diff.values()))


if __name__ == "__main__":
    raise SystemExit(main())
