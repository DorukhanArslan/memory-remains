"""SQLite column order must not change a chunk's source, contents or citation."""

from contextlib import closing
from dataclasses import replace
import json
import sqlite3

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.publication import PreparedChunk, PreparedIndexRevision, PreparedSource
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


_COLUMNS = {
    "id": "TEXT PRIMARY KEY",
    "path": "TEXT NOT NULL",
    "start_line": "INTEGER NOT NULL",
    "end_line": "INTEGER NOT NULL",
    "source": "TEXT NOT NULL",
    "text": "TEXT NOT NULL",
    "embedding": "TEXT NOT NULL",
}
_LAYOUTS = {
    "ordinary": list(_COLUMNS),
    "source-path": ["id", "source", "start_line", "end_line", "path", "text", "embedding"],
    "citation": ["id", "path", "end_line", "start_line", "source", "text", "embedding"],
    "payload": ["id", "path", "start_line", "end_line", "source", "embedding", "text"],
    "reversed": list(reversed(_COLUMNS)),
}


def _legacy_store(root, order, identity):
    config = MemoryConfig(
        workspace_dir=root, store_path=root / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )
    columns = dict(_COLUMNS)
    if identity == "explicit":
        columns["id"] = "TEXT NOT NULL"
    definition = ", ".join(f"{key} {columns[key]}" for key in _LAYOUTS[order])
    suffix = " WITHOUT ROWID" if identity == "rowless" else ""
    with closing(sqlite3.connect(config.store_path)) as db:
        db.execute(f"CREATE TABLE chunks ({definition}){suffix}")
        if identity == "explicit":
            db.execute("CREATE UNIQUE INDEX old_id ON chunks (id)")
    return SQLiteMemoryStore(config, None)


def _extend_chunks(store, declaration, journal="DELETE"):
    with closing(store.connect()) as db, db:
        db.execute(f"PRAGMA journal_mode={journal}").fetchone()
        db.execute(f"ALTER TABLE chunks ADD COLUMN operator_note {declaration}")
        db.execute("UPDATE chunks SET operator_note='preserve me'")


@pytest.mark.parametrize("identity", ["primary", "rowless", "explicit"])
@pytest.mark.parametrize("order", _LAYOUTS)
def test_reordered_chunks_keep_published_fields_on_reopen(tmp_path, order, identity):
    store = _legacy_store(tmp_path, order, identity)
    workspace = MemoryWorkspace(tmp_path)
    for selected, keyword in [(False, "Cedar"), (True, "Birch")]:
        text = f"{keyword} chapter\nMaple journal"
        (tmp_path / "MEMORY.md").write_text(text)
        if selected:
            store.reindex_sources(workspace, sources={"memory"}, paths={"MEMORY.md"})
        else:
            store.reindex(workspace, force=True)
        store = SQLiteMemoryStore(store.config, None)
        with closing(store.connect()) as db:
            row, = db.execute(
                "SELECT path, start_line, end_line, source, text, embedding FROM chunks"
            ).fetchall()
            assert row == ("MEMORY.md", 1, 2, "memory", text, json.dumps([]))
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert [r[1] for r in db.execute("PRAGMA table_info(chunks)")] == _LAYOUTS[order]
        hits = store.search(keyword, sources={"memory"})
        assert [(h.path, h.start_line, h.end_line) for h in hits] == [("MEMORY.md", 1, 2)]
        assert store.search(keyword, sources={"sessions"}) == []


@pytest.mark.parametrize("kind", ["VIRTUAL", "STORED"])
def test_generated_columns_remain_compatible(tmp_path, kind):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    with closing(store.connect()) as db:
        db.execute(f"ALTER TABLE chunks ADD COLUMN label AS (source || '/' || path) {kind}")
    (tmp_path / "MEMORY.md").write_text("Cedar")
    store.reindex(MemoryWorkspace(tmp_path))
    with closing(store.connect()) as db:
        assert db.execute("SELECT label FROM chunks").fetchall() == [("memory/MEMORY.md",)]
    (tmp_path / "MEMORY.md").write_text("")
    store.reindex(MemoryWorkspace(tmp_path))
    with closing(store.connect()) as db:
        assert db.execute("SELECT label FROM chunks").fetchall() == []


@pytest.mark.parametrize("selected", [True, False])
@pytest.mark.parametrize("declaration", ["TEXT", "TEXT NOT NULL DEFAULT 'empty'"])
def test_named_writes_preserve_existing_extra_column_refusal(tmp_path, selected, declaration):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    workspace = MemoryWorkspace(tmp_path)
    note = tmp_path / "MEMORY.md"
    note.write_text("Cedar")
    store.reindex(workspace)
    _extend_chunks(store, declaration)
    before = store.read_published_index()
    note.write_text("Maple")
    with pytest.raises(sqlite3.OperationalError):
        if selected:
            store.reindex_sources(workspace, sources={"memory"}, paths={"MEMORY.md"})
        else:
            store.reindex(workspace, force=True)
    assert store.read_published_index() == before
    with closing(store.connect()) as db:
        assert db.execute("SELECT text, operator_note FROM chunks").fetchall() == [
            ("Cedar", "preserve me")
        ]


