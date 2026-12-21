"""Run archived cases in fresh processes and compare with their reviewed captures."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from equivalence.harness import _same_json, check_sdk

from .archive import DEC, ROOT

HERE = Path(__file__).resolve().parent
GROUPS = ("replay", "discovery", "contracts", "transcripts", "vectors", "prompts")


def records(group: str, data: dict) -> dict:
    """Check stored outcomes and distinct IDs before comparing two captures."""
    rows = data["observations"]
    if group == "replay":
        indexed = {row["id"]: row for row in rows}
        if len(indexed) != len(rows):
            raise ValueError("Duplicate archived replay ID")
        rows = indexed
    if not isinstance(rows, dict) or not rows:
        raise ValueError("No archived replay observations")
    totals = Counter()
    checked = {}
    for key, row in rows.items():
        if group == "transcripts":
            mismatch = bool(row["differences"]["sdk"])
        elif group == "contracts":
            mismatch = bool(row["differences"])
        else:
            left, right = row["openclaw"], row["sdk"]
            if group == "replay":
                from .replay import contract

                left = contract(row["operation"], left, sdk=False)
                right = contract(row["operation"], right, sdk=True)
            mismatch = not _same_json(left, right)
        status = "mismatched" if mismatch else "matched"
        if group != "transcripts" and row["status"] != status:
            raise ValueError(f"Inconsistent outcome for {key}")
        totals[status] += 1
        checked[key] = (status, row)
    expected = data["totals"]["sdk"] if group == "transcripts" else data["totals"]
    if totals != expected:
        raise ValueError("Replay total does not describe the observations")
    return checked


def input_identity(row: dict):
    if "input" in row:
        return row["input"]
    return row.get("inputSha256", row.get("sha256", {}).get("input"))


def comparison(group: str, baseline: dict, fresh: dict) -> dict:
    before = records(group, baseline)
    after = records(group, fresh)
    changes = [
        field
        for field in (
            "target",
            "archive",
            "inputArchive",
            "driverSha256",
            "sourceSha256",
            "python",
            "sqlite",
            "platform",
            "runtime",
        )
        if not _same_json(baseline.get(field), fresh.get(field))
    ]
    for field in ("tree", "comparisonTree"):
        if baseline["sdk"][field] != fresh["sdk"][field]:
            changes.append(f"sdk.{field}")
    classes = {}
    for key in sorted(before.keys() | after.keys()):
        if key not in after:
            label = "missing"
        elif key not in before:
            label = "newMatch" if after[key][0] == "matched" else "newDifference"
        else:
            old, original = before[key]
            new, current = after[key]
            equal = _same_json(original, current)
            if not _same_json(input_identity(original), input_identity(current)):
                label = "changedInput"
            elif old == "matched" and new == "mismatched":
                label = "newDifference"
            elif old == "mismatched" and new == "matched":
                label = "resolved"
            elif new == "mismatched":
                label = "knownOpen" if equal and not changes else "reviewDifference"
            else:
                label = "matched" if equal else "changedMatch"
        classes[key] = label
    return {
        "identityChanges": changes,
        "counts": dict(Counter(classes.values())),
        "review": {key: value for key, value in classes.items() if value != "matched"},
    }


def result_code(summary: dict) -> int:
    if any("error" in record for record in summary.values()):
        return 3
    if not summary or any(
        row["identityChanges"] or {"missing", "changedInput"} & row["counts"].keys()
        for row in summary.values()
    ):
        return 5
    if any(set(record["counts"]) - {"matched"} for record in summary.values()):
        return 1
    return 0


def run(reference: Path, node: Path, target: Path) -> int:
    if target == HERE:
        raise ValueError("Choose a separate output directory to protect the reviewed captures")
    if not node.is_file() or not (reference / "node_modules" / "tsx").is_dir():
        raise FileNotFoundError("Node or the locked OpenClaw dependencies are unavailable")
    if subprocess.run(
        ["git", "cat-file", "-e", DEC + "^{commit}"], cwd=ROOT, capture_output=True
    ).returncode:
        raise FileNotFoundError(
            "Fetch the audit/openclaw-2026-12-3 branch to restore historical inputs"
        )
    identity = check_sdk()
    target.mkdir(parents=True, exist_ok=True)
    summary = {}
    with tempfile.TemporaryDirectory(dir=target) as stage:
        for group in GROUPS:
            name = f"{group}.json"
            output = Path(stage) / name
            try:
                process = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        f"audit.history.{group}",
                        "--reference",
                        reference,
                        "--node",
                        node,
                        "--output",
                        output,
                    ],
                    cwd=ROOT,
                    env={**os.environ, "TZ": "UTC", "LANG": "en_US.UTF-8"},
                    capture_output=True,
                    timeout=300,
                )
            except subprocess.TimeoutExpired:
                summary[group] = {"error": "timeout"}
                continue
            if process.returncode not in (0, 1) or not output.is_file():
                summary[group] = {"error": "driverFailed", "exit": process.returncode}
                continue
            data = json.loads(output.read_bytes())
            if data["sdk"] != identity:
                raise ValueError("SDK changed between historical groups")
            summary[group] = comparison(group, json.loads((HERE / name).read_bytes()), data)
            summary[group]["artifactSha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
            output.replace(target / name)
    if check_sdk() != identity:
        raise ValueError("SDK changed during historical verification")
    code = result_code(summary)
    result = {
        "sdk": identity,
        "archive": DEC,
        "groups": summary,
        "exitCode": code,
        "driverSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    (target / "summary.json").write_text(
        json.dumps(result, sort_keys=True, ensure_ascii=True, indent=2) + "\n", "ascii"
    )
    print(json.dumps({group: entry.get("counts", entry) for group, entry in summary.items()}))
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "node", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    try:
        return run(args.reference.resolve(), args.node.resolve(), args.output.resolve())
    except FileNotFoundError as exc:
        print(json.dumps({"status": "DEPENDENCY_UNAVAILABLE", "message": str(exc)}))
        return 4
    except (ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"status": "INVALID_EVIDENCE", "message": str(exc)}))
        return 2
    except (OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "INFRASTRUCTURE_FAILURE", "message": str(exc)}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
