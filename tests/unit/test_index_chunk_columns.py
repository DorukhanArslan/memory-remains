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


@pytest.mark.parametrize("selected", [True, False])
@pytest.mark.parametrize("declaration", ["TEXT", "TEXT NOT NULL DEFAULT 'empty'"])
def test_named_writes_preserve_existing_extra_column_refusal(tmp_path, selected, declaration):
    store = _legacy_store(tmp_path, "ordinary", "primary")
    workspace = MemoryWorkspace(tmp_path)
    note = tmp_path / "MEMORY.md"
    note.write_text("Cedar")
    store.reindex(workspace)
    with closing(store.connect()) as db, db:
        db.execute(f"ALTER TABLE chunks ADD COLUMN operator_note {declaration}")
        db.execute("UPDATE chunks SET operator_note='preserve me'")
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
