"""Host migrations may change ASCII identifier case without changing SQLite lookup."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.markers import OPENCLAW_PROMOTION_MARKER_PREFIX
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    MemoryIndexRevisionConflictError,
    MemorySessionTombstone,
    prune_memory_entry_origins,
    read_owned_session_tombstones,
)
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.flags import FeatureFlags
from memory_remains.index.embedding_cache import upsert_memory_embedding_cache
from memory_remains.index.identity import (
    INDEX_ARCHIVE_OWNERS_TABLE,
    INDEX_FORGET_PURGES_TABLE,
    INDEX_SOURCES_TABLE,
    INDEX_SYNC_TABLE,
)
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.workspace import MemoryWorkspace

NOW = 1790375400000
DAILY = "memory/2026-09-25.md"
MARKERS = "memory_session_tombstones"


@pytest.fixture(params=["DELETE", "WAL"])
def database(tmp_path, request):
    path = tmp_path / "ledger.sqlite"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(f"PRAGMA journal_mode={request.param}").fetchone()[0] == request.param.lower()
    return path


def _migrate(path, table, style):
    """Only rename fixture identifiers. SQLite must still resolve the original SQL."""
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        before = db.execute(f"SELECT * FROM {table}").fetchall()
        if style in ("upper", "mixed"):
            name = table.upper() if style == "upper" else table.title()
            db.execute(f"ALTER TABLE {table} RENAME TO staging")
            db.execute(f"ALTER TABLE staging RENAME TO {name}")
        if style in ("columns", "mixed"):
            for column in ("session_id", "agent_id", "reason", "created_at"):
                db.execute(f"ALTER TABLE {table} RENAME COLUMN {column} TO {column.title()}")
        assert db.execute(f"SELECT * FROM {table}").fetchall() == before


@pytest.mark.parametrize("style", ["original", "upper", "columns", "mixed"])
def test_marker_lookup_keeps_owner_and_exact_session_identity(database, style):
    ledger = MemoryEntryOriginLedger(lambda _: database)
    ledger.record_session_tombstones(" Main ", ["Target"], created_at=NOW)
    ledger.record_session_tombstones("other", ["target"], created_at=NOW)
    _migrate(database, MARKERS, style)
    selected = ["Target", "target"]
    expected = [MemorySessionTombstone("Target", " Main ", "forgotten", NOW)]
    reopened = MemoryEntryOriginLedger(lambda _: database)
    assert list(read_owned_session_tombstones(database, "MAIN", selected)) == expected
    assert reopened.list_session_tombstones("main", selected) == expected
    assert reopened.list_session_tombstones("main", ["target"]) == []
    assert reopened.record_session_tombstones("main", ["Target"], created_at=NOW + 1) == 0
    assert reopened.list_session_tombstones("main") == expected
    assert reopened.index_revision("main") == 2


@pytest.mark.parametrize("style", ["original", "upper", "columns", "mixed"])
def test_forget_blocks_republication_after_reopen_and_recall_store_reset(tmp_path, database, style):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / DAILY).write_text("Retained note.\n", encoding="utf-8")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    path = recall_store_path(root)
    events = []

    def publish(session, line):
        return record_short_term_recalls(
            config=config, query="note", now_ms=NOW, on_event=events.append,
            origins=MemoryEntryOriginLedger(lambda _: database),
            results=[{
                "source": "memory", "path": DAILY, "snippet": f"Note {line}.",
                "startLine": line, "endLine": line, "score": 0.9,
                "sessionOrigin": {"agentId": "Main", "sessionId": session},
            }],
        )

    assert publish("Target", 1) == publish("target", 2) == 1
    ledger = MemoryEntryOriginLedger(lambda _: database)
    report = forget_memory_entries(
        config=config, origins=ledger, agent_id="main", session_ids=["Target"], now_ms=NOW,
    )
    assert report.artifacts["originRows"] == report.artifacts["shortTermEntries"] == 1
    _migrate(database, MARKERS, style)
    before = path.read_bytes()
    events.clear()
    assert publish("Target", 1) == 0
    assert events == [] and path.read_bytes() == before
    path.unlink()
    assert publish("Target", 1) == 0
    assert events == [] and not path.exists()
    assert publish("target", 2) == 1
    assert [row.session_id for row in ledger.list("Main")] == ["target"]
    assert [row["snippet"] for row in read_recall_store(path, NOW)["entries"].values()] == ["Note 2."]


@pytest.mark.parametrize("table", ["memory_entry_origins", "memory_index_chunks"])
def test_pruning_preserves_indexed_origins_and_removes_only_unretained_rows(tmp_path, database, table):
    ledger = MemoryEntryOriginLedger(lambda _: database)
    keep = MemoryEntryOrigin("Keep", "main", "retained", None, "owner", NOW)
    drop = MemoryEntryOrigin("keep", "main", "expired", None, "owner", NOW)
    peer = MemoryEntryOrigin("keep", "other", "expired", None, "owner", NOW)
    ledger.record("main", [drop, keep])
    ledger.record("other", [peer])
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        db.execute("CREATE TABLE memory_index_chunks(source TEXT, text TEXT)")
        db.execute(
            "INSERT INTO memory_index_chunks VALUES ('memory', ?)",
            (f"<!-- {OPENCLAW_PROMOTION_MARKER_PREFIX}Keep -->",),
        )
    _migrate(database, table, "upper")
    prune_memory_entry_origins(
        ledger, workspace_dir=tmp_path, agent_ids=["main"],
        entry_keys=["keep", "Keep"], retained_entry_keys=set(),
    )
    with closing(sqlite3.connect(database)) as db:
        assert db.execute(
            "SELECT entry_key, agent_id FROM memory_entry_origins ORDER BY agent_id"
        ).fetchall() == [("Keep", "main"), ("keep", "other")]
    assert ledger.list("main") == [keep]
    assert ledger.list("other") == [peer]
    assert ledger.indexed_promotion_keys("main") == {"Keep"}


def test_lineage_recheck_sees_existing_rows_before_marking(database):
    ledger = MemoryEntryOriginLedger(lambda _: database)
    row = MemoryEntryOrigin("keep", "Main", "target", None, "owner", NOW)
    ledger.record("Main", [row])
    _migrate(database, "memory_entry_origins", "upper")
    assert not ledger.record_session_tombstones_if_lineage_current(
        "main", ["target"], is_current=lambda rows: rows == [],
    )
    assert ledger.list_session_tombstones("main") == []
    assert ledger.record_session_tombstones_if_lineage_current(
        "main", ["target"], is_current=lambda rows: rows == [row],
    )
    assert ledger.index_revision("main") == 1


def test_revision_fence_detects_late_markers(database):
    ledger = MemoryEntryOriginLedger(lambda _: database)
    ledger.bump_index_revision("main")
    _migrate(database, "memory_index_state", "upper")
    fence = ledger.revision_fence("main")
    assert fence.read() == 1
    assert ledger.record_session_tombstones("main", ["late"]) == 1
    with pytest.raises(MemoryIndexRevisionConflictError):
        fence.assert_unchanged(1)
    assert fence.read() == 2


def _catalog(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    config = MemoryConfig(
        root, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False),
    )
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    for session in ("target", "anchor"):
        key = f"agent:main:dm:{session}"
        catalog.upsert_session(key, {"sessionId": session, "chatType": "direct"})
        catalog.append_message(
            session, {"role": "user", "content": f"Remember {session}."},
            session_key=key, event_id=session,
        )
    return config, MemoryWorkspace(root, session_catalog=catalog, index_sources=["sessions"])


@pytest.mark.parametrize("style", ["upper", "columns", "mixed"])
def test_index_reopen_excludes_only_the_forgotten_catalog_session(tmp_path, style):
    config, workspace = _catalog(tmp_path)
    store = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    ledger.record_session_tombstones(" Main ", ["target"])
    ledger.record_session_tombstones("other", ["anchor"])
    _migrate(store.path, MARKERS, style)
    reopened = SQLiteMemoryStore(config, None)
    reopened.reindex(workspace, force=True)
    assert {Path(row["path"]).stem for row in reopened.read_published_index()["chunks"]} == {"anchor"}
    assert reopened.origin_tombstones(["target", "anchor"]) == {"target"}


@pytest.mark.parametrize("selected", [False, True])
def test_implicit_revision_fence_rejects_a_stale_catalog_publication(tmp_path, monkeypatch, selected):
    config, workspace = _catalog(tmp_path)
    store = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    ledger.bump_index_revision("main")
    _migrate(store.path, "memory_index_state", "upper")
    workspace.is_session_forgotten = lambda sid: sid == "target"
    store.reindex(workspace)
    workspace.is_session_forgotten = None
    publish = store.publish_prepared_index

    def commit_marker(*args, **kwargs):
        ledger.record_session_tombstones("main", ["target"])
        return publish(*args, **kwargs)

    with monkeypatch.context() as probe:
        probe.setattr(store, "publish_prepared_index", commit_marker)
        with pytest.raises(MemoryIndexRevisionConflictError):
            if selected:
                store.reindex_sources(workspace, sources=["sessions"])
            else:
                store.reindex(workspace, force=True)
    assert {Path(row["path"]).stem for row in store.read_published_index()["chunks"]} == {"anchor"}


@pytest.mark.parametrize("selected", ["target", "anchor"])
@pytest.mark.parametrize("table", [INDEX_ARCHIVE_OWNERS_TABLE, INDEX_SOURCES_TABLE])
def test_forget_uses_published_archive_owner_after_table_rename(tmp_path, selected, table):
    config, workspace = _catalog(tmp_path)
    # The reset archive's filename suggests "target" but its owner is "anchor".
    archive = "target.jsonl.reset.2026-09-25T00-00-00Z"
    (tmp_path / archive).write_text(
        '{"type":"message","message":{"role":"user","content":"Archived row."}}\n',
        encoding="utf-8",
    )
    workspace.session_catalog.record_archive(archive, "anchor", session_key="agent:main:dm:anchor")
    store = SQLiteMemoryStore(config, None)
    store.reindex(workspace)
    _migrate(store.path, table, "upper")
    reopened = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda _: reopened.path)
    report = forget_memory_entries(
        config=config, origins=ledger, agent_id="main", session_ids=[selected], store=reopened,
    )
    assert not report.refusals
    assert (tmp_path / archive).exists()
    expected = {"target.jsonl"} if selected == "anchor" else {"anchor.jsonl", archive}
    assert {Path(row["path"]).name for row in reopened.read_published_index()["chunks"]} == expected
    with closing(reopened.connect()) as db:
        rows = db.execute(f"SELECT path FROM {INDEX_SOURCES_TABLE} WHERE source='sessions'")
        assert {Path(row[0]).name for row in rows} == expected


@pytest.mark.parametrize("table", ["memory_embedding_cache", INDEX_SYNC_TABLE, INDEX_FORGET_PURGES_TABLE])
def test_index_forget_purges_once_and_retains_later_cache_entries(tmp_path, table):
    config, _ = _catalog(tmp_path)
    store = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)

    def seed(key):
        with closing(store.connect()) as db, db:
            upsert_memory_embedding_cache(
                db, enabled=True, provider={"id": "fake", "model": "model"}, provider_key="key",
                entries=[{"hash": key, "embedding": [0.25]}], now=1,
            )

    def purge():
        return forget_memory_entries(
            config=config, origins=ledger, agent_id="main", session_ids=["target"], store=store,
        ).artifacts["embeddingCacheRows"]

    seed("before")
    before = store.index_revision()
    if table != INDEX_FORGET_PURGES_TABLE:
        _migrate(store.path, table, "upper")
    assert purge() == 1
    assert store.index_revision() == before + 1
    if table == INDEX_FORGET_PURGES_TABLE:
        _migrate(store.path, table, "upper")
    seed("after")
    assert purge() == 0
    with closing(store.connect()) as db:
        assert db.execute("SELECT hash FROM memory_embedding_cache").fetchall() == [("after",)]
    assert store.index_revision() == before + 1


@pytest.mark.parametrize("kind", ["view", "catalog", "suffix", "unicode-table", "unicode-column"])
def test_foreign_objects_are_not_ledger_markers(database, kind):
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        if kind == "catalog":
            db.execute("CREATE TABLE MEMORY_SESSION_TOMBSTONES(agent, session_id)")
            db.execute("INSERT INTO MEMORY_SESSION_TOMBSTONES VALUES ('main', 'target')")
        else:
            # U+017F folds to ASCII "s" in Unicode casefolding, but SQLite keeps it distinct.
            table = {"suffix": MARKERS + "_old", "unicode-table": "memory_\u017feSSion_tombstones"}.get(
                kind, MARKERS.upper(),
            )
            sid = "\u017fession_id" if kind == "unicode-column" else "session_id"
            object_type = "VIEW" if kind == "view" else "TABLE"
            db.execute(
                f"CREATE {object_type} {table} AS SELECT 'target' AS {sid}, "
                "'main' AS agent_id, 'forgotten' AS reason, 1 AS created_at"
            )
    before = database.read_bytes()
    assert list(read_owned_session_tombstones(database, "main", ["target"])) == []
    ledger = MemoryEntryOriginLedger(lambda _: database)
    if kind in ("catalog", "unicode-column"):
        # A caller explicitly binding an incompatible ledger must see the storage error.
        with pytest.raises(sqlite3.OperationalError, match="no such column"):
            ledger.list_session_tombstones("main")
    else:
        assert ledger.list_session_tombstones("main") == []
    assert database.read_bytes() == before
