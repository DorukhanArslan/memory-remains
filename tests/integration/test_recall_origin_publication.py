"""Verify direct session recall through real forget, reopen and publication failures."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from threading import Event

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import recall
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.store import read_recall_store, recall_store_path

NOW = 1797076800000


def _hit(agent, line):
    return {
        "source": "memory",
        "path": "memory/2026-12-12.md",
        "startLine": line,
        "endLine": line,
        "score": 0.8,
        "snippet": f"Preference {line}.",
        "sessionOrigin": {"agentId": agent, "sessionId": "shared-id"},
    }


def _record(config, ledger, hits, events):
    return recall.record_short_term_recalls(
        config=config, origins=ledger, query="preferences", results=hits,
        now_ms=NOW, on_event=events.append,
    )


@pytest.mark.parametrize("initially_bound", [True, False])
def test_unbound_retry_after_forget_cannot_restore_an_entry(tmp_path, initially_bound):
    config = MemoryConfig(workspace_dir=tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    target, independent = _hit("main", 1), _hit("main", 2)
    del independent["sessionOrigin"]
    count = _record(config, ledger if initially_bound else None, [target, independent], [])
    assert count == 1 + int(initially_bound)
    report = forget_memory_entries(
        config=config, origins=ledger, agent_id="main", session_ids=["shared-id"], now_ms=NOW,
    )
    assert report.artifacts["originRows"] == report.artifacts["shortTermEntries"] == int(initially_bound)
    store = recall_store_path(tmp_path)
    snapshot = store.read_bytes()
    reopened = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    for binding in (reopened, None):
        events = []
        assert _record(config, binding, [target, {**target, "path": "USER.md"}], events) == 0
        assert not events and store.read_bytes() == snapshot
    entry, = read_recall_store(store, NOW)["entries"].values()
    assert entry["snippet"] == independent["snippet"] and entry["recallCount"] == 1


@pytest.mark.parametrize("shared_database", [False, True])
def test_forget_between_scan_and_publication_filters_only_the_selected_owner(
    tmp_path, monkeypatch, shared_database,
):
    config = MemoryConfig(workspace_dir=tmp_path)
    target, survivor = _hit("alpha", 1), _hit("beta", 2)

    def open_ledger():
        return MemoryEntryOriginLedger(
            lambda agent: tmp_path / ("shared.sqlite" if shared_database else f"{agent}.sqlite")
        )

    assert _record(config, open_ledger(), [target, survivor], []) == 2
    scanned, resume = Event(), Event()
    lock = recall.memory_workspace_lock

    @contextmanager
    def pause_before_lock(workspace):
        scanned.set()
        assert resume.wait(15)
        with lock(workspace):
            yield

    # The paused snapshot contains an eligible hit and a skipped observation
    # for the same session. Neither may survive a completed forget.
    stale = [target, {**target, "path": "USER.md"}, survivor]
    events = []
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as worker:
        patch.setattr(recall, "memory_workspace_lock", pause_before_lock)
        pending = worker.submit(_record, config, open_ledger(), stale, events)
        try:
            assert scanned.wait(15)
            report = forget_memory_entries(
                config=config, origins=open_ledger(), agent_id="alpha",
                session_ids=["shared-id"], now_ms=NOW,
            )
            assert report.artifacts["shortTermEntries"] == report.artifacts["originRows"] == 1
        finally:
            resume.set()
        assert pending.result(timeout=15) == 1

    assert [event["type"] for event in events] == ["memory.recall.recorded"]
    assert [row["startLine"] for row in events[0]["results"]] == [2]
    reopened = open_ledger()
    assert [row.session_id for row in reopened.list_session_tombstones("alpha")] == ["shared-id"]
    assert not reopened.list("alpha") and not reopened.list_session_tombstones("beta")
    store = recall_store_path(tmp_path)
    entries = read_recall_store(store, NOW)["entries"]
    (origin,) = reopened.list("beta")
    assert origin.session_id == "shared-id" and list(entries) == [origin.entry_key]
    retained = entries[origin.entry_key]
    assert retained["snippet"] == survivor["snippet"] and retained["recallCount"] == 2
    before = store.read_bytes()
    events.clear()
    assert _record(config, reopened, [target], events) == 0
    assert store.read_bytes() == before and not events


def test_second_owner_ledger_failure_keeps_prior_recall_and_retry_counts(tmp_path):
    config = MemoryConfig(workspace_dir=tmp_path)
    database = tmp_path / "origins.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: database)
    first, second = _hit("alpha", 1), _hit("beta", 2)
    assert _record(config, ledger, [first], []) == 1
    store = recall_store_path(tmp_path)
    before = store.read_bytes()
    events = []
    with closing(sqlite3.connect(database)) as db:
        db.execute(
            "CREATE TRIGGER refuse_beta BEFORE INSERT ON memory_entry_origins "
            "WHEN NEW.agent_id='beta' BEGIN SELECT RAISE(ABORT, 'origin refused'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="origin refused"):
            _record(config, ledger, [first, second], events)
        assert not events and store.read_bytes() == before
        assert not ledger.list("beta")
        db.execute("DROP TRIGGER refuse_beta")

    reopened = MemoryEntryOriginLedger(lambda _: database)
    assert _record(config, reopened, [first, second], events) == 2
    entries = read_recall_store(store, NOW)["entries"]
    assert len(entries) == 2 and len(events) == 1
    for agent, expected in [("alpha", 2), ("beta", 1)]:
        (row,) = reopened.list(agent)
        assert entries[row.entry_key]["recallCount"] == expected
