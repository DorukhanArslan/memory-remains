"""Large selections must preserve exact membership across the origins and tombstone ledgers."""

from contextlib import closing
from dataclasses import replace
import sqlite3
from types import SimpleNamespace

import pytest

from memory_remains.consolidation.markers import OPENCLAW_PROMOTION_MARKER_PREFIX
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    prune_memory_entry_origins,
    read_owned_session_tombstones,
    reserve_memory_entry_origins,
)


def _row(key, sid, agent="main"):
    return MemoryEntryOrigin(key, agent, sid, None, "owner", 1000)


@pytest.fixture
def ledger(tmp_path):
    return MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")


@pytest.fixture
def small_limit(monkeypatch):
    connect = sqlite3.connect

    def limited(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 8)
        return db

    monkeypatch.setattr(sqlite3, "connect", limited)


@pytest.mark.parametrize("action", ["session_ids", "entry_keys", "tombstones", "prune", "delete"])
def test_filter_above_sqlite_bind_limit(ledger, tmp_path, action):
    # The pinned memory-entry-origins suite exercises each of these five paths.
    with closing(sqlite3.connect(":memory:")) as conn:
        limit = conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
    one = _row("kept", "session-1")
    three = _row("kept", "session-3")
    two = _row("pruned", "session-2")
    ledger.record("main", [one, three, two])
    ledger.record_session_tombstones("main", ["session-2"], created_at=1000)
    selected = [f"missing-{i}" for i in range(limit + 1)]
    if action == "session_ids":
        assert ledger.list("main", session_ids=["session-1", *selected]) == [one]
    elif action == "entry_keys":
        assert ledger.list("main", entry_keys=["pruned", *selected]) == [two]
    elif action == "tombstones":
        matches = ledger.list_session_tombstones("main", ["session-2", *selected])
        assert [row.session_id for row in matches] == ["session-2"]
    elif action == "prune":
        prune_memory_entry_origins(
            ledger, workspace_dir=tmp_path, agent_ids=["main"],
            entry_keys=["pruned", *selected], retained_entry_keys=set(),
        )
        assert ledger.list("main") == [one, three]
    else:
        assert ledger.delete("main", ["pruned"]) == 1
        assert ledger.delete("main", ["kept"], ["session-3", *selected]) == 1
        assert ledger.list("main") == [one]


@pytest.mark.parametrize("size", [2, 3, 7, 510])
@pytest.mark.parametrize("aliases", [False, True])
def test_combined_limit_retains_intersection_and_owners(ledger, small_limit, size, aliases):
    special = _row("a\0tail", "session\0\U0001f99e")
    second = _row("z", 'literal " \\ % _ ?')
    alias = _row("z", special.session_id, " Main ")
    other = replace(second, agent_id="main.")
    keep = [_row("a", special.session_id), _row("z", "session"), _row("z", "SESSION")]
    ledger.record("main", [second, *keep, special])
    ledger.record(alias.agent_id, [alias])
    ledger.record(other.agent_id, [other])
    missing = [f"absent-{i}" for i in range(size)]
    keys = [second.entry_key, *missing, special.entry_key, special.entry_key]
    sessions = [second.session_id, *missing, special.session_id, second.session_id]
    expected = [special, second, alias] if aliases else [special, second]
    assert ledger.list(
        "main", session_ids=sessions, entry_keys=keys, include_owner_aliases=aliases,
    ) == expected
    assert ledger.delete("main", keys, sessions, include_owner_aliases=aliases) == len(expected)
    assert ledger.delete("main", keys, sessions, include_owner_aliases=aliases) == 0
    assert set(ledger.list("main")) == set(keep)
    assert ledger.list(alias.agent_id) == ([] if aliases else [alias])
    assert ledger.list(other.agent_id) == [other]


