"""Recheck the historical transcript mismatch with the production readers."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_remains.session_corpus import MemoryRemainsSessionCorpus, SessionCorpusFile
from memory_remains.session_entry import (
    matches_session_entry_prefix_hash,
    resolve_session_reset_recall_cutoff,
)

from .archive import DEC, definitions


def observe(row: dict, corpus: MemoryRemainsSessionCorpus) -> dict:
    data = row["input"]
    reset = data.get("resetEvents")
    result = {
        "resolvedResetCutoff": resolve_session_reset_recall_cutoff(reset)
        if reset is not None
        else None
    }
    if data.get("resetOnly"):
        return result
    path = Path(row["file"])
    file = SessionCorpusFile(
        "sessions/" + path.name,
        path,
        session_kind=data.get("sessionKind", "unknown"),
        generated_by_cron_run=data.get("generatedByCronRun", False),
        generated_by_dreaming_narrative=data.get("generatedByDreamingNarrative", False),
        artifact_kind="active-session" if path.name.endswith(".jsonl") else "archive-artifact",
    )
    events = []
    entry = corpus.read_index_entry(
        file,
        on_transcript_message=lambda message, at: events.append({"message": message, "at": at}),
    )
    if entry is None:
        raise ValueError("SDK transcript reader returned no result")
    length = len(entry.line_map)
    result.update(
        {
            "entry": {
                "content": entry.content,
                "lineMap": entry.line_map,
                "messageTimestampsMs": entry.message_timestamps_ms,
                "lineProvenance": entry.line_provenance,
                "hash": entry.hash,
                "sessionKind": entry.session_kind,
                "generatedByDreamingNarrative": entry.generated_by_dreaming_narrative,
                "generatedByCronRun": entry.generated_by_cron_run,
                "resetRecallCutoff": entry.reset_recall_cutoff,
            },
            "observed": events,
            "prefixHashChecks": [
                matches_session_entry_prefix_hash(entry, n, entry.hash)
                for n in (-1, 0, length, length + 1)
            ],
        }
    )
    return result


def prepare(rows: list[dict], root: Path) -> None:
    for index, row in enumerate(rows):
        data = row["input"]
        if data.get("resetOnly"):
            continue
        name = data.get("filename", "fixture.jsonl")
        if not name or name in {".", ".."} or Path(name).name != name:
            raise ValueError("Invalid transcript fixture name")
        path = root / str(index) / name
        path.parent.mkdir()
        path.write_bytes(data["jsonl"].encode())
        stamp = int(data["mtimeMs"]) * 1_000_000
        os.utime(path, ns=(stamp, stamp))
        row["file"] = str(path)


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
        ).encode("ascii")
    ).hexdigest()


def compare(native: dict, sdk: dict) -> list[str]:
    differences = []
    for key in sorted(native.keys() | sdk.keys()):
        if key not in native or key not in sdk:
            differences.append(key)
        elif key == "entry":
            differences.extend(f"entry.{name}" for name in compare(native[key], sdk[key]))
        elif not _same_json(native[key], sdk[key]):
            differences.append(key)
    return differences


def privacy_witness(values: dict) -> dict:
    # Retain enough detail to audit callback visibility without copying tokens.
    messages = [json.loads(line)["message"] for line in values["input"]["jsonl"].splitlines()]
    marker = messages[0]["content"].split("=", 1)[1].split()[0]
    return {
        name: {
            "observedAllOriginalMessages": _same_json(
                [event["message"] for event in result["observed"]], messages
            ),
            "firstSyntheticValueRetainedInContent": marker in result["entry"]["content"],
        }
        for name, result in values.items()
        if name != "input"
    }


def replay(reference: Path, node: Path) -> tuple[dict, dict]:
    target = _validate_reference(reference, node, PIN)
    if target["tree"] != PIN["tree"] or target["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    sdk = check_sdk()
    rows = [row for row in definitions() if row["operation"] == "session-projection"]
    if len(rows) != 79:
        raise ValueError("Changed historical transcript catalog")
    script = Path(__file__).with_suffix(".mjs")
    raw = {}
    observations = {}
    with tempfile.TemporaryDirectory() as home:
        root = Path(home).resolve()
        prepare(rows, root)
        result = subprocess.run(
            [node, "--import=tsx", script],
            cwd=reference,
            env={"PATH": str(node.parent) + os.pathsep + os.defpath, "HOME": home, "TZ": "UTC"},
            input=json.dumps(rows),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
        )
        native = json.loads(result.stdout)
        if set(native) != {row["id"] for row in rows}:
            raise ValueError("Incomplete transcript oracle")
        default = MemoryRemainsSessionCorpus(root)
        compat = MemoryRemainsSessionCorpus(root, runtime_identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY)
        for row in rows:
            key = row["id"]
            if "file" in row and Path(row["file"]).read_bytes() != row["input"]["jsonl"].encode():
                raise ValueError("Reader modified transcript bytes")
            values = {
                "input": row["input"],
                "openclaw": native[key],
                "sdk": observe(row, default),
                "sdkCompat": observe(row, compat),
            }
            raw[key] = values
            observations[key] = {
                "historicalPoints": row["covers"],
                "sha256": {k: digest(v) for k, v in values.items()},
                "differences": {
                    k: compare(values["openclaw"], values[k]) for k in ("sdk", "sdkCompat")
                },
            }
    if check_sdk() != sdk or _validate_reference(reference, node, PIN) != target:
        raise ValueError("Source changed during transcript measurement")
    totals = {
        k: dict(
            Counter(
                "mismatched" if row["differences"][k] else "matched"
                for row in observations.values()
            )
        )
        for k in ("sdk", "sdkCompat")
    }
    return {
        "sdk": sdk,
        "target": target,
        "archive": DEC,
        "privacyWitness": privacy_witness(raw["session-projection-legacy-corpus-04"]),
        "python": platform.python_version(),
        "driverSha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (Path(__file__), script, script.with_name("archive.py"))
        },
        "totals": totals,
        "observations": observations,
    }, raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument(
        "--raw-output",
        type=Path,
        help="Private output for synthetic transcripts and redaction fixtures",
    )
    args = parser.parse_args()
    summary, raw = replay(args.reference.resolve(), args.node.resolve())
    args.output.write_text(json.dumps(summary, ensure_ascii=True, indent=2) + "\n", "ascii")
    if args.raw_output:
        args.raw_output.write_text(
            json.dumps(raw, ensure_ascii=True, allow_nan=False) + "\n", "ascii"
        )
    print(json.dumps(summary["totals"]))
    return int(any(row.get("mismatched") for row in summary["totals"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
