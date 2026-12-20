"""UP-23. Forget must plan a single index generation without retaining unrelated text."""

from __future__ import annotations

import sqlite3
import tracemalloc
from contextlib import closing
from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import IndexPlan, plan_memory_index, purge_memory_index
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace

INSERT_CHUNK = (
    "INSERT INTO chunks(id,path,source,text,start_line,end_line,embedding) "
    "VALUES (?,?,?,?,1,1,'[]')"
)
TARGET = "sessions/main/target.jsonl"


@pytest.fixture
def store(tmp_path: Path) -> SQLiteMemoryStore:
    return SQLiteMemoryStore(MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite"), None)


def _plan(store, *, db=None, matches=lambda text: "target" in text):
    return plan_memory_index(
        store,
        db=db,
        agent_id="main",
        changed_paths=set(),
        removed_paths=set(),
        session_ids={"target"},
        excluded_session_ids=set(),
        matches_memory=matches,
    )


@pytest.mark.parametrize("source", ["memory", "sessions"])
def test_unrelated_text_and_long_paths_are_streamed(store, source):
    # Make either an eager chunk scan or an eager paths_fts scan exceed the budget.
    prefix = "retained/" + "p" * 1200
    text = "z" * 4096
    with closing(store.connect()) as db, db:
        db.executemany(INSERT_CHUNK, ((str(i), f"{prefix}/{i}", source, text) for i in range(1024)))
        db.execute(INSERT_CHUNK, ("hit", TARGET, "sessions", "selected"))
        db.execute("INSERT INTO paths_fts SELECT path,source FROM chunks")
        db.execute("INSERT INTO chunks_fts VALUES ('hit', 'selected')")

    already_tracing = tracemalloc.is_tracing()
    if not already_tracing:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        baseline = tracemalloc.get_traced_memory()[0]
        plan = _plan(store)
        peak = tracemalloc.get_traced_memory()[1] - baseline
    finally:
        if not already_tracing:
            tracemalloc.stop()
    assert plan == IndexPlan([("hit", TARGET, "sessions")], [(TARGET, "sessions")], 1, 0, True)
    assert peak < 1024**2


@pytest.mark.parametrize("selected", [False, True])
def test_late_match_selects_earlier_chunks_and_preserves_source_multiplicity(store, selected):
    shared = "memory/shared.md"
    excluded = "sessions/main/excluded.jsonl"
    rows = [
        ("early", shared, "memory", "unrelated"),
        ("excluded", excluded, "sessions", "transcript"),
        ("other", "memory/other.md", "memory", "unrelated"),
        ("mixed", shared, "sessions", "transcript"),
        ("changed", "MEMORY.md", "memory", "rewritten"),
        ("last", shared, "memory", "target"),
    ]
    paths = [
        (shared, "sessions"),
        (shared, "memory"),
        (shared, "sessions"),
        (excluded, "sessions"),
        ("removed.md", "memory"),
    ]
    changed = {"MEMORY.md"}
    with closing(store.connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        # A covering index must not reorder the returned metadata by path.
        db.execute("CREATE INDEX by_path ON chunks(path,source,id)")
        db.executemany(INSERT_CHUNK, rows)
        db.executemany("INSERT INTO paths_fts VALUES (?, ?)", paths)
        db.execute("INSERT INTO chunks_fts SELECT id,text FROM chunks")
        db.execute("INSERT INTO chunks_fts VALUES ('early', 'duplicate')")
        plan = plan_memory_index(
            store,
            db=db,
            agent_id="main",
            changed_paths=changed,
            removed_paths={"removed.md"},
            session_ids={"target"} if selected else set(),
            excluded_session_ids={"excluded"},
            matches_memory=lambda text: text == "target",
        )
        assert db.in_transaction
        db.rollback()
    assert store.count_chunks() == 0
    assert changed == {"MEMORY.md"}
    expected = [0, 1, 3, 4, 5] if selected else [0, 3, 4, 5]
    assert plan == IndexPlan(
        [rows[i][:3] for i in expected],
        [paths[i] for i in ([0, 2, 3, 4] if selected else [0, 2, 4])],
        len(expected) + 1,
        0,
        selected,
    )


def test_large_session_batches_count_and_purge_without_decoding_transcripts(store, monkeypatch):
    connect = store.connect
    with closing(connect()) as db, db:
        db.executemany(
            INSERT_CHUNK, ((str(i), TARGET, "sessions", "transcript") for i in range(1001))
        )
        db.execute(INSERT_CHUNK, ("keep", "sessions/main/keep.jsonl", "sessions", "transcript"))
        db.execute("INSERT INTO paths_fts SELECT DISTINCT path,source FROM chunks")
        db.execute("INSERT INTO chunks_fts SELECT id,text FROM chunks")

    def decode(value: bytes) -> str:
        assert value != b"transcript"
        return value.decode()

    def limited_connection():
        db = connect()
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 500)
        db.text_factory = decode
        return db

    monkeypatch.setattr(store, "connect", limited_connection)
    plan = _plan(store)
    assert plan == IndexPlan(
        [(str(i), TARGET, "sessions") for i in range(1001)], [(TARGET, "sessions")], 1001, 0, True
    )
    assert purge_memory_index(store, plan)
    with closing(connect()) as db:
        assert list(db.execute("SELECT id FROM chunks")) == [("keep",)]
        assert list(db.execute("SELECT id FROM chunks_fts")) == [("keep",)]
        assert list(db.execute("SELECT path FROM paths_fts")) == [("sessions/main/keep.jsonl",)]


def test_preview_reads_one_snapshot_during_index_publication(store, tmp_path):
    workspace = MemoryWorkspace(tmp_path)
    note = tmp_path / "MEMORY.md"
    note.write_text("A note about the target session.\n", encoding="utf-8")
    assert store.reindex(workspace, force=True) == 1
    with closing(store.connect()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        original = db.execute("SELECT id,path,source FROM chunks").fetchone()

    def publish_during_scan(text):
        assert "target" in text
        note.write_text("A replacement note without the old session.\n", encoding="utf-8")
        assert store.reindex(workspace, force=True) == 1
        return True

    assert _plan(store, matches=publish_during_scan) == IndexPlan([original], [], 1, 0, True)
    assert _plan(store) == IndexPlan(purge_cache=True)


def test_failed_scan_releases_its_snapshot_on_a_borrowed_connection(store):
    def fail(text):
        raise ValueError("interrupted scan")

    with closing(store.connect()) as db:
        db.execute(INSERT_CHUNK, ("hit", "MEMORY.md", "memory", "target"))
        db.commit()
        if hasattr(db, "autocommit"):  # Python 3.12+
            db.autocommit = True
        with pytest.raises(ValueError, match="interrupted scan"):
            _plan(store, db=db, matches=fail)
        assert not db.in_transaction
        assert _plan(store, db=db).chunks == [("hit", "MEMORY.md", "memory")]
        assert not db.in_transaction
