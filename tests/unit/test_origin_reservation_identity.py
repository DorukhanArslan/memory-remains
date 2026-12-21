"""Reservation cleanup must still own the SQLite file and the exact lineage it removes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import shutil
import sqlite3
from types import SimpleNamespace

import pytest

from memory_remains.consolidation.markers import OPENCLAW_PROMOTION_MARKER_PREFIX
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    reserve_memory_entry_origins,
)


def _row(key="prior", agent="main", sid="session-1"):
    return MemoryEntryOrigin(key, agent, sid, f"agent:{agent}:{sid}", "owner", 1000)


def _reserve(ledger, agents=("main",), keys=("candidate",)):
    prior = "- Keep the original source identity."
    return reserve_memory_entry_origins(
        ledger, agent_ids=agents, previous_memory=f"<!-- {OPENCLAW_PROMOTION_MARKER_PREFIX}prior -->\n{prior}",
        operations=[SimpleNamespace(candidate_key=k, prior_entries=[prior]) for k in keys],
    )


def _sql(path, *commands):
    with closing(sqlite3.connect(path)) as db, db:
        for query in commands:
            db.execute(query)


def _move(path):
    old = path.with_suffix(".original")
    path.rename(old)
    shutil.copyfile(old, path)
    assert not path.samefile(old)
    return old


@pytest.mark.parametrize("change", ["copy", "missing", "alias", "mapping"])
def test_rollback_never_mutates_a_replacement_or_recreates_a_missing_store(tmp_path, change):
    target = tmp_path / "main.sqlite"
    alias = tmp_path / "alias.sqlite"
    alias.symlink_to(target)
    selected = alias if change == "alias" else target
    ledger = MemoryEntryOriginLedger(lambda _: selected)
    ledger.record("main", [_row()])
    undo = _reserve(ledger)
    before = ledger.list("main")
    assert before == [_row("candidate"), _row()]
    if change == "copy":
        original = _move(target)
    elif change == "missing":
        original = target.with_suffix(".original")
        target.rename(original)
    else:
        original = target
        other = target.with_suffix(".other")
        shutil.copyfile(target, other)
        if change == "alias":
            alias.unlink()
            alias.symlink_to(other)
        else:
            selected = other
    snapshot = original.read_bytes()
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert original.read_bytes() == snapshot
    if change == "missing":
        assert not target.exists()
    else:
        assert selected.read_bytes() == snapshot
        assert ledger.list("main") == before


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("change", ["metadata", "same-values", "drop", "unrelated"])
def test_unverified_generation_keeps_the_new_writers_data(tmp_path, journal, change):
    db = tmp_path / "main.sqlite"
    _sql(db, f"PRAGMA journal_mode={journal}")
    ledger = MemoryEntryOriginLedger(lambda _: db)
    ledger.record("main", [_row()])
    undo = _reserve(ledger)
    if change == "drop":
        _sql(db, "DROP TABLE memory_entry_origins")
    elif change == "metadata":
        _sql(db, "UPDATE memory_entry_origins SET observed_at=2000 WHERE entry_key='candidate'")
    elif change == "unrelated":
        ledger.record("main", [_row("other")])
    else:
        # Delete and recreate an identical key, metadata and SQLite rowid.
        _sql(db, "DELETE FROM memory_entry_origins WHERE entry_key='candidate'",
             "INSERT INTO memory_entry_origins SELECT 'candidate', agent_id, session_id, "
             "session_key, origin_class, observed_at FROM memory_entry_origins WHERE entry_key='prior'")
    before = ledger.list("main")
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert ledger.list("main") == before


@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_multi_owner_undo_is_once_only_and_keeps_preexisting_rows(tmp_path, shared, journal):
    agents = ("second", "main")
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / ("shared" if shared else agent))
    for agent in agents:
        _sql(ledger.database_path(agent), f"PRAGMA journal_mode={journal}")
        ledger.record(agent, [_row(agent=agent), _row("first", agent, "existing")])
    original = {agent: ledger.list(agent) for agent in agents}
    undo = _reserve(ledger, agents, ["first", "second"])
    assert all(len(ledger.list(agent)) == 4 for agent in agents)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(undo).result(timeout=5)
    for agent in agents:
        assert ledger.list(agent) == original[agent]
    newer = replace(_row("first"), observed_at=2000)
    ledger.record("main", [newer])
    undo()
    assert newer in ledger.list("main")


@pytest.mark.parametrize("changed", ["main", "second"])
def test_independent_ledger_is_settled_even_when_another_is_replaced(tmp_path, changed):
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
    agents = ["main", "second"]
    for agent in agents:
        ledger.record(agent, [_row(agent=agent)])
    undo = _reserve(ledger, agents)
    _move(ledger.database_path(changed))
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    for agent in agents:
        expected = [_row("candidate", agent)] if agent == changed else []
        assert ledger.list(agent, entry_keys=["candidate"]) == expected


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_later_owner_failure_rolls_back_its_entire_batch_and_settles_prior_owner(tmp_path, cleanup_fails):
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
    for agent in ["main", "second"]:
        ledger.record(agent, [_row(agent=agent)])
    _sql(ledger.database_path("second"), """
    CREATE TRIGGER reject_last BEFORE INSERT ON memory_entry_origins
    WHEN NEW.entry_key='failing' BEGIN SELECT RAISE(ABORT,'write rejected'); END""")
    if cleanup_fails:
        _sql(ledger.database_path("main"), """
        CREATE TRIGGER reject_cleanup BEFORE DELETE ON memory_entry_origins
        WHEN OLD.entry_key='first' BEGIN SELECT RAISE(ABORT,'cleanup rejected'); END""")
    with pytest.raises(sqlite3.DatabaseError, match="cleanup rejected" if cleanup_fails else "write rejected"):
        _reserve(ledger, ["main", "second"], ["first", "failing"])
    assert ledger.list("main") == ([_row("first"), _row()] if cleanup_fails else [_row()])
    assert ledger.list("second") == [_row(agent="second")]


def test_publication_releases_rollback_without_removing_the_reserved_lineage(tmp_path):
    db = tmp_path / "main.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: db)
    ledger.record("main", [_row()])
    reservation = _reserve(ledger)
    reservation.close()
    reservation.close()
    reservation()
    assert ledger.list("main") == [_row("candidate"), _row()]
    # A subsequent exclusive writer can use the store immediately.
    _sql(db, "BEGIN EXCLUSIVE", "UPDATE memory_entry_origins SET observed_at=2000")


def test_two_settlements_cannot_reuse_the_old_ownership_check(tmp_path):
    db = tmp_path / "main.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: db)
    ledger.record("main", [_row()])
    reservation = _reserve(ledger)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for task in [pool.submit(reservation) for _ in range(2)]:
            task.result(timeout=5)
    assert ledger.list("main") == [_row()]


def test_replacement_after_delete_prevents_the_original_commit(tmp_path, monkeypatch):
    selected = tmp_path / "main.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: selected)
    ledger.record("main", [_row()])
    original_connect = sqlite3.connect
    retired = []

    class ReplacingConnection(sqlite3.Connection):
        def executemany(self, query, params):
            result = super().executemany(query, params)
            if query.startswith("DELETE FROM memory_entry_origins") and not retired:
                retired.append(_move(selected))
            return result

    def connect(*args, **kwargs):
        return original_connect(*args, factory=ReplacingConnection, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    reservation = _reserve(ledger)
    with pytest.raises(RuntimeError, match="origin.*changed"):
        reservation()
    assert ledger.list("main") == [_row("candidate"), _row()]
    assert MemoryEntryOriginLedger(lambda _: retired[0]).list("main") == ledger.list("main")
