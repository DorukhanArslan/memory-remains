"""Replay destructive operations on synthetic data in fresh, isolated workspaces."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from audit.sources import CACHE, PIN, ROOT, git, verify
from equivalence.harness import _same_json, _validate_reference
from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.promotion import rank_short_term_promotion_candidates
from memory_remains.consolidation.session_repair import repair_dreaming_artifacts
from memory_remains.consolidation.store import (
    read_recall_store,
    recall_store_path,
    write_recall_store,
)

# The upstream plugin requires a keyed store. Use its own test host, as in the
# release probe, retaining production selection, publication, ranking and repair.
ORACLE = """
import fs from 'node:fs/promises';
import path from 'node:path';
import {configureMemoryCoreDreamingState} from './extensions/memory-core/src/dreaming-state.ts';
import {createPluginStateKeyedStoreForTests} from './src/plugin-sdk/plugin-state-test-runtime.ts';
import {readStore,writeStore} from './extensions/memory-core/src/short-term-promotion-store.ts';
import {rankShortTermPromotionCandidates} from './extensions/memory-core/src/short-term-promotion.ts';
import {repairDreamingArtifacts} from './extensions/memory-core/src/dreaming-repair.ts';
import {forgetMemoryEntries} from './extensions/memory-core/src/memory-forget.ts';
import {setRuntimeConfigSnapshot} from './src/config/config.ts';

