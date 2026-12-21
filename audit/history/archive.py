"""Read inert historical records from Git, validating their cross-references."""

from __future__ import annotations

import gzip
import io
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "d51d9a60553250748dfba890224b619aa3a6eadd"
SEPT = "55431924b700793770516bb1dd50f7edf82f11e6"
DEC = "d47254724413848ada25667f55b98d4e6ae4c68d"
DEC_DIR = "independent-review/december-2026/"
SEPT_FILE = "independent-review/first-recall/independent-46170496898.json"
SCOPE = "equivalence/scope.json"


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def record(commit: str, name: str, digest: str | None = None) -> bytes:
    data = git("show", f"{commit}:{name}")
    if digest and hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected historical digest for {name}")
    return data


def december() -> dict:
    return json.loads(record(DEC, DEC_DIR + "comparison.json"))


def definitions() -> list[dict]:
    """Read the archived case metadata, never evaluating retired adapters."""
    report = december()
    raw = report["raw"]
    compressed = record(DEC, DEC_DIR + raw["file"], raw["sha256"])
    # The archive begins with the input array, followed by 250 MB of output.
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        source = stream.read(4 * 1024 * 1024).decode("ascii")
    marker = '{"definitions":'
    if not source.startswith(marker):
        raise ValueError("Historical result no longer starts with definitions")
    rows, _ = json.JSONDecoder().raw_decode(source, len(marker))
    if len(rows) != report["measuredCases"] or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Archived case count or identity mismatch")
    return rows
