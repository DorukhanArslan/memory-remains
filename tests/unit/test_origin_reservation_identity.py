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


def _adopt(path, call):
    ledger = MemoryEntryOriginLedger(lambda _: path)
    if call == "reserve":
        _reserve(ledger).close()
    else:
        assert ledger.record("main", [_row("candidate")]) == []


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("call", ["reserve", "record"])
@pytest.mark.parametrize("other_process", [True, False])
def test_duplicate_claim_protects_existing_lineage(tmp_path, journal, call, other_process):
    import multiprocessing

    db = tmp_path / "ledger.sqlite"
    _sql(db, f"PRAGMA journal_mode={journal}", "PRAGMA user_version=-19")
    ledger = MemoryEntryOriginLedger(lambda _: db)
    ledger.record("main", [_row()])
    _sql(db, """
    CREATE TRIGGER forbid_origin_update BEFORE UPDATE ON memory_entry_origins
    BEGIN SELECT RAISE(ABORT,'unexpected row update'); END""")
    undo = _reserve(ledger)
    with closing(sqlite3.connect(db)) as conn:
        schema = conn.execute("SELECT * FROM sqlite_schema").fetchall()
        original = conn.execute("SELECT rowid, * FROM memory_entry_origins").fetchall()
    if other_process:
        child = multiprocessing.get_context("spawn").Process(target=_adopt, args=(db, call))
        child.start()
        child.join(20)
        if child.is_alive():
            child.kill()
            child.join(5)
            pytest.fail("A second publisher could not adopt the lineage")
        assert child.exitcode == 0
    else:
        _adopt(db, call)
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert ledger.list("main") == [_row("candidate"), _row()]
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (-19,)
        assert conn.execute("SELECT * FROM sqlite_schema").fetchall() == schema
        assert conn.execute("SELECT rowid, * FROM memory_entry_origins").fetchall() == original


def test_owners_sharing_one_file_via_hardlinks_commit_and_undo_together(tmp_path):
    first = tmp_path / "main"
    second = tmp_path / "secondary"
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / agent)
    _sql(first, "PRAGMA journal_mode=DELETE")
    for agent in ("main", "secondary"):
        MemoryEntryOriginLedger(lambda _: first).record(agent, [_row(agent=agent)])
    second.hardlink_to(first)
    rollback = _reserve(ledger, ["secondary", "main"])
    for agent in ("main", "secondary"):
        assert ledger.list(agent) == [_row("candidate", agent), _row(agent=agent)]
    rollback()
    for agent in ("main", "secondary"):
        assert ledger.list(agent) == [_row(agent=agent)]


@pytest.mark.parametrize("include_sidecars", [True, False])
@pytest.mark.parametrize("other_journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("publication", ["idle", "reserve", "record", "independent"])
def test_idle_wal_does_not_replay_a_reservation_over_a_replacement(
    tmp_path, include_sidecars, other_journal, publication,
):
    db = tmp_path / "ledger.sqlite"
    other = tmp_path / "other.sqlite"
    retired = tmp_path / "retired.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: db)
    _sql(db, "PRAGMA journal_mode=WAL", "PRAGMA user_version=19")
    _sql(other, f"PRAGMA journal_mode={other_journal}", "PRAGMA user_version=921")
    ledger.record("main", [_row()])
    MemoryEntryOriginLedger(lambda _: other).record("main", [_row("survivor")])
    undo = _reserve(ledger)
    if publication == "independent":
        ledger.record("main", [_row("independent")])
    elif publication != "idle":
        _adopt(db, publication)
    initial = ledger.list("main")
    db.rename(retired)
    if include_sidecars:
        for suffix in ("-shm", "-wal"):
            previous = tmp_path / f"{db.name}{suffix}"
            if previous.exists():
                previous.rename(tmp_path / f"{retired.name}{suffix}")
    other.rename(db)
    ledger.record("main", [_row("newer")])
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert ledger.list("main") == [_row("newer"), _row("survivor")]
    prior = MemoryEntryOriginLedger(lambda _: retired)
    assert prior.list("main") == initial
    for path, version in ((db, 921), (retired, 19)):
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert conn.execute("PRAGMA user_version").fetchone() == (version,)


def test_wal_reader_can_hold_an_older_snapshot_while_publication_settles(tmp_path):
    db = tmp_path / "ledger.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: db)
    _sql(db, "PRAGMA journal_mode=WAL")
    ledger.record("main", [_row()])
    with closing(sqlite3.connect(db, isolation_level=None)) as reader:
        reader.execute("BEGIN")
        sql = "SELECT entry_key FROM memory_entry_origins ORDER BY entry_key"
        assert reader.execute(sql).fetchall() == [("prior",)]
        undo = _reserve(ledger)
        assert ledger.list("main") == [_row("candidate"), _row()]
        assert reader.execute(sql).fetchall() == [("prior",)]
        undo()
        assert ledger.list("main") == [_row()]


@pytest.mark.parametrize("active", [True, False])
def test_wal_hardlink_refuses_before_attaching_sidecars_or_writing(tmp_path, active):
    original = tmp_path / "source"
    alias = tmp_path / "alias"
    ledger = MemoryEntryOriginLedger(lambda _: original)
    _sql(original, "PRAGMA journal_mode=WAL")
    ledger.record("main", [_row()])
    alias.hardlink_to(original)
    with closing(sqlite3.connect(original, isolation_level=None)) as writer:
        if active:
            writer.execute("UPDATE memory_entry_origins SET observed_at=2000")
        before = {p.name: p.stat().st_size for p in tmp_path.iterdir()}
        with pytest.raises(RuntimeError, match="hardlinked.*WAL"):
            _reserve(MemoryEntryOriginLedger(lambda _: alias))
        assert {p.name: p.stat().st_size for p in tmp_path.iterdir()} == before
        assert writer.execute("SELECT entry_key, observed_at FROM memory_entry_origins").fetchall() == [
            ("prior", 2000 if active else 1000),
        ]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_new_hardlink_invalidates_pending_ownership(tmp_path, journal):
    path = tmp_path / "source"
    ledger = MemoryEntryOriginLedger(lambda _: path)
    _sql(path, f"PRAGMA journal_mode={journal}")
    ledger.record("main", [_row()])
    undo = _reserve(ledger)
    (tmp_path / "new-link").hardlink_to(path)
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert ledger.list("main") == [_row("candidate"), _row()]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_unrelated_duplicate_preserves_data_and_other_ledgers_still_settle(tmp_path, journal):
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / agent)
    agents = ["main", "second"]
    for agent in agents:
        _sql(ledger.database_path(agent), f"PRAGMA journal_mode={journal}")
        ledger.record(agent, [_row(agent=agent), _row("other", agent)])
    undo = _reserve(ledger, agents)
    assert ledger.record("main", [_row("other")]) == []
    with pytest.raises(RuntimeError, match="origin.*changed"):
        undo()
    assert ledger.list("main") == [_row("candidate"), _row("other"), _row()]
    assert ledger.list("second") == [_row("other", "second"), _row(agent="second")]


