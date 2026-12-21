"""Replay synthetic search hits into the two recall stores and read back claim identities."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
from typing import Any

from audit.sources import CACHE, PIN, ROOT, git, verify
from equivalence.harness import _validate_reference
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import read_recall_store, recall_store_path

WHEN = 1796428800000
DAILY = "memory/2026-12-04.md"
CORPUS = "memory/.dreams/session-corpus/2026-12-04.txt"
FIXTURES = {
    "strict-control": (DAILY, "User: review"),
    "strict-bom": (DAILY, "\ufeffUser: review"),
    "nested": ("memory/2026-10-01.md/other.md", "review"),
    "backup": (CORPUS + ".bak", "User: review"),
    "corpus-control": (CORPUS, "User: review"),
    "bom-claim": (DAILY, "Review\ufeffdraft"),
    "next-line-claim": (DAILY, "Review\u0085draft"),
}

# Only the keyed plugin state backend uses a test host, following the release
# harness. Production functions perform classification, recording and reads.
ORACLE = """
import {configureMemoryCoreDreamingState} from './extensions/memory-core/src/dreaming-state.ts';
import {createPluginStateKeyedStoreForTests} from './src/plugin-sdk/plugin-state-test-runtime.ts';
import {readStore} from './extensions/memory-core/src/short-term-promotion-store.ts';
import {recordShortTermRecalls} from './extensions/memory-core/src/short-term-promotion-record.ts';
configureMemoryCoreDreamingState(o => createPluginStateKeyedStoreForTests('memory-core', o));
const rows = {};
for (const [id, params] of Object.entries(JSON.parse(process.argv[1]))) {
  await recordShortTermRecalls(params);
  const saved = await readStore(params.workspaceDir, new Date(params.nowMs).toISOString());
  rows[id] = Object.values(saved.entries).map(e => e.claimHash);
}
process.stdout.write(JSON.stringify(rows));
"""


def replay(source: Path, node: Path) -> dict[str, Any]:
    reference = _validate_reference(source, node, PIN)
    verify(source, PIN)
    if reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Use the pinned release Node runtime")
    if git(ROOT, "status", "--porcelain", "--", "memory_remains", "equivalence"):
        raise ValueError("The SDK or release harness has local modifications")
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        root = Path(tmp)
        rows, sdk = {}, {}
        for key, (path, text) in FIXTURES.items():
            workspace = root / key
            for name in ("python", "oracle"):
                file = workspace / name / path
                file.parent.mkdir(parents=True)
                file.write_text(text, encoding="utf-8")
            hits = [dict(path=path, snippet=text, source="memory", score=1, startLine=1, endLine=1)]
            rows[key] = dict(
                workspaceDir=str(workspace / "oracle"), query="review", nowMs=WHEN, results=hits
            )
            record_short_term_recalls(
                config=MemoryConfig(workspace / "python"), query="review", now_ms=WHEN, results=hits
            )
            data = read_recall_store(recall_store_path(workspace / "python"), WHEN)["entries"]
            sdk[key] = [entry["claimHash"] for entry in data.values()]
        env = dict(
            HOME=str(root),
            PATH=str(node.parent) + os.pathsep + os.defpath,
            TZ="UTC",
            LANG="C.UTF-8",
            OPENCLAW_STATE_DIR=str(root / "state"),
        )
        native = json.loads(
            subprocess.check_output(
                [node, "--import=tsx", "--input-type=module", "-e", ORACLE, json.dumps(rows)],
                cwd=source,
                env=env,
                timeout=180,
            )
        )
    if not isinstance(native, dict) or native.keys() != FIXTURES.keys():
        raise ValueError("Incomplete recall observations")
    for values in native.values():
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise ValueError("Invalid recall entry")
    return {
        "reference": reference,
        "pythonCommit": git(ROOT, "rev-parse", "HEAD"),
        "pythonTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
        "pythonVersion": platform.python_version(),
        "driverSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "nowMs": WHEN,
        "query": "review",
        "observations": [
            {
                "id": key,
                "input": rows[key]["results"][0],
                "upstream": native[key],
                "python": sdk[key],
                "status": "MATCH" if native[key] == sdk[key] else "MISMATCH",
            }
            for key in FIXTURES
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--node", type=Path, required=True)
    args = parser.parse_args()
    try:
        results = replay(args.upstream.resolve(), args.node.resolve())
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as exc:
        print(f"Recall replay failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(results, indent=2, allow_nan=False))
    return int(any(row["status"] == "MISMATCH" for row in results["observations"]))


if __name__ == "__main__":
    raise SystemExit(main())
