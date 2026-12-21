"""Capacity must prefer old, unused vectors without changing the publication."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains import MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.index.embedding_cache import upsert_memory_embedding_cache
from memory_remains.index.publication import CHUNK_DETAILS_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


PROVIDER = {"id": "openai", "model": "m"}
IDENTITY = {"provider": "openai", "model": "m", "providerKey": "k"}
ALIAS = {"provider": "local", "model": "m", "providerKey": "k2"}


def seed(db, rows, published):
    for key, timestamp, identity in rows:
        upsert_memory_embedding_cache(
            db, enabled=True, provider={"id": identity["provider"], "model": identity["model"]},
            provider_key=identity["providerKey"], entries=[{"hash": key, "embedding": [1, 2]}],
            now=timestamp,
        )
    for i, (key, timestamp) in enumerate(published):
        db.execute("INSERT INTO chunks VALUES (?, 'a.md', 1, 1, 'memory', 't', '[1,2]')", (str(i),))
        db.execute(f"INSERT INTO {CHUNK_DETAILS_TABLE} VALUES (?, ?, 'm', ?)", (str(i), key, timestamp))


def reserve(db, capacity=3, **options):
    upsert_memory_embedding_cache(
        db, enabled=True, provider=PROVIDER, provider_key="k", max_entries=capacity,
        entries=[{"hash": "new", "embedding": [3, 4]}], now=20, **options,
    )


def hashes(db):
    return [row[0] for row in db.execute("SELECT hash FROM memory_embedding_cache ORDER BY hash")]


@pytest.fixture
def db(tmp_path):
    with closing(SQLiteMemoryStore(MemoryConfig(tmp_path), None).connect()) as connection, connection:
        yield connection


@pytest.mark.parametrize("published,expected", [
    ([("live", 10)], ["live", "new", "pending"]),
    ([("live", 10), ("other", 5)], ["new", "orphan", "pending"]),
    ([("live", 10), ("orphan", 11)], ["new", "orphan", "pending"]),
    ([], ["new", "orphan", "pending"]),
])
def test_prefer_only_unreferenced_hashes_strictly_older_than_every_chunk(db, published, expected):
    seed(db, [("live", 1, IDENTITY), ("orphan", 5, IDENTITY), ("pending", 10, IDENTITY)], published)
    reserve(db)
    assert hashes(db) == expected


@pytest.mark.parametrize("identities,capacity,expected", [
    ([], 4, ["a", "b", "new", "pending"]),
    ([IDENTITY], 4, ["b", "live", "new", "pending"]),
    ([ALIAS], 4, ["a", "live", "new", "pending"]),
    ([IDENTITY, ALIAS], 3, ["live", "new", "pending"]),
    ([IDENTITY, ALIAS], 2, ["new", "pending"]),
])
def test_capacity_uses_all_active_identities_then_falls_back_globally(db, identities, capacity, expected):
    seed(db, [("live", 1, IDENTITY), ("a", 5, IDENTITY), ("b", 6, ALIAS),
              ("pending", 10, IDENTITY)], [("live", 10)])
    reserve(db, capacity, provider_identities=identities)
    assert hashes(db) == expected


@pytest.mark.parametrize("field,value", [("provider", "other"), ("model", "other"), ("providerKey", "other")])
def test_identity_must_match_every_field_before_preference(db, field, value):
    seed(db, [("live", 1, IDENTITY), ("unrelated", 4, {**IDENTITY, field: value}),
              ("orphan", 5, IDENTITY)], [("live", 10)])
    reserve(db)
    assert hashes(db) == ["live", "new", "unrelated"]


def test_replacement_reserves_one_slot_and_breaks_age_ties_by_rowid(db):
    seed(db, [("live", 1, IDENTITY), ("new", 3, IDENTITY), ("z", 4, IDENTITY),
              ("a", 4, IDENTITY)], [("live", 10)])
    reserve(db)
    assert hashes(db) == ["a", "live", "new"]
    assert db.execute("SELECT updated_at FROM memory_embedding_cache WHERE hash='new'").fetchone() == (20,)


def test_eviction_and_new_row_roll_back_together(db):
    seed(db, [("live", 1, IDENTITY), ("orphan", 5, IDENTITY), ("pending", 10, IDENTITY)], [("live", 10)])
    db.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON memory_embedding_cache "
               "BEGIN SELECT RAISE(ABORT, 'interrupted'); END")
    db.commit()
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"), db:
        reserve(db)
    assert hashes(db) == ["live", "orphan", "pending"]


@pytest.mark.parametrize("alias", [False, True])
def test_store_reserves_against_current_and_compatible_cache_spaces(tmp_path, monkeypatch, alias):
    monkeypatch.setattr("memory_remains.index.sqlite_store.EMBEDDING_CACHE_MAX_ENTRIES", 3)
    provider = FakeEmbeddingProvider(2)
    provider.index_identity_aliases = [{"model": "earlier", "cacheKeyData": {"version": 1}}]
    store = SQLiteMemoryStore(MemoryConfig(tmp_path), provider)
    workspace = MemoryWorkspace(tmp_path)
    (tmp_path / "MEMORY.md").write_text("first item", encoding="utf-8")
    store.reindex(workspace)
    primary, compatible = store._provider_identities()
    with closing(store.connect()) as db, db:
        live = hashes(db)[0]
        db.execute("UPDATE memory_embedding_cache SET updated_at=1")
        db.execute(f"UPDATE {CHUNK_DETAILS_TABLE} SET updated_at=10")
        seed(db, [("orphan", 5, compatible if alias else primary), ("pending", 10, primary)], [])
    (tmp_path / "memory").mkdir(exist_ok=True)
    (tmp_path / "memory/new.md").write_text("second item", encoding="utf-8")
    store.reindex(workspace)
    with closing(store.connect()) as db:
        current = {row[0] for row in db.execute(f"SELECT hash FROM {CHUNK_DETAILS_TABLE}")}
        assert len(current) == 2 and live in current
        assert hashes(db) == sorted(current | {"pending"})

    def no_requests(_):
        pytest.fail("A forced rebuild must reuse both published vectors")

    monkeypatch.setattr(provider, "embed_documents", no_requests)
    SQLiteMemoryStore(store.config, provider).reindex(workspace, force=True)


def test_capacity_uses_one_eviction_budget_when_sqlite_returns_change_counts(db):
    seed(db, [("live", 1, IDENTITY), ("orphan", 5, IDENTITY), ("pending", 10, IDENTITY)], [("live", 10)])
    db.execute("PRAGMA count_changes=ON")
    reserve(db)
    assert hashes(db) == ["live", "new", "pending"]


def test_alias_preference_does_not_overflow_sqlite_parameter_budget(db):
    seed(db, [("live", 1, IDENTITY), ("orphan", 5, ALIAS), ("pending", 10, IDENTITY)], [("live", 10)])
    aliases = [{**IDENTITY, "providerKey": str(i)} for i in range(400)]
    db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 16)
    reserve(db, provider_identities=[IDENTITY, *aliases, ALIAS])
    assert hashes(db) == ["live", "new", "pending"]


def test_replacing_a_row_below_capacity_preserves_its_tie_order(db):
    seed(db, [("new", 1, IDENTITY), ("other", 20, IDENTITY)], [])
    reserve(db, capacity=4)
    assert db.execute("SELECT hash FROM memory_embedding_cache ORDER BY updated_at,rowid").fetchall() == [
        ("new",), ("other",),
    ]
