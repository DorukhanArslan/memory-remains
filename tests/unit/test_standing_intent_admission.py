"""Wait for an actual SQLite writer before matching a pending reminder."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from threading import Event

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.standing_intents import IntentAudience


@pytest.mark.parametrize("explicit", [False, True], ids=["host-clock", "explicit-time"])
@pytest.mark.parametrize("release", [1500, 1999, 2000, 3000])
@pytest.mark.parametrize("cooling", [False, True], ids=["expiry", "cooldown"])
def test_match_time_after_waiting_for_writer(tmp_path, monkeypatch, explicit, release, cooling):
    now = 1500
    audience = IntentAudience("chat", "alice", "room")
    session = SessionState.new(session_key="agent:main:main", session_id="local")
    params = {
        "description": "Bring the blue notebook.",
        "triggerKeywords": ["calendar"],
        "cooldownSeconds": 1,
        "maxFires": 2,
    }
    if not cooling:
        params["expiresAt"] = "1970-01-01T00:00:02Z"

    with HostKit.open(tmp_path, now_ms=lambda: now) as kit:
        store = kit._intents
        store.create(params, audience, session.session_id, 1000)
        if cooling:
            assert store.match("calendar", audience, 1000)

        def match():
            if explicit:
                return bool(store.match("calendar", audience, 1500))
            return bool(kit.matching_reminders(session, "calendar", audience))

        waiting = Event()
        connect = sqlite3.connect

        def trace(statement):
            if statement == "BEGIN IMMEDIATE":
                waiting.set()

        def observe_writer(path, *args, **kwargs):
            db = connect(path, *args, **kwargs)
            if Path(path) == store.path:
                db.set_trace_callback(trace)
            return db

        with closing(connect(store.path)) as writer, ThreadPoolExecutor(max_workers=1) as pool:
            writer.execute("BEGIN IMMEDIATE")
            with monkeypatch.context() as patch:
                patch.setattr(sqlite3, "connect", observe_writer)
                worker = pool.submit(match)
                try:
                    assert waiting.wait(5) and not worker.done()
                    now = release
                finally:
                    writer.commit()
                matched = worker.result(timeout=5)
            row = writer.execute("SELECT status, fires, last_fired FROM intents").fetchone()

    timestamp = 1500 if explicit else release
    if cooling:
        assert matched == (timestamp >= 2000)
        assert row == (("done", 2, timestamp) if matched else ("fired", 1, 1000))
    else:
        assert matched == (timestamp < 2000)
        assert row == (("fired", 1, timestamp) if matched else ("expired", 0, None))
