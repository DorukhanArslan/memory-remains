"""Compare SEARCH-020 on a clean pin and a managed SDK workspace.

Keep actual search, indexing and SQLite writes. Only pause the publisher at
admission. Simulate a refused publication with a trigger on the test database.
Run with python -m audit.reviews.replay_reopen --upstream PATH.
"""

import argparse
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from unittest.mock import patch

from audit.sources import PIN, ROOT, git, verify
from equivalence.harness import _same_json, _validate_reference
from memory_remains import FeatureFlags, HostKit, MemoryConfig
from memory_remains.host import SessionState
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import resolve_memory_search_source_policy

BASE = Path(__file__).parent
FIXTURE = {
    "before": "CedarWitness OldMarker",
    "after": "CedarWitness FreshMarker",
    "mtime": 1794182400,
    "queries": {
        k: {"query": v, "minScore": 0, "maxResults": 5}
        for k, v in [
            ("witness", "CedarWitness"),
            ("before", "OldMarker"),
            ("after", "FreshMarker"),
        ]
    },
}


def native(upstream):
    node = Path(shutil.which("node") or "node").resolve()
    verify(upstream, PIN)
    reference = _validate_reference(upstream, node, PIN)
    if reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise RuntimeError("Run with the pinned release Node binary")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        work = root / "workspace"
        (work / "memory").mkdir(parents=True)
        (work / "fixture.json").write_text(json.dumps(FIXTURE))

        env = dict(
            HOME=tmp,
            OPENCLAW_STATE_DIR=str(root / "state"),
            PATH=str(node.parent) + os.pathsep + os.defpath,
            TZ="UTC",
            LANG="C.UTF-8",
            TMPDIR=tmp,
        )
        rows = json.loads(
            subprocess.check_output(
                [
                    node,
                    "--import=tsx",
                    "--input-type=module",
                    "-e",
                    (BASE / "reopen.probe.mjs").read_text(),
                    work,
                ],
                cwd=upstream,
                env=env,
                timeout=600,
            )
        )
        verify(upstream, PIN)
        return {"reference": reference, "fixture": FIXTURE, "upstream": rows}


SESSION = SessionState.new(session_key="agent:main:dm:fixture", session_id="fixture")
TRIGGER = "CREATE TRIGGER refusal BEFORE INSERT ON chunks BEGIN SELECT RAISE(ABORT,'fixture publication refused'); END;"


def set_note(work, key):
    note = work / "memory/note.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(FIXTURE[key])
    ts = FIXTURE["mtime"] + (60 if key == "after" else 0)
    os.utime(note, (ts, ts))


def execute(db_path, statement):
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute(statement)


def query(kit):
    observations = {}
    for name, args in FIXTURE["queries"].items():
        d = kit.dispatch("memory_search", args, session=SESSION)
        assert (
            isinstance(d.get("results"), list)
            and not d.get("disabled")
            and not d.get("unavailable")
        ), d
        observations[name] = {k: d[k] for k in ("results", "stale", "warning", "action") if k in d}
    status = kit.memory.store.status() if hasattr(kit.memory.store, "status") else {}
    return {
        **{k: status[k] for k in ("dirty", "lastSyncError") if k in status},
        "queries": observations,
    }


def managed(base, identity):
    work = base / "workspace"
    set_note(work, "before")
    config = MemoryConfig(work, flags=FeatureFlags(vector_search=False))
    policy = resolve_memory_search_source_policy(["memory"])

    def open_owner():
        catalog = MemorySessionCatalog(
            base / "catalog.sqlite", clock_ms=lambda: FIXTURE["mtime"] * 1000
        )
        return closing(
            ManagedHostSession.open(
                work,
                catalog=catalog,
                config=config,
                source_policy=policy,
                memory_publication="on-search",
                identity=identity,
                timezone="UTC",
                now_ms=lambda: FIXTURE["mtime"] * 1000,
            )
        )

    result = {}
    with open_owner() as initial:
        initial.store.reindex(initial.kit.memory.workspace, force=True)
        result["first"] = query(initial.kit)
    with open_owner() as control:
        result["reopenedUnchanged"] = query(control.kit)
        control.store.reindex(control.kit.memory.workspace)
        result["unchangedSettled"] = query(control.kit)
    set_note(work, "after")
    with open_owner() as owner:
        store = owner.store
        execute(store.path, TRIGGER)
        entered = [Event(), Event()]
        release = [Event(), Event()]

        def wait_job(expected):
            with store._condition:
                assert store._condition.wait_for(lambda: not store._memory_active, timeout=10)
            job = store.lifecycle_snapshot()["memoryPublication"]["jobs"][-1]
            assert job["state"] == expected, job

        # The first held job fails. Read again with its retry held, then let it commit.
        publish = store._run_memory_publication

        def hold(job, token):
            n = job["id"] - 1
            entered[n].set()
            assert release[n].wait(15)
            return publish(job, token)

        with patch.object(store, "_run_memory_publication", hold):
            try:
                result["reopenedChanged"] = query(owner.kit)
                assert entered[0].wait(10)
                result["pending"] = query(owner.kit)
                release[0].set()
                wait_job("failed")
                result["refusal"] = store.status()["lastSyncError"]
                assert "fixture publication refused" in result["refusal"]
                execute(store.path, "DROP TRIGGER refusal")
                result["failed"] = query(owner.kit)
                assert entered[1].wait(10)
                release[1].set()
                wait_job("completed")
                result["completed"] = query(owner.kit)
            finally:
                for e in release:
                    e.set()
    return result


