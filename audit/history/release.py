"""Execute the focused release suites separately and check every reviewed pytest ID."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

from equivalence.harness import _validate_reference, check_sdk, git
from equivalence.targets.current.compare import PIN
from equivalence.targets.current.coverage import SUITES, run_release_suites

from .archive import ROOT
from .check_cases import CATALOG, catalog, changes


def review(coverage: dict, catalog: dict[str, str]) -> dict:
    """Do not award a passing group when one member or a parametrization disappears."""
    groups = coverage["groups"]
    ids = []
    counts = Counter()
    by_kind = {}
    membership_changes = {}
    for group in sorted(set(SUITES) | groups.keys()):
        actual = groups.get(group, {}).get("suites", {})
        expected = set(SUITES.get(group, ()))
        if expected != actual.keys():
            membership_changes[group] = {
                "missing": sorted(expected - actual.keys()),
                "added": sorted(actual.keys() - expected),
            }
        for module, tests in actual.items():
            for case in tests:
                key = f"tests/integration/test_{module}.py::{case['test']}"
                ids.append(key)
                status = case["status"]
                if status not in {"passed", "error", "failure", "skipped"}:
                    raise ValueError("Unexpected release status")
                counts[status] += 1
                kind = catalog.get(key, "unreviewed")
                by_kind.setdefault(kind, Counter())[status] += 1
    diff = changes(set(catalog), ids)
    passed = (
        bool(ids)
        and not any(diff.values())
        and not membership_changes
        and counts["passed"] == len(catalog)
        and coverage["passed"] is True
        and not coverage["open"]
        and all(not group["missing"] and group["passed"] is True for group in groups.values())
    )
    return {
        "passed": passed,
        "totals": dict(counts),
        "byKind": by_kind,
        "caseChanges": diff,
        "moduleChanges": membership_changes,
    }


def report(measurement: dict, reference: dict) -> dict:
    coverage = measurement["releaseCoverage"]
    cases = catalog()
    payload = json.dumps(cases, sort_keys=True, separators=(",", ":")).encode("ascii")
    if coverage["testTree"] != git(ROOT, "rev-parse", measurement["sdk"]["commit"] + ":tests"):
        raise ValueError("Release report is associated with the wrong Git test tree")
    return {
        **measurement,
        "mode": "focusedReleaseSuites",
        "target": reference,
        "focusedSha256": hashlib.sha256(
            Path(__file__).with_name("focused.py").read_bytes()
        ).hexdigest(),
        "frozenCatalogSha256": hashlib.sha256(CATALOG.read_bytes()).hexdigest(),
        "caseCatalog": cases,
        "catalogSha256": hashlib.sha256(payload).hexdigest(),
        "caseReview": review(coverage, cases),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    source, node = args.reference.resolve(), args.node.resolve()
    reference = _validate_reference(source, node, PIN)
    if reference["tree"] != PIN["tree"] or reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    sdk = check_sdk()
    with patch.dict(os.environ, {"PYTEST_PLUGINS": "audit.history.focused"}):
        coverage = run_release_suites(source, node)
    if check_sdk() != sdk or _validate_reference(source, node, PIN) != reference:
        raise ValueError("Source changed during release checks")
    capture = report({"sdk": sdk, "releaseCoverage": coverage}, reference)
    args.output.write_text(json.dumps(capture, ensure_ascii=True, indent=2) + "\n", "ascii")
    print(json.dumps(capture["caseReview"]))
    return int(not capture["caseReview"]["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
