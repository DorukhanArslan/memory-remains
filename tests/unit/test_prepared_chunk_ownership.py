"""A prepared ID can repeat for one source, never for a different source or path."""
from contextlib import closing
from dataclasses import replace
import sqlite3

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.publication import (
    ChunkProvenance,
    ChunkRecallMetadata,
    PreparedChunk,
    PreparedIndexRevision,
    PreparedSource,
)
from memory_remains.index.sqlite_store import SQLiteMemoryStore


@pytest.fixture(params=["DELETE", "WAL"])
def store(tmp_path, request):
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite",
                          flags=FeatureFlags(vector_search=False))
    index = SQLiteMemoryStore(config, None)
    with closing(index.connect()) as db:
        assert db.execute(f"PRAGMA journal_mode={request.param}").fetchone()[0] == request.param.lower()
    return index


def _source(path="memory/alpha.md", source="memory", key="shared", text="original"):
    chunk = PreparedChunk(key, path, source, 1, 1, text, (), "hash", "fts-only", 10,
                          ChunkProvenance("agent", "unknown", 1), ChunkRecallMetadata(1))
    return PreparedSource(path, source, "hash", 20, len(text), (chunk,))


def _publish(store, *sources, full=True, removed=(), begin=None):
    prepared = PreparedIndexRevision(sources, "{}", workspace=str(store.config.workspace_dir),
                                     replace_all=full, removed_sources=removed)
    return store.publish_prepared_index(prepared, store.index_revision(), on_begin=begin)


def _refused(store, *entries, full, removed=()):
    before = store.read_published_index()
    writes = []

    def trace(db):
        # Check before any pruning can hide an existing owner, including full replacement.
        assert db.in_transaction
        db.set_trace_callback(lambda sql: writes.append(sql) if sql.startswith(
            ("DELETE ", "UPDATE ", "INSERT ")) else None)

    with pytest.raises(ValueError, match="chunk ID"):
        _publish(store, *entries, full=full, removed=removed, begin=trace)
    assert writes == []
    assert SQLiteMemoryStore(store.config, None).read_published_index() == before


@pytest.mark.parametrize("new_path,new_source", [
    ("memory/beta.md", "memory"), ("memory/alpha.md", "sessions"),
])
@pytest.mark.parametrize("full", [False, True])
def test_two_prepared_owners_cannot_share_one_id(store, new_path, new_source, full):
    _publish(store, _source("memory/prior.md", key="unrelated"))
    _refused(store, _source(), _source(new_path, new_source, text="incoming"), full=full)


@pytest.mark.parametrize("new_path,new_source", [
    ("memory/beta.md", "memory"), ("memory/alpha.md", "sessions"),
])
@pytest.mark.parametrize("mode", ["selected", "removed", "replaced", "full"])
def test_prior_chunk_owner_is_checked_even_when_its_rows_will_be_pruned(
    store, new_path, new_source, mode,
):
    original = _source()
    _publish(store, original, _source("memory/other.md", key="sibling"))
    incoming = _source(new_path, new_source, text="incoming")
    entries = (replace(original, chunks=()), incoming) if mode == "replaced" else (incoming,)
    removed = ((original.source, original.path),) if mode == "removed" else ()
    _refused(store, *entries, full=mode == "full", removed=removed)


@pytest.mark.parametrize("retained", [False, True])
def test_repeated_same_owner_keeps_last_metadata_and_last_written_content(store, retained):
    entry = _source()
    _publish(store, entry)
    first = entry.chunks[0]
    last = replace(first, text="new text", updated_at=25, retained=retained,
                   provenance=ChunkProvenance("owner", "interactive", 33),
                   recall=ChunkRecallMetadata(9, "last", "latest"))
    _publish(store, replace(entry, chunks=(first,) * 128 + (last,)), full=False)
    state = store.read_published_index()
    chunk, = state["chunks"]
    fts, = state["fts"]
    assert chunk["text"] == fts["text"] == ("original" if retained else "new text")
    assert chunk["updatedAt"] == (10 if retained else 25)
    assert chunk["provenance"]["originClass"] == "owner"
    assert chunk["recall"]["importance"] == 9


def test_prior_owner_at_end_of_large_revision_and_low_sqlite_limit(store):
    def limited(db):
        db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 16)

    _publish(store, _source())
    entry = _source("memory/beta.md")
    chunks = tuple(replace(entry.chunks[0], id=f"row-{i}") for i in range(513))
    _publish(store, replace(entry, chunks=chunks), full=False, begin=limited)
    before = store.read_published_index()
    assert len(before["chunks"]) == len(before["fts"]) == 514
    with pytest.raises(ValueError, match="chunk ID"):
        _publish(store, replace(entry, chunks=chunks + entry.chunks), full=False, begin=limited)
    assert store.read_published_index() == before


def test_non_string_id_cannot_alias_a_text_key_through_sqlite_affinity(store):
    _publish(store, _source("memory/prior.md", key="unrelated"))
    _refused(store, _source(key="7"), _source("memory/beta.md", key=7), full=False)