def synchronous(base):
    work = base / "workspace"
    set_note(work, "before")
    result = {}
    with HostKit.open(work) as initial:
        db_path = initial.memory.store.path
        result["first"] = query(initial)
    with HostKit.open(work) as control:
        result["reopenedUnchanged"] = query(control)
    set_note(work, "after")
    execute(db_path, TRIGGER)
    admitted = Event()
    release = Event()
    reindex = SQLiteMemoryStore.reindex

    def hold(store, *args, **kwargs):
        admitted.set()
        assert release.wait(15)
        return reindex(store, *args, **kwargs)

    with (
        patch.object(SQLiteMemoryStore, "reindex", hold),
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        opened = executor.submit(HostKit.open, work)
        try:
            assert admitted.wait(10)
            result["pending"] = {"handleReturned": opened.done()}
        finally:
            release.set()
        try:
            opened.result(timeout=10).close()
        except sqlite3.IntegrityError as exc:
            result["failed"] = {"handleReturned": False, "error": str(exc)}
        else:
            raise AssertionError("Expected reopen to reject failed publication")
    execute(db_path, "DROP TRIGGER refusal")
    with HostKit.open(work) as recovered:
        result["completed"] = query(recovered)
    return result


def sdk():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        return {
            "compat": managed(base / "compat", OPENCLAW_COMPAT_RUNTIME_IDENTITY),
            "python": managed(base / "python", MEMORY_REMAINS_RUNTIME_IDENTITY),
            "synchronous": synchronous(base / "sync"),
        }


STAGES = (
    "first",
    "reopenedUnchanged",
    "unchangedSettled",
    "reopenedChanged",
    "pending",
    "failed",
    "completed",
)
REQUIRED = ("pending", "failed", "completed")
DIRTY = ("reopenedChanged", "pending", "failed")
ERROR = "fixture publication refused"
FAILURE = "Memory index is stale: fixture publication refused. Search results may be incomplete."
PENDING = "Memory index has pending updates. Results use the last published index."


def check(pin, samples):
    assert pin["fixture"] == FIXTURE
    assert pin["reference"]["commit"] == PIN["commit"]
    assert pin["reference"]["nodeVersion"] == "v" + PIN["releaseNode"]
    upstream = pin["upstream"]
    sync = samples["synchronous"]
    assert set(sync) == {"first", "reopenedUnchanged", "pending", "failed", "completed"}
    assert sync["pending"] == {"handleReturned": False}
    assert sync["failed"] == {"handleReturned": False, "error": ERROR}
    comparison = {}
    for mode, records in (
        ("upstream", upstream),
        ("compat", samples["compat"]),
        ("python", samples["python"]),
    ):
        assert records["refusal"] == ERROR
        assert set(records) == set(STAGES) | {"refusal"}
        for stage in STAGES:
            status = records[stage]
            dirty = stage in DIRTY or stage == "reopenedUnchanged" and mode == "upstream"
            assert status["dirty"] is dirty
            assert status.get("lastSyncError") == (ERROR if stage == "failed" else None)
            expected = "after" if stage == "completed" else "before"
            assert set(status["queries"]) == set(FIXTURE["queries"])
            for name, row in status["queries"].items():
                oracle = upstream[stage]["queries"][name]
                # Neither runtime may return a stale row while claiming recovery.
                assert _same_json(row["results"], oracle["results"]), (mode, stage, name)
                if name in ("witness", expected):
                    (hit,) = row["results"]
                    assert hit["path"] == "memory/note.md"
                    assert hit["snippet"].splitlines()[0] == FIXTURE[expected]
                else:
                    assert not row["results"]
                if dirty:
                    assert row["stale"] is True
                    assert row["warning"] == (FAILURE if stage == "failed" else PENDING)
                    if mode == "python":
                        assert row["action"].endswith("SQLiteMemoryStore.reindex(workspace).")
                    else:
                        assert "openclaw memory status --index --agent main" in row["action"]
                else:
                    assert not set(row).intersection(("stale", "warning", "action"))
                if mode == "compat":
                    different = sorted(
                        k for k in set(row) | set(oracle) if row.get(k) != oracle.get(k)
                    )
                    assert different == (
                        ["action", "stale", "warning"] if stage == "reopenedUnchanged" else []
                    )
                    comparison[f"{stage}/{name}"] = different
            if mode == "compat" and stage in ("first", "reopenedUnchanged", "completed"):
                assert _same_json(sync[stage].get("queries"), status["queries"]), stage
    return {
        "fullResultMatches": len(comparison),
        "exactBarrierMatches": sum(
            not v for k, v in comparison.items() if k.split("/")[0] in REQUIRED
        ),
        "allPhaseEnvelopeMatches": sum(not v for v in comparison.values()),
        "diagnosticDifferences": {k: v for k, v in comparison.items() if v},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--upstream", type=Path, help="Clean OpenClaw v2026.12.4 checkout")
    inputs.add_argument("--pin", type=Path, help="Reuse only the native capture")
    args = parser.parse_args()
    if not __debug__:
        raise ValueError("Assertions must be active")
    if git(ROOT, "status", "--porcelain", "--", "memory_remains", "equivalence"):
        raise ValueError("Run against committed SDK and reference sources")
    pin = json.loads(args.pin.read_text()) if args.pin else native(args.upstream.resolve())
    samples = sdk()
    result = check(pin, samples)
    print(
        json.dumps(
            {
                "sdkCommit": git(ROOT, "rev-parse", "HEAD"),
                "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
                "python": platform.python_version(),
                "sqlite": sqlite3.sqlite_version,
                "nativeReplayed": bool(args.upstream),
                "checks": result,
                "reference": pin["reference"],
                "fixture": pin["fixture"],
                "upstream": pin["upstream"],
                "sdk": samples,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
