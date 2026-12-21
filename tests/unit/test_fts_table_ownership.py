"""A full-text index name alone does not authorize replacing application rows."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import IndexPlan, plan_memory_index, purge_memory_index
from memory_remains.index.publication import PreparedIndexRevision
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace

TABLES = ("chunks_fts", "paths_fts")
REFUSAL = r"Unsupported SQLite full-text index"
COLUMNS = {"chunks_fts": "id, text", "paths_fts": "path, source"}


@pytest.fixture(params=["DELETE", "WAL"])
def config(tmp_path, request):
    path = tmp_path / "index.sqlite"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(f"PRAGMA journal_mode={request.param}").fetchone()[0] == request.param.lower()
    root = tmp_path / "workspace"
    root.mkdir()
    return MemoryConfig(root, store_path=path)


def _unrelated(db, name, kind, first="customer", second="private"):
    columns = COLUMNS[name]
    if kind == "ordinary":
        db.execute(f"CREATE TABLE {name}({columns})")
    elif kind == "other":
        db.execute(f"CREATE TABLE {name}(customer, project)")
    elif kind == "mixed":
        db.execute(f"CREATE TABLE {name.swapcase()}({columns}, note AS ('USING fts5(id UNINDEXED, text)'))")
    elif kind == "view":
        db.execute(f"CREATE TABLE application({columns})")
        db.execute("INSERT INTO application VALUES (?, ?)", (first, second))
        db.execute(f"CREATE VIEW {name} AS SELECT * FROM application")
        db.execute(f"CREATE TRIGGER erase INSTEAD OF DELETE ON {name} BEGIN DELETE FROM application; END")
        return
    elif kind == "other-fts":
        db.execute(f"CREATE VIRTUAL TABLE {name} USING fts5({columns})")
    elif kind == "custom":
        definition = "id UNINDEXED, text" if name == "chunks_fts" else "path, source UNINDEXED"
        db.execute(f"CREATE VIRTUAL TABLE {name} USING fts5({definition}, tokenize='porter')")
    else:
        raise AssertionError(kind)
    db.execute(f"INSERT INTO {name} VALUES (?, ?)", (first, second))


@pytest.mark.parametrize("name", TABLES)
@pytest.mark.parametrize("kind", ["ordinary", "other", "mixed", "view", "other-fts", "custom"])
@pytest.mark.parametrize("opening", ["default", "empty", "store"])
def test_refusal_leaves_the_application_database_intact(config, name, kind, opening):
    path = config.resolved_store_path()
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        _unrelated(db, name, kind)
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match=REFUSAL):
        if opening == "store":
            SQLiteMemoryStore(config, None)
        else:
            with Memory.from_workspace(config.workspace_dir, config=config, initialize=opening == "default"):
                pass
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(f"SELECT * FROM {name}").fetchone()[:2] == ("customer", "private")


@pytest.mark.parametrize("name", TABLES)
@pytest.mark.parametrize("operation", ["forced", "publish", "preview", "purge"])
def test_replacing_an_index_after_open_does_not_grant_ownership(config, name, operation):
    (config.workspace_dir / "MEMORY.md").write_text("Archived project.\n", encoding="utf-8")
    store = SQLiteMemoryStore(config, None)
    workspace = MemoryWorkspace(config.workspace_dir)
    assert store.reindex(workspace) == 1
    with closing(store.connect()) as db, db:
        (hit,) = db.execute("SELECT id, path, source FROM chunks").fetchall()
        db.execute(f"DROP TABLE {name}")
        row = (hit[0], "customer") if name == "chunks_fts" else hit[1:]
        _unrelated(db, name, "ordinary", *row)
    revision = store.index_revision()
    with pytest.raises(RuntimeError, match=REFUSAL):
        if operation == "forced":
            store.reindex(workspace, force=True)
        elif operation == "publish":
            store.publish_prepared_index(PreparedIndexRevision((), "{}"), revision)
        elif operation == "preview":
            plan_memory_index(store, agent_id="main", changed_paths={hit[1]}, removed_paths=set(),
                              session_ids=set(), excluded_session_ids=set(), matches_memory=lambda _: False)
        else:
            purge_memory_index(store, IndexPlan([hit], [hit[1:]]))
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT * FROM {name}").fetchall() == [row]
        assert db.execute("SELECT id, path, source FROM chunks").fetchall() == [hit]
    assert store.index_revision() == revision


@pytest.mark.parametrize("name", TABLES)
def test_publication_checks_the_writer_after_the_admission_callback(config, name):
    store = SQLiteMemoryStore(config, None)

    def shadow(db):
        db.execute(f"CREATE TEMP TABLE {name}({COLUMNS[name]})")
        db.execute(f"INSERT INTO {name} VALUES ('customer','private')")

    with pytest.raises(RuntimeError, match=REFUSAL):
        store.publish_prepared_index(PreparedIndexRevision((), "{}"), store.index_revision(), on_begin=shadow)


@pytest.mark.parametrize("layout", ["body-only", "current", "quoted", "mixed"])
def test_historical_sdk_shapes_and_unrelated_tables_survive(config, layout):
    (config.workspace_dir / "MEMORY.md").write_text("Winter glacier.\n", encoding="utf-8")
    with closing(sqlite3.connect(config.resolved_store_path())) as db, db:
        db.execute("CREATE TABLE application(id, text)")
        db.execute("INSERT INTO application VALUES (1, 'keep')")
        if layout == "quoted":
            db.execute('CREATE VIRTUAL TABLE "chunks_fts" USING fts5("id" UNINDEXED, [text])')
            db.execute("CREATE VIRTUAL TABLE [paths_fts] USING fts5('path', 'source' UNINDEXED)")
        elif layout == "mixed":
            db.execute("CREATE VIRTUAL TABLE CHUNKS_FTS using FTS5( ID unindexed ,TEXT )")
            db.execute("CREATE VIRTUAL TABLE PaThS_FtS using FTS5( Path, Source unindexed )")
        else:
            db.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(id UNINDEXED, text)")
            if layout == "current":
                db.execute("CREATE VIRTUAL TABLE paths_fts USING fts5(path, source UNINDEXED)")
    for _ in range(2):
        with Memory.from_workspace(config.workspace_dir, config=config, initialize=False) as memory:
            with closing(memory.store.connect()) as db:
                assert db.execute("SELECT * FROM application").fetchall() == [(1, "keep")]
                assert db.execute("SELECT text FROM chunks_fts WHERE chunks_fts MATCH 'glacier'").fetchall()
                assert db.execute("SELECT path FROM paths_fts").fetchall() == [("MEMORY.md",)]


def test_refusing_an_application_wal_does_not_checkpoint_committed_rows(tmp_path):
    path = tmp_path / "application.sqlite"
    # Keep the last committed frames without a live writer. Closing a writable
    # handle to the copy would silently transfer the frames to the main file.
    with closing(sqlite3.connect(tmp_path / "owner.sqlite", isolation_level=None)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        _unrelated(writer, "chunks_fts", "ordinary")
        original = (tmp_path / "owner.sqlite").read_bytes()
        frames = (tmp_path / "owner.sqlite-wal").read_bytes()
    path.write_bytes(original)
    wal = tmp_path / "application.sqlite-wal"
    wal.write_bytes(frames)
    with pytest.raises(RuntimeError, match=REFUSAL):
        SQLiteMemoryStore(MemoryConfig(tmp_path, store_path=path), None)
    assert path.read_bytes() == original and wal.read_bytes() == frames


@pytest.mark.parametrize("name", TABLES)
def test_check_writer_before_initializing_any_schema(config, monkeypatch, name):
    path = config.resolved_store_path()
    connect = SQLiteMemoryStore.connect
    initial = None

    def open_after_host_setup(store):
        nonlocal initial
        if initial is None:
            with closing(sqlite3.connect(path)) as host, host:
                _unrelated(host, name, "ordinary")
                initial = host.execute("SELECT * FROM sqlite_schema").fetchall()
        return connect(store)

    monkeypatch.setattr(SQLiteMemoryStore, "connect", open_after_host_setup)
    with pytest.raises(RuntimeError, match=REFUSAL):
        SQLiteMemoryStore(config, None)
    with closing(sqlite3.connect(path)) as reader:
        assert reader.execute("SELECT * FROM sqlite_schema").fetchall() == initial
        assert reader.execute(f"SELECT * FROM {name}").fetchall() == [("customer", "private")]


@pytest.mark.parametrize("name", TABLES)
@pytest.mark.parametrize("operation", ["publish", "purge"])
def test_missing_fts_table_never_selects_an_attached_database(config, monkeypatch, name, operation):
    store = SQLiteMemoryStore(config, None)
    (config.workspace_dir / "MEMORY.md").write_text("A local note.", encoding="utf-8")
    workspace = MemoryWorkspace(config.workspace_dir)
    store.reindex(workspace, force=True)
    with closing(store.connect()) as db, db:
        (hit,) = db.execute("SELECT id, path, source FROM chunks").fetchall()
        db.execute(f"DROP TABLE {name}")

    report = config.workspace_dir.parent / "report.sqlite"
    row = (hit[0], "private") if name == "chunks_fts" else hit[1:]
    with closing(sqlite3.connect(report)) as db, db:
        _unrelated(db, name, "ordinary", *row)
    before = report.read_bytes()
    connect = store.connect

    def with_report():
        db = connect()
        db.execute("ATTACH DATABASE ? AS report", (str(report),))
        return db

    monkeypatch.setattr(store, "connect", with_report)
    with pytest.raises(RuntimeError, match=REFUSAL):
        if operation == "publish":
            store.reindex(workspace, force=True)
        else:
            purge_memory_index(store, IndexPlan([hit], [hit[1:]]))
    assert report.read_bytes() == before
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT * FROM report.{name}").fetchall() == [row]
        assert db.execute("SELECT id, path, source FROM main.chunks").fetchall() == [hit]