configureMemoryCoreDreamingState(options => createPluginStateKeyedStoreForTests('memory-core',options));
const [workspaceDir] = process.argv.slice(1);
const f = JSON.parse(await fs.readFile(path.join(workspaceDir, 'fixture.json'), 'utf8'));
const cfg = {
  plugins:{enabled:false},
  memory:{backend:'builtin',search:{provider:'none',sync:{watch:false},store:{vector:{enabled:false}}}},
  agents:{defaults:{workspace:workspaceDir},entries:{main:{workspace:workspaceDir}}}
};
setRuntimeConfigSnapshot(cfg);
const result = {};
for (const [id,content] of Object.entries(f.notes)) {
  const file = path.join(workspaceDir, f.notePath);
  await fs.writeFile(file,content);
  const steps = [];
  for (const dryRun of [true,false,false]) {
    const receipt = await forgetMemoryEntries({cfg,agentId:'main',sessionIds:['target'],dryRun});
    steps.push({receipt,content:await fs.readFile(file,'utf8')});
  }
  result[id] = steps;
}
await writeStore(workspaceDir,f.store);
result.ranking = await rankShortTermPromotionCandidates({
  workspaceDir,nowMs:f.nowMs,minScore:0,minRecallCount:0,minUniqueQueries:0,limit:10
});
result.repair = [];
for (const pass of [1,2]) {
  const receipt = await repairDreamingArtifacts({workspaceDir,now:new Date(f.nowMs)});
  const {changed,archivedSessionCorpus,warnings} = receipt;
  const read = await readStore(workspaceDir,f.store.updatedAt);
  result.repair.push({changed,archivedSessionCorpus,warnings,keys:Object.keys(read.entries).sort()});
}
process.stdout.write(JSON.stringify(result));
"""


def fixture() -> dict[str, Any]:
    source = ROOT / "equivalence/targets/current/memory.json"
    case = json.loads(source.read_bytes())
    store = case["recall"]
    del store["entries"]["missing"]
    store["entries"]["corpus"] = {
        **store["entries"]["boundary"],
        "key": "corpus",
        "path": "memory/.dreams/session-corpus/2026-04-01.txt",
        "snippet": "A second note has different content.",
    }
    return {
        "nowMs": case["nowMs"],
        "store": store,
        "notePath": "memory/2026-04-05.md",
        "notes": {
            "regular": "# Session ID: target\nRemove this.\n# Keep\nPublic note.\n",
            "emptyId": "# Session ID: target\nRemove this.\nSession ID:\nKeep this.\n# End\n",
            "legacy": "# Session ID: target\nRemove this.\nSession ID: retained\nKeep this.\n",
        },
    }


def populate(root: Path, case: dict[str, Any]) -> None:
    for row in case["store"]["entries"].values():
        note = root / row["path"]
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_bytes((row["snippet"] + "\n").encode())
    (root / "fixture.json").write_bytes(json.dumps(case).encode())


def observe_sdk(root: Path, case: dict[str, Any]) -> dict[str, Any]:
    config = MemoryConfig(
        root, store_path=root / "search.sqlite", flags=FeatureFlags(vector_search=False)
    )
    rows: dict[str, Any] = {}
    now = case["nowMs"]
    with Memory.from_workspace(root, config=config, initialize=False) as memory:
        for name, content in case["notes"].items():
            note = root / case["notePath"]
            note.write_bytes(content.encode())
            rows[name] = []
            for preview in (True, False, False):
                receipt = forget_memory_entries(
                    config=config,
                    agent_id="main",
                    session_ids=["target"],
                    origins=MemoryEntryOriginLedger(lambda _: config.resolved_store_path()),
                    store=memory.store,
                    dry_run=preview,
                    now_ms=now,
                )
                rows[name].append(
                    {"receipt": receipt.to_json(), "content": note.read_bytes().decode()}
                )
        recall = recall_store_path(root)
        write_recall_store(recall, case["store"])
        rows["ranking"] = [
            c.to_json()
            for c in rank_short_term_promotion_candidates(
                config=config,
                now_ms=now,
                min_score=0,
                min_recall_count=0,
                min_unique_queries=0,
                limit=10,
            )
        ]
        rows["repair"] = []
        for _ in range(2):
            receipt = repair_dreaming_artifacts(root, now_ms=now)
            rows["repair"].append(
                {
                    **{
                        key: receipt[key]
                        for key in ("changed", "archivedSessionCorpus", "warnings")
                    },
                    "keys": sorted(read_recall_store(recall, now)["entries"]),
                }
            )
    return rows


def replay(upstream: Path, node: Path) -> dict[str, Any]:
    reference = _validate_reference(upstream, node, PIN)
    if reference["tree"] != PIN["tree"] or reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Use the locked upstream tree and Node runtime")
    verify(upstream, PIN)
    if git(ROOT, "status", "--porcelain", "--", "memory_remains", "equivalence"):
        raise ValueError("The SDK or release fixtures have local changes")
    case = fixture()
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        sandbox = Path(folder)
        populate(sandbox / "oracle", case)
        populate(sandbox / "sdk", case)
        env = {
            "HOME": str(sandbox),
            "OPENCLAW_STATE_DIR": str(sandbox / "state"),
            "PATH": str(node.parent) + os.pathsep + os.defpath,
            "TZ": "UTC",
            "LANG": "C.UTF-8",
        }
        native = json.loads(
            subprocess.check_output(
                [node, "--import=tsx", "--input-type=module", "-e", ORACLE, sandbox / "oracle"],
                cwd=upstream,
                env=env,
                timeout=180,
            )
        )
        sdk = observe_sdk(sandbox / "sdk", case)
    if native.keys() != sdk.keys():
        raise ValueError("Incomplete paired observation")
    return {
        "reference": reference,
        "sdkCommit": git(ROOT, "rev-parse", "HEAD"),
        "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
        "python": platform.python_version(),
        "input": case,
        "upstream": native,
        "sdk": sdk,
        "results": {
            key: "MATCH" if _same_json(native[key], value) else "MISMATCH"
            for key, value in sdk.items()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--node", type=Path, default=Path(shutil.which("node") or "node"))
    args = parser.parse_args()
    try:
        evidence = replay(args.upstream.resolve(), args.node.resolve())
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError) as error:
        print(f"Lifecycle replay failed: {error}", file=sys.stderr)
        return 2
    print(json.dumps(evidence, indent=2, allow_nan=False))
    return int("MISMATCH" in evidence["results"].values())


if __name__ == "__main__":
    raise SystemExit(main())
