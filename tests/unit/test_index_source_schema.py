"""The SDK may replace only its own six-field source rows."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import IndexPlan, plan_memory_index, purge_memory_index
from memory_remains.flags import FeatureFlags
from memory_remains.index.identity import INDEX_SOURCES_TABLE
from memory_remains.index.publication import PreparedIndexRevision
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


_FIELDS = (
    "path TEXT NOT NULL, source TEXT NOT NULL, hash TEXT NOT NULL, "
    "mtime REAL NOT NULL, size INTEGER NOT NULL, chunk_count INTEGER NOT NULL"
)
_KEY = ", PRIMARY KEY (source, path)"
_ERROR = f"Unsupported SQLite source table {INDEX_SOURCES_TABLE}"


def _config(root):
    (root / "MEMORY.md").write_text("Durable cedar memory.")
    return MemoryConfig(
        workspace_dir=root, store_path=root / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )


def _published(root):
    store = SQLiteMemoryStore(_config(root), None)
    store.reindex(MemoryWorkspace(root))
    return store


def _extend(store):
    with closing(store.connect()) as db, db:
        db.execute(f"ALTER TABLE {INDEX_SOURCES_TABLE} ADD COLUMN unexpected TEXT")
        db.execute(f"UPDATE {INDEX_SOURCES_TABLE} SET unexpected = 'preserve me'")


@pytest.mark.parametrize("definition", [
    _FIELDS + ", unexpected TEXT" + _KEY,
    _FIELDS + ", unexpected TEXT AS (path)" + _KEY,
    _FIELDS.replace("hash TEXT NOT NULL", "digest TEXT NOT NULL") + _KEY,
    _FIELDS.replace("hash TEXT NOT NULL, ", "") + _KEY,
    _FIELDS.replace("hash TEXT NOT NULL", "hash TEXT") + _KEY,
    _FIELDS.replace("mtime REAL", "mtime BLOB") + _KEY,
    _FIELDS.replace("source TEXT", "source TEXT COLLATE NOCASE") + _KEY,
    _FIELDS + ", PRIMARY KEY (path)",
    _FIELDS,
])
def test_incompatible_source_schema_refused_before_initialization(tmp_path, definition):
    config = _config(tmp_path)
    with closing(sqlite3.connect(config.store_path)) as db:
        db.execute(f"CREATE TABLE {INDEX_SOURCES_TABLE} ({definition})")
    before = config.store_path.read_bytes()
    with pytest.raises(RuntimeError, match=_ERROR):
        SQLiteMemoryStore(config, None)
    assert config.store_path.read_bytes() == before


@pytest.mark.parametrize("action", ["reopen", "full", "selected", "plan", "purge"])
def test_extended_published_sources_survive_removal(tmp_path, action):
    store = _published(tmp_path)
    _extend(store)
    before = store.path.read_bytes()
    (tmp_path / "MEMORY.md").unlink()
    workspace = MemoryWorkspace(tmp_path)
    with pytest.raises(RuntimeError, match=_ERROR):
        if action == "reopen":
            SQLiteMemoryStore(store.config, None)
        elif action == "full":
            store.reindex(workspace, force=True)
        elif action == "selected":
            store.reindex_sources(workspace, sources={"memory"}, paths={"MEMORY.md"})
        elif action == "plan":
            plan_memory_index(
                store, agent_id="main", changed_paths=set(), removed_paths={"MEMORY.md"},
                session_ids=set(), excluded_session_ids=set(), matches_memory=lambda _: False,
            )
        else:
            purge_memory_index(store, IndexPlan(sources=[("MEMORY.md", "memory")]))
    assert store.path.read_bytes() == before
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT unexpected FROM {INDEX_SOURCES_TABLE}").fetchall() == [
            ("preserve me",)
        ]


def _change_schema(db, change):
    if change == "extension":
        db.execute(f"ALTER TABLE {INDEX_SOURCES_TABLE} ADD COLUMN unexpected TEXT")
    elif change == "shadow":
        db.execute(f"CREATE TEMP TABLE {INDEX_SOURCES_TABLE} AS SELECT * FROM main.{INDEX_SOURCES_TABLE}")
    else:
        db.execute(f"DROP TABLE {INDEX_SOURCES_TABLE}")


@pytest.mark.parametrize("change", ["extension", "shadow", "missing"])
def test_prepared_replacement_checks_the_writer_schema(tmp_path, change):
    store = _published(tmp_path)
    before = store.read_published_index()

    with pytest.raises(RuntimeError, match=_ERROR):
        store.publish_prepared_index(
            PreparedIndexRevision((), "{}"), store.index_revision(),
            on_begin=lambda db: _change_schema(db, change),
        )
    assert store.read_published_index() == before


@pytest.mark.parametrize("definition", [
    None,
    f"({_FIELDS}{_KEY})",
    f"({_FIELDS}, PRIMARY KEY(path, source)) WITHOUT ROWID",
    "(source TEXT NOT NULL, path TEXT NOT NULL, hash TEXT NOT NULL, "
    "mtime REAL NOT NULL, chunk_count INTEGER NOT NULL, size INTEGER NOT NULL, "
    "PRIMARY KEY (source, path))",
])
def test_legacy_and_reordered_sources_publish_by_name(tmp_path, definition):
    config = _config(tmp_path)
    with closing(sqlite3.connect(config.store_path)) as db:
        # Older SQLite stores can predate the private source table.
        db.execute("CREATE TABLE unrelated (value TEXT)")
        if definition:
            db.execute(f"CREATE TABLE {INDEX_SOURCES_TABLE} {definition}")
    workspace = MemoryWorkspace(tmp_path)
    store = SQLiteMemoryStore(config, None)
    for selected, text in [(False, "Cedar"), (True, "Pine")]:
        (tmp_path / "MEMORY.md").write_text(text)
        if not selected:
            store.reindex(workspace, force=True)
        else:
            store.reindex_sources(workspace, sources={"memory"}, paths={"MEMORY.md"})
        store = SQLiteMemoryStore(config, None)
        with closing(store.connect()) as db:
            assert db.execute(
                f"SELECT source, path, size, chunk_count FROM {INDEX_SOURCES_TABLE}"
            ).fetchall() == [("memory", "MEMORY.md", len(text), 1)]
        assert store.read_published_index()["chunks"][0]["text"] == text


def test_source_view_does_not_authorize_initialization(tmp_path):
    config = _config(tmp_path)
    with closing(sqlite3.connect(config.store_path)) as db:
        db.execute(f"CREATE VIEW {INDEX_SOURCES_TABLE} AS SELECT 1 AS source")
    before = config.store_path.read_bytes()
    with pytest.raises(RuntimeError, match=_ERROR):
        SQLiteMemoryStore(config, None)
    assert config.store_path.read_bytes() == before


def test_reopen_checks_pending_wal_schema_without_checkpointing(tmp_path):
    store = _published(tmp_path)
    target = tmp_path / "copy.sqlite"
    wal = Path(f"{target}-wal")
    with closing(store.connect()) as db:
        db.execute("PRAGMA journal_mode=WAL").fetchone()
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.execute(f"ALTER TABLE {INDEX_SOURCES_TABLE} ADD COLUMN unexpected TEXT")
        target.write_bytes(store.path.read_bytes())
        wal.write_bytes(Path(f"{store.path}-wal").read_bytes())
    before = target.read_bytes(), wal.read_bytes()
    assert before[1]
    with pytest.raises(RuntimeError, match=_ERROR):
        SQLiteMemoryStore(replace(store.config, store_path=target), None)
    assert (target.read_bytes(), wal.read_bytes()) == before


@pytest.mark.parametrize("change", ["extension", "shadow", "missing"])
def test_replan_checks_source_shape_before_deletion(tmp_path, change):
    store = _published(tmp_path)
    before = store.read_published_index()

    def replan(db):
        _change_schema(db, change)
        return IndexPlan(sources=[("MEMORY.md", "memory")])

    with pytest.raises(RuntimeError, match=_ERROR):
        purge_memory_index(store, IndexPlan(), replan=replan)
    assert store.read_published_index() == before


def test_forget_uses_sqlite_table_name_matching(tmp_path):
    config = _config(tmp_path)
    with closing(sqlite3.connect(config.store_path)) as db:
        db.execute(f"CREATE TABLE {INDEX_SOURCES_TABLE.upper()} ({_FIELDS}{_KEY})")
    store = SQLiteMemoryStore(config, None)
    store.reindex(MemoryWorkspace(tmp_path))
    assert purge_memory_index(store, IndexPlan(sources=[("MEMORY.md", "memory")]))
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT * FROM {INDEX_SOURCES_TABLE}").fetchall() == []


def test_writer_rechecks_source_schema_before_any_initialization(tmp_path, monkeypatch):
    config = _config(tmp_path)
    with closing(sqlite3.connect(config.store_path)) as db:
        db.execute("CREATE TABLE unrelated (value TEXT)")
    connect = SQLiteMemoryStore.connect
    before = None

    def open_after_table_change(store):
        nonlocal before
        if before is None:
            with closing(sqlite3.connect(store.path)) as host, host:
                host.execute(f"CREATE TABLE {INDEX_SOURCES_TABLE} (value TEXT)")
                host.execute(f"INSERT INTO {INDEX_SOURCES_TABLE} VALUES ('keep')")
            before = store.path.read_bytes()
        return connect(store)

    monkeypatch.setattr(SQLiteMemoryStore, "connect", open_after_table_change)
    with pytest.raises(RuntimeError, match=_ERROR):
        SQLiteMemoryStore(config, None)
    assert config.store_path.read_bytes() == before
