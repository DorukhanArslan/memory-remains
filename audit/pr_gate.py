"""Measure changes from a PR's exact base in addition to the frozen compatibility result."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from . import model
from .sources import ROOT, IdentityError, digest, git


def base_identity(commit: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or git(ROOT, "rev-parse", "HEAD^1") != commit:
        raise IdentityError("The CI base must equal the first parent of the measured merge")
    return {"commit": commit, "tree": git(ROOT, "rev-parse", commit + "^{tree}")}


def replay_base(commit: str, upstream: Path) -> dict:
    """Use the same harness and oracle on an isolated export of the parent SDK."""
    identity = base_identity(commit)
    payload = subprocess.check_output(
        ["git", "archive", commit, "memory_remains", "memory_core"],
        cwd=ROOT,
        timeout=60,
    )
    with TemporaryDirectory(prefix="memory-pr-base-") as scratch:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
            for member in archive:
                if not (member.isdir() or member.isfile()):
                    raise IdentityError("Unexpected non-file in SDK export")
                archive.extract(member, scratch, filter="data")
        script = """
import json, pathlib, sys
root = pathlib.Path.cwd().resolve()
sys.path[:0] = [str(root), sys.argv[1]]
import memory_remains
from audit import probes, guards
rows = probes.run(pathlib.Path(sys.argv[2]))
safety = guards.replay()
for name, module in tuple(sys.modules.items()):
    if name.split(".", 1)[0] in ("memory_remains", "memory_core"):
        if not pathlib.Path(module.__file__).resolve().is_relative_to(root):
            raise ValueError("SDK module loaded outside the base export")
print(json.dumps({"observations": rows, "safety": safety}, allow_nan=False))
"""
        raw = subprocess.check_output(
            [sys.executable, "-I", "-B", "-c", script, str(ROOT), str(upstream.resolve())],
            cwd=scratch,
            timeout=300,
            env={k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG", "TZ") if k in os.environ},
        )
    return {"identity": identity, **json.loads(raw)}


def comparison(
    parent: dict, rows: list, safety: list, baseline: dict, contracts: dict, known: dict
) -> dict:
    """Test every paired result. A return to a historical mismatch also blocks."""
    before = parent["observations"]
    left = model.unique(before)
    right = model.unique(rows)
    if left.keys() != right.keys() or not baseline["cases"].keys() <= right.keys():
        raise ValueError("Incomplete base or merge observation set")
    for sample in (before, rows):
        model.validate_observations(baseline, sample, True)
        result = model.classify(sample, contracts, known)
        if result["missingContracts"] or result["missingFindings"]:
            raise ValueError("Missing base or merge contract")
    inherited, introduced, resolved = [], [], []
    for name, value in right.items():
        previous = left[name]
        for item in (previous, value):
            if item["status"] not in ("MATCH", "MISMATCH"):
                raise ValueError("No comparison verdict for " + name)
        for field in ("contract", "input", "upstream"):
            if digest(previous[field]) != digest(value[field]):
                raise ValueError("Changed paired inputs for " + name)
        if value["status"] == "MATCH":
            if previous["status"] != "MATCH":
                resolved.append(name)
        elif name in known and model.observation_hash(previous) == model.observation_hash(value):
            inherited.append(name)
        else:
            introduced.append(name)
    prior = model.unique(parent["safety"])
    current = model.unique(safety)
    if not current or prior.keys() != current.keys():
        raise ValueError("Incomplete safety controls")
    for name, value in current.items():
        if value["required"] != prior[name]["required"]:
            raise ValueError("Safety control changed for " + name)
        if value["status"] != "PASS":
            if value["status"] == "KNOWN_UNSAFE" and value == prior[name]:
                inherited.append(name)
            else:
                introduced.append(name)
    return {
        "base": parent["identity"],
        "baseHash": digest(parent),
        "newOrChanged": sorted(introduced),
        "unchangedOpen": sorted(inherited),
        "recheckResolution": sorted(resolved),
        "caseCount": len(rows),
        "safetyCount": len(current),
    }


def gate_code(original: int, result: str, unresolved: dict, safety: dict, comparison: dict) -> int:
    if comparison["newOrChanged"]:
        return original or 1
    if result == "NEW_DIFFERENCE" and original == 1:
        # The historical classification and the manual full-audit failure stay
        # intact. CI compares unchanged open findings against the merge parent.
        if not unresolved and not safety.get("REGRESSION") and comparison["unchangedOpen"]:
            return 0
    return original
