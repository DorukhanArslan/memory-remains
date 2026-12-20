"""Replay one post-freeze OpenClaw patch. Run from the SDK repository root."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
SNAPSHOTS = {
    "frozen": (
        "e3f342a97f426d678c3dc1cb656003ae71567b37",
        "0b78501acd518adce07c6d14261ffdea5fe60d78",
    ),
    "patch": (
        "3d0a5649586fae896e3e5097d74cb9264614fe3f",
        "9a2d4ec785f8ff84c99b7d999fa6c31b119cfd12",
    ),
    "later": (
        "ae4a44527dc6a3cad635ce422dfee75491e865cc",
        "382adf8affc8d023d5084df777086ae895895b3f",
    ),
}
PATHS = [
    "src/config/sessions/session-reset-boundary-event.ts",
    "src/config/sessions/transcript-replay.ts",
    "src/config/sessions/transcript-tree.ts",
    "packages/agent-core/src/operator-messages.ts",
    "packages/agent-core/src/harness/session/session.ts",
    "packages/agent-core/src/harness/session/transcript-model.ts",
    "packages/agent-core/src/harness/session/background-result-placement.ts",
    "packages/agent-core/src/harness/session/tool-result-pairing.ts",
    "packages/agent-core/src/harness/session/tool-pairing-facts.ts",
    "packages/normalization-core/src/record-coerce.ts",
    "packages/normalization-core/src/string-coerce.ts",
]


def pair(n):
    return [
        {"type": "message", "id": f"u{n}", "message": {"role": "user", "content": f"u{n}"}},
        {
            "type": "message",
            "id": f"a{n}",
            "message": {"role": "assistant", "content": [{"type": "text", "text": f"a{n}"}]},
        },
    ]


def steps(*stages):
    parent = None
    index = 0
    result = []
    for number, (reason, rows) in enumerate(stages, 1):
        added = []
        for row in rows:
            added.append(dict(row, parentId=parent, timestamp=f"2026-07-22T00:00:{index:02d}.000Z"))
            parent = row["id"]
            index += 1
        parent = f"r{number}"
        result.append(
            {
                "added": added,
                "at": f"2026-07-22T00:00:{index:02d}.000Z",
                "request": {
                    "boundaryId": parent,
                    "reason": reason.removeprefix("clear-"),
                    "context": "clear" if reason.startswith("clear-") else "preserve-tail",
                },
            }
        )
        index += 1
    return result


def scenarios():
    base = pair(1)
    pending = {
        "type": "message",
        "id": "pending",
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "background"}],
            "provider": "openclaw",
            "model": "automation-result",
            "excludeFromContext": True,
            "openclawModelPlacement": "pending",
        },
    }
    placement = {
        "type": "custom",
        "id": "placement",
        "customType": "openclaw.background-result-placement",
        "data": {"afterEntryId": "a3", "resultEntryIds": ["pending"]},
    }
    placed = [pending, *base, *pair(2), *pair(3), placement]
    compact = {
        "type": "compaction",
        "summary": "summary",
        "tokensBefore": 99,
        "firstKeptEntryId": "u1",
        "id": "summary",
    }
    return {
        "daily-quiet": steps(("daily", base), ("daily", [])),
        "idle-quiet": steps(("idle", base), ("idle", [])),
        "daily-idle-turn": steps(("daily", base), ("idle", pair(2))),
        "idle-daily-turn": steps(("idle", base), ("daily", pair(2))),
        "idle-assistant": steps(("idle", base), ("idle", pair(2)[1:])),
        "daily-placed-quiet": steps(("daily", placed), ("daily", [])),
        "idle-placed-turn": steps(("idle", placed), ("idle", pair(4))),
        "idle-full-window": steps(("idle", base), ("idle", pair(2) + pair(3) + pair(4))),
        "daily-compaction-only": steps(("daily", base + [compact])),
        "daily-reset-then-compaction": steps(("daily", base), ("daily", pair(2) + [compact])),
        "manual-reset": steps(("idle", base), ("clear-reset", pair(2))),
        "manual-new": steps(("idle", base), ("clear-new", pair(2))),
        "recovery": steps(("idle", base), ("reset", [])),
        "cron": steps(("daily", base), ("cron-stale", [])),
    }


def native(repo, node, commit, tree, cases):
    git = ["git", "--no-replace-objects", "-C", str(repo)]
    assert (
        subprocess.check_output([*git, "rev-parse", commit + "^{tree}"], text=True).strip() == tree
    )
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "PATH": os.defpath, "TZ": "UTC", "LANG": "C"}
        for path in PATHS:
            dest = Path(home) / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(
                subprocess.check_output(
                    [*git, "cat-file", "blob", f"{commit}:{path}"],
                    env=dict(env, GIT_NO_LAZY_FETCH="1"),
                )
            )
        output = subprocess.check_output(
            [node, HERE / "native.cjs"], input=json.dumps(cases), cwd=home, env=env, text=True
        )
    return {"commit": commit, "tree": tree, **json.loads(output)}


def sdk(cases, observations):
    from memory_remains.session_context import build_session_context

    results = {}
    for key, stages in cases.items():
        events = []
        results[key] = []
        for stage, native_step in zip(stages, observations[key], strict=True):
            events.extend(stage["added"])
            events.append(dict(native_step["boundary"], timestamp=stage["at"]))
            assert [row["id"] for row in events] == native_step["eventIds"]
            messages = build_session_context(events)["messages"]
            visible = [[m["role"], m.get("content")] for m in messages]
            results[key].append(
                {"visible": visible, "sameRoleAndContent": visible == native_step["visible"]}
            )
    return results


def replay(repo, node):
    cases = scenarios()
    runs = {name: native(repo, node, *pins, cases) for name, pins in SNAPSHOTS.items()}
    frozen, patch, later = [run["observations"] for run in runs.values()]
    assert patch == later
    changes = []
    for key in cases:
        assert frozen[key][0] == later[key][0]
        old, new = frozen[key][-1], later[key][-1]
        assert old["eventIds"] == new["eventIds"]
        if old != new:
            changes.append(key)
    for key in ("daily-quiet", "idle-quiet", "daily-placed-quiet"):
        assert frozen[key][-1]["visible"] and not later[key][-1]["visible"]
    for key in ("manual-reset", "manual-new"):
        assert not later[key][-1]["visible"] and key not in changes
    assert changes == [
        "daily-quiet",
        "idle-quiet",
        "daily-idle-turn",
        "idle-daily-turn",
        "idle-assistant",
        "daily-placed-quiet",
        "idle-placed-turn",
        "daily-reset-then-compaction",
    ]
    for name, run in runs.items():
        assert set(run["sources"]) == set(PATHS)
        if name != "frozen":
            assert [f for f in PATHS if run["sources"][f] != runs["frozen"]["sources"][f]] == PATHS[
                :1
            ]
        results = sdk(cases, run["observations"])
        differences = [
            (key, n)
            for key, rows in results.items()
            for n, row in enumerate(rows, 1)
            if not row["sameRoleAndContent"]
        ]
        assert differences == [
            (key, n)
            for key in ("daily-placed-quiet", "idle-placed-turn")
            for n in ((1, 2) if name == "frozen" else (1,))
        ]
        run["sdkConsumingNativeBoundaries"] = results
    return {
        "cases": cases,
        "runs": runs,
        "changedScenarios": changes,
        "sdk": {
            "version": platform.python_version(),
            "packageTree": subprocess.check_output(
                ["git", "-C", ROOT, "rev-parse", "HEAD:memory_remains"], text=True
            ).strip(),
            "sources": {
                p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
                for p in (
                    "memory_remains/session_context.py",
                    "memory_remains/session_context_window.py",
                )
            },
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path, help="OpenClaw repository with all three Git objects")
    parser.add_argument("--node", default="node")
    args = parser.parse_args()
    binary = shutil.which(args.node)
    if not binary or not __debug__:
        parser.error("Use Python without -O and supply an available Node binary.")
    print(
        json.dumps(
            replay(args.repo.resolve(), str(Path(binary).resolve())), indent=2, ensure_ascii=True
        )
    )