@pytest.mark.parametrize("order", ["ordinary", "source-path", "payload"])
def test_same_owner_upsert_preserves_identity_and_replaces_payload(tmp_path, order):
    store = _legacy_store(tmp_path, order, "primary")
    chunk = PreparedChunk(
        id="stable", path="sessions/main/one.jsonl", source="sessions",
        start_line=3, end_line=7, text="Cedar", embedding=(1.0, 0.0),
        hash="first", model="offline", updated_at=1,
    )
    replacement = replace(chunk, text="Birch", embedding=(0.0, 1.0), hash="last", updated_at=2)
    source = PreparedSource(chunk.path, "sessions", "snapshot", 1, 20, (chunk, replacement))
    store.publish_prepared_index(PreparedIndexRevision((source,), "{}"), store.index_revision())
    with closing(store.connect()) as db:
        assert db.execute(
            "SELECT id, path, start_line, end_line, source, text, embedding FROM chunks"
        ).fetchall() == [
            ("stable", chunk.path, 3, 7, "sessions", "Birch", json.dumps([0.0, 1.0]))
        ]
        assert db.execute("SELECT id, text FROM chunks_fts").fetchall() == [("stable", "Birch")]


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("declaration", ["TEXT", "TEXT NOT NULL DEFAULT 'empty'"])
@pytest.mark.parametrize("refresh", ["ordinary", "forced", "selected"])
@pytest.mark.parametrize("action", ["remove", "empty"])
def test_refresh_cannot_discard_extra_fields_without_an_insert(
    tmp_path, journal, declaration, refresh, action,
):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    workspace = MemoryWorkspace(tmp_path)
    note = tmp_path / "MEMORY.md"
    note.write_text("Cedar")
    store.reindex(workspace)
    _extend_chunks(store, declaration, journal)
    before = store.read_published_index()
    original = store.path.read_bytes()
    if action == "remove":
        note.unlink()
    else:
        note.write_text("")

    with pytest.raises(sqlite3.OperationalError, match="chunks"):
        if refresh == "selected":
            store.reindex_sources(workspace, sources={"memory"}, paths={"MEMORY.md"})
        else:
            store.reindex(workspace, force=refresh == "forced")

    assert store.path.read_bytes() == original
    assert store.read_published_index() == before
    with closing(store.connect()) as db:
        assert db.execute("SELECT text, operator_note FROM chunks").fetchall() == [
            ("Cedar", "preserve me")
        ]


def test_extra_fields_do_not_block_reads_or_unrelated_empty_paths(tmp_path):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    workspace = MemoryWorkspace(tmp_path)
    (tmp_path / "MEMORY.md").write_text("Cedar")
    store.reindex(workspace)
    _extend_chunks(store, "TEXT")
    before = store.read_published_index()
    store = SQLiteMemoryStore(store.config, None)
    assert [h.path for h in store.search("Cedar")] == ["MEMORY.md"]
    store.reindex(workspace)
    assert store.read_published_index() == before
    other = tmp_path / "USER.md"
    for create in (True, False):
        if create:
            other.write_text("")
        else:
            other.unlink()
        store.reindex_sources(workspace, sources={"memory"}, paths={"USER.md"})
        with closing(store.connect()) as db:
            assert db.execute("SELECT text, operator_note FROM chunks").fetchall() == [
                ("Cedar", "preserve me")
            ]


@pytest.mark.parametrize("remove_sibling", [False, True])
def test_retained_chunks_allow_metadata_only_without_discarding_a_sibling(tmp_path, remove_sibling):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    one = PreparedChunk(
        id="one", path="MEMORY.md", source="memory", start_line=1, end_line=1, text="Cedar",
        embedding=(), hash="first", model="fts-only", updated_at=1,
    )
    two = replace(one, id="two", start_line=2, end_line=2, text="Oak", hash="second")
    source = PreparedSource(one.path, "memory", "snapshot", 1, 10, (one, two))
    store.publish_prepared_index(PreparedIndexRevision((source,), "{}"), store.index_revision())
    _extend_chunks(store, "TEXT")
    before = store.read_published_index()
    keep = (one,) if remove_sibling else (one, two)
    retained = replace(source, mtime=2, chunks=tuple(replace(c, retained=True) for c in keep))
    revision = PreparedIndexRevision((retained,), "{}", replace_all=False)
    if remove_sibling:
        with pytest.raises(sqlite3.OperationalError, match="chunks"):
            store.publish_prepared_index(revision, store.index_revision())
        assert store.read_published_index() == before
    else:
        store.publish_prepared_index(revision, store.index_revision())
        assert store.read_published_index()["sources"][0]["mtime"] == 2
    with closing(store.connect()) as db:
        assert db.execute("SELECT id, operator_note FROM chunks ORDER BY id").fetchall() == [
            ("one", "preserve me"), ("two", "preserve me")
        ]
