"""A retired host index can share table names with an earlier Python SDK store."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host.managed_index import ManagedSQLiteMemoryStore
from memory_remains.index.embedding_cache import ensure_embedding_cache_schema
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace

RETIRED = r"Retired memory index.*2026\.9\.7"


@pytest.fixture(params=["DELETE", "WAL"])
def config(tmp_path, request):
    root = tmp_path / "workspace"
    root.mkdir()
    path = tmp_path / "index.sqlite"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(f"PRAGMA journal_mode={request.param}").fetchone()[0] == request.param.lower()
        db.execute("PRAGMA user_version=937")
    return MemoryConfig(root, store_path=path, flags=FeatureFlags(vector_search=False))


def _retired(path, layout):
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        if layout != "no-cache":
            db.executescript("""
                CREATE TABLE embedding_cache (
                    provider TEXT NOT NULL, model TEXT NOT NULL, provider_key TEXT NOT NULL,
                    hash TEXT NOT NULL, embedding TEXT NOT NULL, dims INTEGER, updated_at INTEGER NOT NULL,
                    PRIMARY KEY (provider, model, provider_key, hash)) STRICT;
                INSERT INTO embedding_cache VALUES ('local', 'fixture', 'fixture', 'h', '[1,2]', 2, 121);
            """)
        # The pin recognizes the three exact sets of columns, irrespective of keys and order.
        if layout == "reordered":
            db.executescript("""
                CREATE TABLE meta (value, key);
                CREATE TABLE files (size, path, source, hash, mtime);
                CREATE TABLE chunks (text, embedding, source, path, start_line, end_line, hash,
                    model, updated_at, id TEXT PRIMARY KEY);
            """)
        else:
            key = "" if layout in ("frozen", "unkeyed") else " TEXT PRIMARY KEY"
            sql = f"""
                CREATE TABLE meta (key, value);
                CREATE TABLE files (path, source, hash, mtime, size);
                CREATE TABLE chunks (id{key}, path, source, start_line, end_line, hash,
                    model, text, embedding, updated_at);
            """
            db.executescript(sql.upper() if layout == "upper" else sql)
        if layout != "frozen":
            db.execute(
                "INSERT INTO chunks(id, path, source, start_line, end_line, hash, model, text, embedding, updated_at) "
                "VALUES ('old', 'memory/before.md', 'memory', 1, 1, 'h', 'fixture', 'Earlier source.', '[1,2]', 121)"
            )


def _snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        return (
            db.execute("PRAGMA schema_version").fetchone(),
            db.execute("PRAGMA user_version").fetchone(),
            db.execute("SELECT type, name, sql FROM sqlite_schema ORDER BY name").fetchall(),
            db.execute("SELECT rowid, * FROM chunks").fetchall(),
            db.execute("SELECT rowid, * FROM embedding_cache").fetchall()
            if db.execute("PRAGMA table_info(embedding_cache)").fetchone() else [],
        )


@pytest.mark.parametrize("layout", ["frozen", "unkeyed", "populated", "upper", "reordered", "no-cache"])
@pytest.mark.parametrize("entry", ["direct", "disabled-cache", "cache", "managed", "open", "no-refresh"])
def test_refuse_retired_host_index_without_schema_or_row_changes(config, layout, entry):
    path = config.resolved_store_path()
    _retired(path, layout)
    before = _snapshot(path)
    contents = path.read_bytes()
    with pytest.raises(RuntimeError, match=RETIRED):
        if entry == "cache":
            with closing(sqlite3.connect(path)) as db:
                ensure_embedding_cache_schema(db)
        elif entry == "managed":
            ManagedSQLiteMemoryStore(config, MemoryWorkspace(config.workspace_dir))
        elif entry in ("open", "no-refresh"):
            with Memory.from_workspace(
                config.workspace_dir, config=config, initialize=False, reindex=entry == "open",
            ):
                pass
        else:
            SQLiteMemoryStore(config, None, embedding_cache_enabled=entry == "direct")
    assert path.read_bytes() == contents
    assert _snapshot(path) == before


@pytest.mark.parametrize("shape", ["new", "seven-columns", "current"])
def test_sdk_indexes_remain_usable_with_unrelated_host_tables(config, shape):
    root = config.workspace_dir
    (root / "MEMORY.md").write_text("A retained glacier observation.", encoding="utf-8")
    path = config.resolved_store_path()
    if shape == "current":
        SQLiteMemoryStore(config, None).reindex(MemoryWorkspace(root))
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.executescript("""
            CREATE TABLE meta (key, value);
            INSERT INTO meta VALUES ('setting', 'unchanged');
            CREATE TABLE files (path, source, hash, mtime, size);
            INSERT INTO files VALUES ('catalog', 'other', 'h', 1, 2);
        """)
        if shape == "seven-columns":
            db.executescript("""
                CREATE TABLE chunks (id TEXT PRIMARY KEY, path TEXT NOT NULL, start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL, embedding TEXT NOT NULL);
                CREATE VIRTUAL TABLE chunks_fts USING fts5(id UNINDEXED, text);
                INSERT INTO chunks VALUES ('old', 'MEMORY.md', 1, 1, 'memory', 'Earlier note.', '[]');
                INSERT INTO chunks_fts VALUES ('old', 'Earlier note.');
            """)
    with Memory.from_workspace(root, config=config, initialize=False) as memory:
        assert [hit.path for hit in memory.store.search("glacier")] == ["MEMORY.md"]
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT * FROM meta").fetchall() == [("setting", "unchanged")]
        assert db.execute("SELECT * FROM files").fetchall() == [("catalog", "other", "h", 1, 2)]
        assert db.execute("PRAGMA user_version").fetchone() == (937,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_refusal_leaves_committed_frames_in_the_original_wal(tmp_path):
    # Capture a stationary SQLite file pair with the host schema only in the WAL.
    original = tmp_path / "fixture.sqlite"
    path = tmp_path / "index.sqlite"
    wal = tmp_path / "index.sqlite-wal"
    with closing(sqlite3.connect(original)) as reader:
        assert reader.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        reader.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        _retired(original, "populated")
        contents = original.read_bytes()
        frames = (tmp_path / "fixture.sqlite-wal").read_bytes()
    assert frames
    path.write_bytes(contents)
    wal.write_bytes(frames)
    with pytest.raises(RuntimeError, match=RETIRED):
        SQLiteMemoryStore(MemoryConfig(tmp_path, store_path=path), None)
    assert path.read_bytes() == contents
    assert wal.read_bytes() == frames


def test_sdk_writer_with_a_live_wal_can_reopen_and_refresh(tmp_path):
    path = tmp_path / "index.sqlite"
    config = MemoryConfig(tmp_path, store_path=path, flags=FeatureFlags(vector_search=False))
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("SELECT count(*) FROM sqlite_schema").fetchone()
        SQLiteMemoryStore(config, None)
        assert (tmp_path / "index.sqlite-wal").stat().st_size > 0
        (tmp_path / "MEMORY.md").write_text("A retained glacier observation.", encoding="utf-8")
        with Memory.from_workspace(tmp_path, config=config, initialize=False) as memory:
            assert [hit.path for hit in memory.store.search("glacier")] == ["MEMORY.md"]


@pytest.mark.parametrize("table", ["meta", "files", "chunks"])
def test_cache_admission_requires_three_exact_column_sets(config, table):
    path = config.resolved_store_path()
    _retired(path, "populated")
    with closing(sqlite3.connect(path)) as db:
        # Generated columns are absent from table_info but present in table_xinfo.
        db.execute(f"ALTER TABLE {table} ADD COLUMN extra AS (1)")
        ensure_embedding_cache_schema(db)
        assert db.execute("SELECT id FROM chunks").fetchall() == [("old",)]
        assert db.execute("SELECT count(*) FROM memory_embedding_cache").fetchone() == (0,)
