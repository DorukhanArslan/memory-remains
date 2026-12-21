"""Retain auditable mappings and observations without committing complete source trees."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine import verify_output
from .model import validate_mappings
from .sources import URL, read, write


def compact(inv: dict, used: set[str]) -> dict:
    """Keep addresses for every production unit and fingerprints for reviewed endpoints."""
    fields = (
        "file",
        "qualified",
        "kind",
        "line",
        "end",
        "signature",
        "ast",
        "hash",
        "signature_hash",
        "unit",
    )
    symbols = {}
    files = {}
    for key, value in inv["symbols"].items():
        if key in used:
            symbols[key] = {f: value[f] for f in fields}
            name = value["file"]
            files[name] = {
                f: inv["files"][name][f]
                for f in ("scope", "role", "domain", "dependencies", "dependencyHash", "hash")
            }
        elif value["unit"]:
            symbols[key] = {"line": value["line"], "end": value["end"], "unit": True}
    return {"symbols": symbols, "files": files}


def export(source: Path, target: Path) -> dict:
    report = verify_output(source)
    if target.exists():
        raise ValueError("Choose a new snapshot directory")
    rows = read(source / "mappings.json")
    inventories = {s: read(source / (s + ".json.gz")) for s in URL}
    validate_mappings(rows, inventories["upstream"], inventories["python"])
    data = {
        "schema": 1,
        "run": report["id"],
        "observedAt": report["timestamp"],
        "repositories": URL,
        "references": report["refs"],
        "context": report["runtime"],
        "inputs": report["inputs"],
        "mappings": rows,
        "endpoints": {
            side: compact(inv, {k for m in rows if m["method"] != "inventory" for k in m[side]})
            for side, inv in inventories.items()
        },
        "testPairs": [t for t in read(source / "tests.json") if t["coverage"] != "unresolved"],
        "reviews": report["findings"],
        "contracts": report["contracts"],
        "deviations": report["deviations"],
        "limits": "Unresolved addresses have only line ranges. Regenerate full inventories for their syntax and dependencies. Unlinked test definitions are excluded here.",
    }
    evidence = {
        "run": report["id"],
        "observations": read(source / "observations.json"),
        "candidates": {
            label: read(source / (label + "-observations.json"))
            for label in report["candidateResults"]
        },
        "safety": read(source / "safety.json"),
        "inputRegister": read(source / "inputs.json"),
        "open": read(source / "open.json"),
        "report": report,
        "manifest": read(source / "manifest.json"),
    }
    target.mkdir(parents=True)
    write(target / "mappings.json.gz", data)
    write(target / "evidence.json.gz", evidence)
    return dict(run=report["id"], records=len(rows), result=report["result"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.run, args.out)))