def test_large_wal_is_left_to_its_own_checkpoint_policy(tmp_path, monkeypatch):
    path = tmp_path / "origins"
    _sql(path, "PRAGMA journal_mode=WAL")
    ledger = MemoryEntryOriginLedger(lambda agent: path)
    ledger.record("main", [_row()])
    connect = sqlite3.connect
    trace = []

    def traced(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(trace.append)
        return db

    with closing(connect(path, isolation_level=None)) as writer:
        writer.execute("CREATE TABLE shared(data BLOB)")
        writer.execute("INSERT INTO shared VALUES(zeroblob(1500000))")
        monkeypatch.setattr(sqlite3, "connect", traced)
        undo = _reserve(ledger)
        assert not any("wal_checkpoint" in query for query in trace)
        undo()
        assert writer.execute("SELECT length(data) FROM shared").fetchone() == (1500000,)


@pytest.mark.parametrize("error", [PermissionError, sqlite3.OperationalError])
def test_checkpoint_error_reports_committed_status_and_keeps_undo_usable(tmp_path, monkeypatch, caplog, error):
    path = tmp_path / "ledger.sqlite"
    _sql(path, "PRAGMA journal_mode=WAL")
    connect = sqlite3.connect

    class FailingMaintenance(sqlite3.Connection):
        def execute(self, query, *args):
            if query.startswith("PRAGMA wal_checkpoint"):
                raise error("host-private checkpoint detail")
            return super().execute(query, *args)

    monkeypatch.setattr(
        sqlite3, "connect", lambda *args, **kwargs: connect(*args, factory=FailingMaintenance, **kwargs),
    )
    ledger = MemoryEntryOriginLedger(lambda _: path)
    assert ledger.record("main", [_row()]) == [_row()]
    undo = _reserve(ledger)
    assert ledger.list("main") == [_row("candidate"), _row()]
    undo()
    assert ledger.list("main") == [_row()]
    assert "origin transaction committed" in caplog.text
    assert "host-private" not in caplog.text


def test_rejected_claim_cannot_signal_publication_or_change_host_version(tmp_path, monkeypatch):
    path = tmp_path / "ledger.sqlite"
    _sql(path, "PRAGMA user_version=2147483647")
    ledger = MemoryEntryOriginLedger(lambda _: path)
    ledger.record("main", [_row()])
    undo = _reserve(ledger)
    original = sqlite3.connect

    def deny_header_write(action, first, second, *rest):
        if action == sqlite3.SQLITE_PRAGMA and first == "user_version" and second is not None:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def restricted(*args, **kwargs):
        db = original(*args, **kwargs)
        db.set_authorizer(deny_header_write)
        return db

    monkeypatch.setattr(sqlite3, "connect", restricted)
    with pytest.raises(sqlite3.DatabaseError):
        ledger.record("main", [_row("candidate")])
    assert ledger.list("main") == [_row("candidate"), _row()]
    undo()
    assert ledger.list("main") == [_row()]
    with closing(original(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2147483647,)
