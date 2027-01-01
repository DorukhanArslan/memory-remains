"""Bulk record changes and retries are scoped to one subject."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from memory_remains.application import MemoryRecord, RecordStore


def row(ref, text=None, sources=()):
    return MemoryRecord(ref, text or f"Cloud {ref}", "old", source_ids=sources)


def test_bulk_write_transaction_and_exact_retry(tmp_path):
    records = RecordStore(tmp_path)
    items = [row("a"), row("b")]
    assert records.insert_many(items) == 2
    assert records.upsert_many(items[::-1]) == 0
    assert records.recent() == items[::-1]
    with pytest.raises(ValueError):
        records.insert_many([row("c"), row("b")])
    with pytest.raises(ValueError):
        records.upsert_many([row("c"), MemoryRecord("private", "secret", "dashboard:incognito-x")])
    assert records.get("c") is None
    summary = records.sync([row("b", "New")], deletes=["a", "unknown"])
    assert (summary.changed, summary.deleted) == (1, 1)
    assert records.search("Cloud") == []
    assert records.remove_many(["a", "b", "b"]) == 1


def test_legacy_sidecar_read_and_lazy_upgrade(tmp_path):
    path = tmp_path / ".application/records.sqlite3"
    path.parent.mkdir()
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE records(seq INTEGER PRIMARY KEY, reference_id TEXT NOT NULL UNIQUE,
                             session_id TEXT NOT NULL, metadata TEXT NOT NULL);
        CREATE VIRTUAL TABLE record_text USING fts5(text);
        INSERT INTO records VALUES(1,'original','old','{}');
        INSERT INTO record_text(rowid,text) VALUES(1,'Cloud original');
        """)
    db.close()
    store = RecordStore(tmp_path)
    assert store.get("original") == row("original")
    store.upsert_many([row("derived", sources=("original",))])
    assert set(r.reference_id for r in store.search("Cloud")) == {"original", "derived"}
    assert store.get("derived").source_ids == ("original",)


def test_parallel_bulk_updates_do_not_drop_unrelated_records(tmp_path):
    def write(i):
        store = RecordStore(tmp_path)
        store.upsert_many([row(str(i)), row("same", f"Cloud {i}")])
        return store.get(str(i))

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(write, range(10))) == [row(str(i)) for i in range(10)]
    assert len(RecordStore(tmp_path).search("Cloud")) == 11


def test_rebuild_repairs_fts_from_existing_content(tmp_path):
    store = RecordStore(tmp_path)
    store.upsert_many([row("a")])
    db = sqlite3.connect(tmp_path / ".application/records.sqlite3")
    with db:
        # Simulate a restored content table with stale FTS postings.
        db.execute("UPDATE record_text_content SET c0='Sky a'")
    db.close()
    assert store.get("a").text == "Sky a"
    assert not store.search("Sky")
    store.sync(rebuild=True)
    assert store.search("Sky")[0].reference_id == "a"
    assert not store.search("Cloud")


def test_replaying_a_search_hit_preserves_recency(tmp_path):
    store = RecordStore(tmp_path)
    store.insert_many([row("a", "Moon"), row("b", "Sun")])
    assert store.sync(store.search("Moon")).changed == 0
    assert store.recent()[0].reference_id == "b"
