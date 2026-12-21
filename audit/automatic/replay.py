"""Exercise public automatic Dreaming in short-lived, isolated Python processes."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

from audit.sources import ROOT, git

HERE = Path(__file__).resolve().parent
FACT = "The Alder research team prefers copper notebooks for orchard field measurements."
QUERIES = (
    "Alder team",
    "Alder research",
    "orchard field",
    "copper notebooks",
    "prefers copper",
    "field measurements",
    "team prefers",
    "notebooks orchard",
    "copper field",
    "Alder orchard",
    "orchard measurements",
    "research team",
)
WAKE = "Alder"
ABRUPT = 23
PHASES = ("light", "rem", "deep")
COMPLETE = [phase + ":completed" for phase in PHASES]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def identity() -> dict:
    if git(
        ROOT,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        "memory_remains",
        "memory_core",
        "pyproject.toml",
        "uv.lock",
    ):
        raise ValueError("Measured SDK inputs have uncommitted changes")
    return {
        "commit": git(ROOT, "rev-parse", "HEAD"),
        "tree": git(ROOT, "rev-parse", "HEAD^{tree}"),
        "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
        "lockBlob": git(ROOT, "rev-parse", "HEAD:uv.lock"),
    }


def open_sdk(root: Path, observer, *, automatic=True, reindex=True):
    import memory_remains
    from memory_remains import FeatureFlags, Memory, MemoryConfig

    require(
        Path(memory_remains.__file__).resolve().parent == ROOT / "memory_remains",
        "Wrong SDK import",
    )
    return Memory.from_workspace(
        root,
        config=MemoryConfig(
            root, store_path=root / "audit.sqlite", flags=FeatureFlags(vector_search=False)
        ),
        dreaming=automatic,
        reindex=reindex,
        on_event=observer,
    )


def search(memory, query: str, *, durable=False):
    rows = memory.search(query)["results"]
    require(
        any(
            FACT in row["snippet"]
            and (
                row["path"] == "MEMORY.md"
                if durable
                else re.fullmatch(r"memory/\d{4}-\d{2}-\d{2}\.md", row["path"])
            )
            for row in rows
        ),
        "Expected search hit missing",
    )


def events(items: list) -> dict:
    return {
        "phases": [
            e["phase"] + ":" + e["outcome"] for e in items if e["type"] == "memory.dream.completed"
        ],
        "promotionEvents": sum(e["type"] == "memory.promotion.applied" for e in items),
        "recordedQueries": sorted(
            e["query"]
            for e in items
            if e["type"] == "memory.recall.recorded" and e["query"] in (*QUERIES, WAKE)
        ),
    }


def append(memory, *, blocked=False):
    result = memory.curator().append_daily_note(FACT)
    require(result.changed and result.action == "appended", "Daily note was not committed")
    require(bool(result.after_write_error) == blocked, "Unexpected post-write outcome")
    return {"action": result.action, "afterWriteError": bool(result.after_write_error)}


def concurrent(root: Path) -> dict:
    with open_sdk(root, None, automatic=False) as setup:
        append(setup)
    logs = [[], []]

    def observer(item):
        logs[0].append(item)
        if item["type"] == "memory.dream.completed" and item["phase"] == "light":
            raise RuntimeError("Synthetic observer failure")

    handles = [open_sdk(root, observer), open_sdk(root, logs[1].append)]
    barrier = threading.Barrier(2, timeout=8)

    def act(i):
        for query in QUERIES[i::2]:
            barrier.wait()
            search(handles[i], query)
        barrier.wait()
        handles[i].close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(act, range(2)))
    parts = [events(log) for log in logs]
    for i, part in enumerate(parts):
        require(
            part["phases"] == COMPLETE and part["recordedQueries"] == sorted(QUERIES[i::2]),
            "Lost events from concurrent handle",
        )
    promoted = sum(p["promotionEvents"] for p in parts)
    require(promoted == 1, "Expected one promotion")
    return {
        "phasesByHandle": [p["phases"] for p in parts],
        "promotionEvents": promoted,
        "recordedQueries": events(logs[0] + logs[1])["recordedQueries"],
    }


def child(stage: str, root: Path) -> dict:
    if stage == "concurrent":
        return concurrent(root)
    if stage == "search":
        with open_sdk(root, None, automatic=False, reindex=False) as memory:
            search(memory, WAKE, durable=True)
        return {"durableSearchHit": True}
    recorded = []
    before = time.monotonic()
    memory = open_sdk(root, recorded.append)
    result = {}
    if stage == "index-failure":
        db = root / "audit.sqlite"
        if db.is_file():
            db.rename(root / "initial.sqlite")
        db.mkdir()
        result["receipt"] = append(memory, blocked=True)
    elif stage in {"exit", "close", "rem-failure"}:
        result["receipt"] = append(memory)
        for query in QUERIES:
            search(memory, query)
        if stage == "rem-failure":
            reports = root / "memory/dreaming"
            reports.mkdir(exist_ok=True)
            (reports / "rem").write_text("Occupied by the synthetic fixture.", encoding="utf-8")
        require(
            time.monotonic() - before < 25 and not events(recorded)["phases"],
            "Initial batch window elapsed or a phase ran early",
        )
    elif stage == "wake":
        search(memory, WAKE)
    elif stage != "idle":
        raise ValueError("Unknown stage")
    if stage != "exit":
        memory.close()
    return {**result, **events(recorded)}


def persisted(root: Path) -> dict:
    recall = root / "memory/.dreams/short-term-recall.json"
    rows = list(json.loads(recall.read_bytes())["entries"].values()) if recall.exists() else []
    db = root / "audit.sqlite"
    indexed = None
    if db.is_file():
        connection = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
        try:
            require(
                connection.execute("PRAGMA quick_check").fetchall() == [("ok",)],
                "Damaged SQLite database",
            )
            indexed = connection.execute(
                "SELECT count(*) FROM chunks WHERE path='MEMORY.md' AND instr(text,?)>0", (FACT,)
            ).fetchone()[0]
        finally:
            connection.close()
    return {
        "dailyCopies": sum(
            p.read_text(encoding="utf-8").count(FACT)
            for p in (root / "memory").glob("????-??-??.md")
        ),
        "durableCopies": (root / "MEMORY.md").read_text(encoding="utf-8").count(FACT),
        "indexedDurableChunks": indexed,
        "reports": {k: len(list((root / "memory/dreaming" / k).glob("*.md"))) for k in PHASES},
        "recallRows": len(rows),
        "recalls": sum(r["recallCount"] for r in rows),
        "dailySignals": sum(r["dailyCount"] for r in rows),
        "queryDigests": len({h for r in rows for h in r["userQueryHashes"]}),
        "promotedRows": sum(bool(r.get("promotedAt")) for r in rows),
    }


_CHILD = """
import json, os, sys
from pathlib import Path
from audit.automatic.replay import ABRUPT, child
stage = sys.argv[1]
print(json.dumps(child(stage,Path(sys.argv[2]))),flush=True)
if stage == "exit":
    os._exit(ABRUPT)
