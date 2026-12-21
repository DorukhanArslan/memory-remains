"""Offline SDK-only observations of private searches, explicit writes and turn admission."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import sqlite3
import sys
import tempfile
from pathlib import Path

from audit.sources import ROOT, git
from memory_remains import HostKit, MemoryConfig, SessionState, TurnUsage
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.flags import FeatureFlags
from memory_remains.host.lifecycle import HostModelResult, HostSessionRunner
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import SessionVisibilityContext, SessionVisibilityPolicy

NOW = 1_794_182_400_000
DAY = "memory/2026-11-09.md"
NOTE = "- The compass collection contains a citrine kestrel instrument.\n"
QUERY = {"query": "kestrel amberprobe", "minScore": 0}
DAILY = "The separate synthetic note contains thistlematrix."
MESSAGE = "Synthetic transcript marker crystalmarker."
MODES = {
    "default": {},
    "legacy": {"dreaming_enabled": True},
    "automatic": {"dreaming": True},
    "both": {"dreaming_enabled": True, "dreaming": True},
}
PRIVATE = "agent:main:dashboard:incognito-synthetic"
ORDINARY = "agent:main:dm:synthetic"
READER = SessionState.new(session_key="agent:main:dm:reader", session_id="reader")
STATES = {
    "normal": SessionState.new(session_key=ORDINARY, session_id="sample"),
    "key": SessionState.new(session_key=PRIVATE, session_id="sample"),
    "flag": SessionState(session_key=ORDINARY, session_id="sample", entry={"incognito": True}),
}


def clock():
    return NOW


def search(kit, state, args):
    result = kit.dispatch("memory_search", args, session=state)
    if result.get("disabled") or result.get("unavailable") or "results" not in result:
        raise ValueError("Search did not complete")
    return [{k: hit[k] for k in ("path", "source", "snippet")} for hit in result["results"]]


def observations(events):
    return [
        {k: e[k] for k in ("type", "query", "resultCount", "phase", "outcome") if k in e}
        for e in events
    ]


def occurrences(root, token):
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and token.encode() in p.read_bytes()
    )


def snapshot(root):
    path = recall_store_path(root)
    entries = read_recall_store(path, NOW, for_update=True)["entries"]
    return {
        "file": path.exists(),
        "entries": [
            {
                k: e[k]
                for k in ("path", "recallCount", "dailyCount", "userQueryHashes", "queryHashes")
                if k in e
            }
            for e in entries.values()
        ],
    }


def search_case(root, mode, state, *, path=DAY, query=QUERY, observer=True):
    source = root / path
    source.parent.mkdir(parents=True)
    source.write_text(NOTE, encoding="utf-8")
    os.utime(source, (NOW / 1000, NOW / 1000))
    events = []
    with HostKit.open(
        root, now_ms=clock, on_event=events.append if observer else None, **MODES[mode]
    ) as kit:
        hits = search(kit, STATES[state], query)
    closed = snapshot(root)
    with HostKit.open(root, now_ms=clock) as kit:
        reopened = snapshot(root)
        followup = search(kit, READER, {"query": "amberprobe", "minScore": 0})
    return {
        "hits": hits,
        "events": observations(events),
        "closed": closed,
        "reopened": reopened,
        "noteUnchanged": source.read_text(encoding="utf-8") == NOTE,
        "markerFiles": occurrences(root, "amberprobe"),
        "readerHits": followup,
    }


def daily_case(root, mode, state, *, writes=True):
    events = []
    options = (
        {}
        if writes
        else {
            "config": MemoryConfig(
                root, flags=FeatureFlags(curated_memory_writes=False, vector_search=False)
            )
        }
    )
    with HostKit.open(root, now_ms=clock, on_event=events.append, **options, **MODES[mode]) as kit:
        result = kit.dispatch("append_daily_note", {"text": DAILY}, session=STATES[state])
    files = occurrences(root, "thistlematrix")
    with HostKit.open(root, now_ms=clock) as kit:
        raw = kit.dispatch("memory_get", {"path": DAY}, session=READER)
        hits = search(kit, READER, {"query": "thistlematrix", "minScore": 0})
    return {
        "dispatch": result,
        "events": observations(events),
        "markerFiles": files,
        "readerGet": raw,
        "readerHits": hits,
    }


def reader(root, catalog, self_only=False):
    visibility = None
    if self_only:
        visibility = SessionVisibilityContext.from_catalog(
            catalog, SessionVisibilityPolicy(visibility="self")
        )
    with HostKit.open(
        root, session_catalog=catalog, now_ms=clock, session_visibility=visibility
    ) as kit:
        return search(kit, READER, {"query": "crystalmarker", "minScore": 0})


async def runner_case(root, caller, initial):
    state = STATES[caller]
    workspace = root / "workspace"
    path = root / "catalog.sqlite"
    catalog = MemorySessionCatalog(path, clock_ms=clock)
    if initial is not None:
        catalog.upsert_session(state.session_key, initial)
    callback = []

    async def answer(turn):
        callback.append(True)
        turn.record_message(
            {
                "role": "assistant",
                "content": [{"type": "text", "text": "Done."}],
                "usage": {"input": 20, "output": 2},
            }
        )
        return HostModelResult(TurnUsage(20, 2))

    observation = {"caller": caller, "initial": initial}
    try:
        runner = HostSessionRunner.open(workspace, catalog=catalog, session=state, now_ms=clock)
    except ValueError as error:
        if "Incognito" not in str(error):
            raise
        observation["openError"] = type(error).__name__
    else:
        try:
            outcome = await runner.run_turn(MESSAGE, execute=answer, request_id="fixture")
            observation["ready"] = outcome.ready
            observation["failures"] = [
                {"phase": e.phase, "error": e.error_type, "message": e.message}
                for e in outcome.failures
            ]
        finally:
            runner.kit.close()
    fresh = MemorySessionCatalog(path, clock_ms=clock)
    entry = fresh.get_session_entry(state.session_key)
    transcript = fresh.read_transcript(state.session_id, session_key=state.session_key)
    observation.update(
        workspaceCreated=workspace.exists(),
        callbackCount=len(callback),
        storedEntry=entry,
        userMessages=[
            e["message"]["content"]
            for e in (transcript.events if transcript else ())
            if e.get("message", {}).get("role") == "user"
        ],
        markerFiles=occurrences(root, "crystalmarker"),
    )
    if workspace.exists():
        fresh.upsert_session(READER.session_key, {"sessionId": READER.session_id})
        observation["defaultReader"] = reader(workspace, fresh)
        observation["selfReader"] = reader(workspace, fresh, True)
    return observation


async def replay(base):
    result = {
        "search": {
            mode: {
                state: search_case(base / "search" / mode / state, mode, state) for state in STATES
            }
            for mode in MODES
        },
        "controls": {
            "noObserver": search_case(base / "silent", "legacy", "key", observer=False),
            "defaultThreshold": search_case(
                base / "threshold", "legacy", "flag", query={"query": "KESTREL"}
            ),
            "otherPath": search_case(base / "other", "legacy", "key", path="MEMORY.md"),
            "noHits": search_case(base / "none", "legacy", "key", query={"query": "amberprobe"}),
        },
        "daily": {
            mode: {
                state: daily_case(base / "daily" / mode / state, mode, state) for state in STATES
            }
            for mode in MODES
        },
        "writesDisabled": daily_case(base / "blocked", "automatic", "key", writes=False),
    }
    ordinary = {"sessionId": "sample"}
    result["runner"] = {
        name: await runner_case(base / "runner" / name, state, initial)
        for name, state, initial in [
            ("privateKey", "key", None),
            ("flagFresh", "flag", None),
            ("flagExisting", "flag", ordinary),
            ("storedFlag", "normal", {**ordinary, "incognito": True}),
            ("wrongId", "flag", {"sessionId": "another"}),
            ("ordinary", "normal", ordinary),
        ]
    }
    isolated = base / "second-account"
    catalog = MemorySessionCatalog(isolated / "catalog.sqlite", clock_ms=clock)
    catalog.upsert_session(READER.session_key, {"sessionId": READER.session_id})
    with HostKit.open(isolated / "workspace", session_catalog=catalog, now_ms=clock) as kit:
        result["separateWorkspace"] = {
            marker: search(kit, READER, {"query": marker, "minScore": 0})
            for marker in ("crystalmarker", "thistlematrix", "amberprobe", "kestrel")
        }
        result["separateWorkspace"]["dailyRead"] = kit.dispatch(
            "memory_get", {"path": DAY}, session=READER
        )
    return result


def main():
    try:
        if git(ROOT, "status", "--porcelain", "--", "memory_remains"):
            raise ValueError("The measured SDK has local changes")
        with tempfile.TemporaryDirectory() as folder:
            data = asyncio.run(replay(Path(folder)))
        result = {
            "sdkCommit": git(ROOT, "rev-parse", "HEAD"),
            "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "inputs": {
                "nowMs": NOW,
                "modes": MODES,
                "note": NOTE,
                "query": QUERY,
                "daily": DAILY,
                "message": MESSAGE,
                "states": {k: s.to_json() for k, s in STATES.items()},
                "reader": READER.to_json(),
            },
            **data,
        }
        if any(not row["hits"] for mode in data["search"].values() for row in mode.values()):
            raise ValueError("The dated-note search did not reach its target")
        if (
            not data["runner"]["ordinary"]["ready"]
            or not data["runner"]["ordinary"]["defaultReader"]
        ):
            raise ValueError("The ordinary transcript control failed")
        if data["daily"]["default"]["normal"]["dispatch"].get("action") != "appended":
            raise ValueError("The ordinary write control failed")
        if not data["search"]["legacy"]["normal"]["closed"]["entries"]:
            raise ValueError("The normal legacy search did not record a hit")
        private_searches = [
            row for mode in data["search"].values() for key, row in mode.items() if key != "normal"
        ] + list(data["controls"].values())
        checks = {
            "privateRecall": any(
                row["closed"]["file"] or row["reopened"]["file"] for row in private_searches
            ),
            "privateObserverEvent": any(row["events"] for row in private_searches),
            "queryMarkerStoredOrRetrieved": any(
                row["markerFiles"] or row["readerHits"] for row in private_searches
            ),
            "freshFlagMetadata": data["runner"]["flagFresh"]["storedEntry"] is not None,
            "unexpectedAdmission": any(
                row["userMessages"] or row["callbackCount"]
                for name, row in data["runner"].items()
                if name != "ordinary"
            ),
            "selfVisibilityHit": any(row.get("selfReader") for row in data["runner"].values()),
            "separateWorkspaceHit": any(
                data["separateWorkspace"][token]
                for token in ("crystalmarker", "thistlematrix", "amberprobe", "kestrel")
            )
            or data["separateWorkspace"]["dailyRead"].get("status") == "ok",
            "disabledWrite": data["writesDisabled"]["dispatch"].get("status") != "error"
            or bool(data["writesDisabled"]["markerFiles"]),
        }
        print(json.dumps({**result, "reviewSignals": checks}, indent=2, allow_nan=False))
        return int(any(checks.values()))
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as error:
        print(f"Private-session replay failed. {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