def test_late_failure_undoes_the_entire_delete(ledger, small_limit):
    rows = [_row(f"id-{i:04d}", "session") for i in range(1200)]
    ledger.record("main", rows)
    with closing(sqlite3.connect(ledger.database_path("main"))) as db:
        db.execute("""
        CREATE TRIGGER reject_delete BEFORE DELETE ON memory_entry_origins
        WHEN OLD.entry_key='id-1199' BEGIN SELECT RAISE(ABORT,'delete rejected'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="delete rejected"):
        ledger.delete("main", [row.entry_key for row in rows], ["session"])
    assert ledger.list("main") == rows


def test_reservation_parent_selection_is_bounded(ledger, small_limit):
    source = _row("parent", "source")
    ledger.record("main", [source])
    operations = [SimpleNamespace(candidate_key=str(i), prior_entries=["- Original"]) for i in range(25)]
    undo = reserve_memory_entry_origins(
        ledger, agent_ids=["main"],
        previous_memory=f"<!-- {OPENCLAW_PROMOTION_MARKER_PREFIX}parent -->\n- Original",
        operations=operations,
    )
    assert len(ledger.list("main")) == 26
    undo()
    assert ledger.list("main") == [source]


def test_owned_tombstones_and_guarded_retries_respect_connection_limit(ledger, small_limit):
    ids = [f"session-{i:04d}" for i in range(600)] + ["session-0000\0tail"]
    assert ledger.record_session_tombstones_if_lineage_current(
        " Main ", ids, is_current=lambda _: True, created_at=10,
    )
    revision = ledger.index_revision("main")
    assert ledger.record_session_tombstones_if_lineage_current(
        "main", ids, is_current=lambda _: True, fence_existing=False, created_at=20,
    )
    selected = [*ids[1:], "missing"]
    expected = ledger.list_session_tombstones("main", selected)
    assert [r.session_id for r in expected] == sorted(ids[1:])
    assert {r.created_at for r in expected} == {10}
    assert {r.agent_id for r in expected} == {" Main "}
    db = ledger.database_path("main")
    assert set(read_owned_session_tombstones(db, "main", selected)) == set(expected)
    assert list(read_owned_session_tombstones(db, "other", selected)) == []
    assert ledger.index_revision("main") == revision


def test_absent_or_empty_selection_never_creates_or_changes_a_ledger(ledger, small_limit):
    many = ["missing"] * 512
    path = ledger.database_path("main")
    assert ledger.delete("main", many, many) == 0
    assert ledger.list("main", entry_keys=many) == []
    assert ledger.list_session_tombstones("main", many) == []
    assert not path.exists()
    ledger.record("main", [_row("id", "session")])
    before = path.read_bytes()
    assert ledger.delete("main", [], many) == 0
    assert ledger.delete("main", many, []) == 0
    assert ledger.delete("main", many, many) == 0
    assert ledger.list("main", session_ids=[], entry_keys=many) == []
    assert path.read_bytes() == before


def test_delete_uses_the_same_selection_for_read_and_write(ledger, monkeypatch):
    selected = _row("selected", "session")
    keep = _row("keep", "other")
    ledger.record("main", [selected, keep])
    keys = ["selected"]
    sessions = ["session"]
    writer = ledger._open_write

    def open_writer(agent):
        keys.append("keep")
        sessions.append("other")
        return writer(agent)

    monkeypatch.setattr(ledger, "_open_write", open_writer)
    assert ledger.delete("main", keys, sessions) == 1
    assert ledger.list("main") == [keep]


def test_guarded_delete_rejects_late_foreign_marker_without_partial_publication(ledger, small_limit):
    ids = [f"session-{i:04d}" for i in range(600)]
    assert ledger.record_session_tombstones("other", [ids[-1]], created_at=100) == 1
    revision = ledger.index_revision("main")
    before = ledger.list_session_tombstones("other")
    with pytest.raises(ValueError, match="another agent"):
        ledger.record_session_tombstones_if_lineage_current("main", ids, is_current=lambda _: True)
    assert ledger.list_session_tombstones("main") == []
    assert ledger.list_session_tombstones("other") == before
    assert ledger.index_revision("main") == revision


def test_repeated_owned_marker_spanning_bind_batches_is_yielded_once(ledger, small_limit):
    ledger.record_session_tombstones("main", ["id"], created_at=1000)
    selected = ["id", *(f"missing-{i}" for i in range(7)), "id"]
    assert list(read_owned_session_tombstones(ledger.database_path("main"), "main", selected)) == (
        ledger.list_session_tombstones("main", selected)
    )
