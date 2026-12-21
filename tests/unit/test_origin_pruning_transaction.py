"""A concurrent index publication must retain the promotion's original session facts."""
from contextlib import closing
from dataclasses import replace
import sqlite3

import pytest

from memory_remains.consolidation.markers import PROMOTION_MARKER_PREFIXES, format_promotion_marker
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    prune_memory_entry_origins,
)
from memory_remains.consolidation.store import memory_workspace_lock
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY as CORE,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY as NATIVE,
)


def _row(key, agent="main"):
    return MemoryEntryOrigin(key, agent, "source", f"agent:{agent}:source", "owner", 1234)


def _open(tmp_path, journal):
    path = tmp_path / "agent.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: path)
    ledger.record("main", [_row(k) for k in ("indexed", "drop", "retained", "diary")])
    ledger.record("other", [_row("drop", "other")])
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(f"PRAGMA journal_mode={journal}").fetchone()[0] == journal.lower()
        db.execute("CREATE TABLE memory_index_chunks (source TEXT, text TEXT)")
    return ledger, path


def _prune(root, ledger, identity=None):
    (root / "DREAMS.md").write_text(format_promotion_marker("diary", identity or NATIVE))
    with memory_workspace_lock(root):
        prune_memory_entry_origins(
            ledger, workspace_dir=root, agent_ids=["main", "main"],
            entry_keys=["indexed", "drop", "diary", "retained"], retained_entry_keys={"retained"},
            identity=identity,
        )


def _compete(ledger, monkeypatch, publish):
    original = ledger._open_write
    changed = []

    def before_transaction(agent):
        db = original(agent)
        try:
            publish(db)
            changed.append(agent)
        except BaseException:
            db.close()
            raise
        return db

    monkeypatch.setattr(ledger, "_open_write", before_transaction)
    return changed


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("prefix", sorted(PROMOTION_MARKER_PREFIXES))
@pytest.mark.parametrize("source", ["memory", "sessions"])
@pytest.mark.parametrize("timing", ["before", "during"])
def test_pruning_checks_the_committed_reference_in_its_own_transaction(
    tmp_path, monkeypatch, journal, prefix, source, timing
):
    ledger, path = _open(tmp_path, journal)

    def publish(_db):
        with closing(sqlite3.connect(path, timeout=0)) as other, other:
            other.execute("INSERT INTO memory_index_chunks VALUES (?, ?)", (source, f"<!-- {prefix}indexed -->"))

    if timing == "before":
        publish(None)
    else:
        changed = _compete(ledger, monkeypatch, publish)
    _prune(tmp_path, ledger)
    if timing == "during":
        assert changed == ["main"]
    expected = [_row("diary"), _row("retained")]
    if source == "memory":
        expected.insert(1, _row("indexed"))
    assert ledger.list("main") == expected
    assert ledger.list("other") == [_row("drop", "other")]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("identity", [NATIVE, CORE, replace(CORE, promotion_marker_prefix="local.%_:")])
def test_pruning_respects_the_selected_reader_and_holds_the_index_snapshot(
    tmp_path, monkeypatch, journal, identity
):
    ledger, path = _open(tmp_path, journal)
    competing = []

    def publish(db):
        foreign = NATIVE if identity != NATIVE else CORE
        text = format_promotion_marker("indexed", identity) + "\n" + format_promotion_marker("drop", foreign)
        with closing(sqlite3.connect(path, timeout=0)) as other, other:
            other.execute("INSERT INTO memory_index_chunks VALUES ('memory', ?)", (text,))

        def trace(sql):
            if "FROM memory_index_chunks" in sql:
                try:
                    with closing(sqlite3.connect(path, timeout=0)) as writer:
                        writer.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as exc:
                    competing.append(exc.sqlite_errorcode)
                else:
                    competing.append(None)

        db.set_trace_callback(trace)

    changed = _compete(ledger, monkeypatch, publish)
    _prune(tmp_path, ledger, identity)
    assert changed == ["main"] and competing == [sqlite3.SQLITE_BUSY]
    assert ledger.list("main") == [_row("diary"), _row("indexed"), _row("retained")]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_failed_index_recheck_keeps_all_lineage_and_releases_the_writer(tmp_path, monkeypatch, journal):
    ledger, path = _open(tmp_path, journal)
    before = ledger.list("main")

    def fail(_db):
        with closing(sqlite3.connect(path)) as other:
            other.execute("ALTER TABLE memory_index_chunks RENAME COLUMN text TO missing")

    with monkeypatch.context() as patch:
        changed = _compete(ledger, patch, fail)
        with pytest.raises(sqlite3.OperationalError):
            _prune(tmp_path, ledger)
    assert changed == ["main"] and ledger.list("main") == before
    with closing(sqlite3.connect(path, timeout=0)) as db:
        db.execute("ALTER TABLE memory_index_chunks RENAME COLUMN missing TO text")
    _prune(tmp_path, ledger)
    assert ledger.list("main") == [_row("diary"), _row("retained")]


def test_host_index_selection_stays_authoritative_and_explicit_deletion_stays_explicit(tmp_path):
    _, path = _open(tmp_path, "WAL")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO memory_index_chunks VALUES ('memory', ?)", (format_promotion_marker("drop", CORE),))
    calls = []
    ledger = MemoryEntryOriginLedger(lambda _: path, indexed_promotion_keys=lambda agent: calls.append(agent) or {"indexed"})
    _prune(tmp_path, ledger)
    assert calls == ["main"]
    assert ledger.list("main") == [_row("diary"), _row("indexed"), _row("retained")]
    assert ledger.delete("main", ["indexed"]) == 1


def test_fully_retained_or_absent_origins_need_no_writer(tmp_path, monkeypatch):
    path = tmp_path / "empty.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: path)
    _prune(tmp_path, ledger)
    assert not path.exists()
    ledger.record("main", [_row("indexed"), _row("drop")])
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE memory_index_chunks (source TEXT, text TEXT)")
        db.executemany("INSERT INTO memory_index_chunks VALUES ('memory', ?)",
                       [(format_promotion_marker(key, CORE),) for key in ("indexed", "drop")])
    monkeypatch.setattr(ledger, "_open_write", lambda _: pytest.fail("unnecessary writer"))
    _prune(tmp_path, ledger)
    assert ledger.list("main") == [_row("drop"), _row("indexed")]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("all_indexed", [True, False])
def test_pruning_rechecks_large_selections_even_when_every_key_becomes_indexed(
    tmp_path, monkeypatch, journal, all_indexed
):
    ledger, path = _open(tmp_path, journal)
    initial = ledger.list("main")
    selected = [f"key-{i:04}" for i in range(504)]
    ledger.record("main", [_row(key) for key in selected])
    keep = selected if all_indexed else [selected[0], selected[-1]]

    def publish(_db):
        with closing(sqlite3.connect(path, timeout=0)) as other, other:
            other.executemany(
                "INSERT INTO memory_index_chunks VALUES ('memory', ?)",
                [(format_promotion_marker(key, NATIVE),) for key in keep],
            )

    changed = _compete(ledger, monkeypatch, publish)
    with memory_workspace_lock(tmp_path):
        prune_memory_entry_origins(
            ledger, workspace_dir=tmp_path, agent_ids=["main"], entry_keys=selected, retained_entry_keys=set()
        )
    assert changed == ["main"]
    assert ledger.list("main") == sorted([*initial, *map(_row, keep)], key=lambda row: row.entry_key)