"""


def run(root: Path, stage: str) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env.update(
        HOME=str(root.parent),
        USERPROFILE=str(root.parent),
        TZ="UTC",
        LANG="C.UTF-8",
        PYTHONIOENCODING="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", _CHILD, stage, str(root)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        timeout=60,
    )
    expected = ABRUPT if stage == "exit" else 0
    if proc.returncode != expected:
        raise ValueError(
            f"{stage} exit {proc.returncode}: {proc.stderr.decode(errors='replace')[-1000:]}"
        )
    result = json.loads(proc.stdout)
    if stage == "concurrent":
        require(
            b"Dreaming observer failed (RuntimeError)" in proc.stderr,
            "Observer fault not exercised",
        )
        result["observerWarning"] = True
    return {"stage": stage, "exit": proc.returncode, **result, "disk": persisted(root)}


def check_state(step: dict, n: int, promoted: int):
    disk = step["disk"]
    require(
        disk["dailyCopies"] == 1 and disk["recalls"] == disk["queryDigests"] == n,
        "Unexpected retained note or query evidence",
    )
    require(disk["durableCopies"] == disk["promotedRows"] == promoted, "Unexpected promotion")
    if step["stage"] != "index-failure":
        require(disk["indexedDurableChunks"] == promoted, "File and database disagree")


def replay() -> dict:
    sdk = identity()
    start = datetime.now(timezone.utc)
    traces = {}
    with tempfile.TemporaryDirectory(prefix="automatic-audit-") as temp:
        for name in (
            "close",
            "exit",
            "rem-failure",
            "index-failure",
            "concurrent-1",
            "concurrent-2",
            "concurrent-3",
        ):
            root = Path(temp).resolve() / name
            stage = "concurrent" if name.startswith("concurrent-") else name
            first = run(root, stage)
            traces[name] = [first]
            n = 0 if stage == "index-failure" else len(QUERIES)
            promoted = int(stage in ("close", "concurrent"))
            check_state(first, n, promoted)
            if stage != "concurrent":
                expected = {"close": COMPLETE, "rem-failure": ["light:completed", "rem:failed"]}
                require(first["phases"] == expected.get(stage, []), "Unexpected initial phases")
                require(
                    first["recordedQueries"] == sorted(QUERIES[:n]), "Unexpected initial recalls"
                )
            if not promoted:
                if stage == "rem-failure":
                    (root / "memory/dreaming/rem").rename(root / "displaced")
                elif stage == "index-failure":
                    (root / "audit.sqlite").rename(root / "displaced")
                    if (root / "initial.sqlite").is_file():
                        (root / "initial.sqlite").rename(root / "audit.sqlite")
                idle = run(root, "idle")
                check_state(idle, n, 0)
                require(
                    not idle["phases"] and idle["disk"]["reports"] == first["disk"]["reports"],
                    "Opening and closing alone started another batch",
                )
                awake = run(root, "wake")
                promoted = int(n > 0)
                check_state(awake, n + 1, promoted)
                require(
                    awake["phases"] == COMPLETE and awake["recordedQueries"] == [WAKE],
                    "New query did not finish a batch",
                )
                traces[name].extend([idle, awake])
            if promoted:
                reopened = run(root, "search")
                require(
                    reopened["disk"] == traces[name][-1]["disk"], "Read changed durable evidence"
                )
                traces[name].append(reopened)
    require(start.date() == datetime.now(timezone.utc).date(), "Run crossed a UTC day boundary")
    require(sdk == identity(), "SDK changed during replay")
    return {
        "sdk": sdk,
        "driverSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "started": start.isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.system(),
        "timezone": "UTC",
        "input": {"fact": FACT, "queries": list(QUERIES), "wake": WAKE},
        "traces": traces,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Compare observations to the archived PR 125 run"
    )
    args = parser.parse_args()
    try:
        current = replay()
        if not args.check:
            print(json.dumps(current, indent=2, allow_nan=False))
            return 0
        saved = json.loads((HERE / "observations.json").read_bytes())
        for key in ("input", "driverSha256", "timezone"):
            require(saved[key] == current[key], f"Changed replay input: {key}")
        old, new = saved["traces"], current["traces"]
        changed = sorted(k for k in set(old) | new.keys() if old.get(k) != new.get(k))
        print(json.dumps({"changed": changed, "sdk": current["sdk"], "baseline": saved["sdk"]}))
        return int(bool(changed))
    except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as e:
        print(f"Automatic replay failed: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
