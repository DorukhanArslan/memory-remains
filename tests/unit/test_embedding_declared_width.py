"""An explicit output width can change even when the provider key stays fixed."""

from contextlib import closing
import json
import math
import struct

import pytest

from memory_remains import MemoryConfig
from memory_remains.index.embedding_cache import encode_memory_embedding
from memory_remains.index.identity import MEMORY_INDEX_META_KEY, resolve_memory_index_identity_state
from memory_remains.index.sqlite_store import (
    MemoryIndexRequiresFullReindexError,
    MemoryIndexSourceChangedError,
    SQLiteMemoryStore,
)
from memory_remains.tools.memory_search import memory_search
from memory_remains.workspace import MemoryWorkspace


class Provider:
    provider_id = "custom"
    model = "stable-name"

    def __init__(self, width=2, *, declared=True, weights="original"):
        self.width = width
        if declared:
            self.output_dimensions = width
        self.weights = weights
        self.queries = []
        self.batches = []

    def cache_key_data(self):
        # The same adapter may start honoring an existing setting after an upgrade.
        return {"model": self.model, "weights": self.weights}

    def embed_documents(self, texts):
        self.batches.append(list(texts))
        return [[int("amber" in text), int("cobalt" in text)] + [0] * (self.width - 2)
                for text in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return [1] + [0] * (self.width - 1)


@pytest.fixture
def source(tmp_path):
    (tmp_path / "MEMORY.md").write_text("- amber compass\n- cobalt sail\n", encoding="utf-8")
    workspace = MemoryWorkspace(tmp_path)
    store = SQLiteMemoryStore(MemoryConfig(tmp_path), Provider())
    store.reindex(workspace)
    return store, workspace


@pytest.mark.parametrize("alias", [False, True])
def test_changed_width_blocks_stale_scores_until_reindex_and_survives_reopen(source, alias):
    old, workspace = source
    before = old.read_published_index()
    current = Provider(3)
    if alias:
        current.model = "replacement"
        current.index_identity_aliases = [
            {"model": old.embeddings.model, "cacheKeyData": old.embeddings.cache_key_data()},
        ]
    store = SQLiteMemoryStore(old.config, current)
    assert store.index_identity() == {
        "status": "mismatched", "owner": "configuration", "code": "vector_dims",
        "reason": "index vector dimensions changed",
    }
    assert store.search("signal") == []
    assert store.search_vector_candidates([1, 0, 0], limit=1) == []
    assert current.queries == []
    with pytest.raises(MemoryIndexRequiresFullReindexError):
        store.reindex_sources(workspace, sources=["memory"])
    assert store.read_published_index() == before
    store.reindex(workspace)
    assert len(current.batches) == 1 and len(current.batches[0]) == 2
    for force in (False, True, False):
        reopened = SQLiteMemoryStore(old.config, current)
        reopened.reindex(workspace, force=force)
        assert reopened.index_identity() == {"status": "valid"}
        assert reopened.read_index_meta()["vectorDims"] == 3
        assert {len(row["embedding"]) for row in reopened.read_published_index()["chunks"]} == {3}
        assert reopened.search("signal", max_results=1)[0].start_line == 1
        assert reopened.search_vector_candidates([1, 0, 0], limit=1)[0].start_line == 1
        assert len(current.batches) == 1


@pytest.mark.parametrize("declared", [False, True])
def test_compatible_document_vectors_remain_reusable(source, declared):
    old, workspace = source
    provider = Provider(declared=declared)
    store = SQLiteMemoryStore(old.config, provider)
    assert store.index_identity() == {"status": "valid"}
    store.reindex(workspace, force=True)
    assert not provider.batches
    assert store.search("signal", max_results=1)[0].start_line == 1


def test_provider_settings_take_precedence_over_a_width_change(source):
    old, workspace = source
    store = SQLiteMemoryStore(old.config, Provider(3, weights="replacement"))
    assert store.index_identity()["code"] == "provider_settings"
    assert store.search("signal") == []
    store.reindex(workspace)
    assert len(store.embeddings.batches) == 1


def test_identical_width_with_new_declared_weights_still_requires_new_vectors(source):
    old, workspace = source
    store = SQLiteMemoryStore(old.config, Provider(weights="replacement"))
    assert store.index_identity()["code"] == "provider_settings"
    store.reindex(workspace)
    assert len(store.embeddings.batches) == 1
    assert store.index_identity() == {"status": "valid"}


def test_lazy_status_and_empty_publication_do_not_infer_width_drift(source):
    old, workspace = source
    store = SQLiteMemoryStore(old.config, Provider(3))
    with closing(store.connect()) as db:
        assert store._resolve_index_identity(db=db, provider_key_known=False) == {"status": "valid"}
    (workspace.root / "MEMORY.md").unlink()
    old.reindex(workspace)
    assert store.count_chunks() == 0
    assert store.index_identity() == {"status": "valid"}


@pytest.mark.parametrize("width,diagnostic", [
    (None, "index vector dimensions are missing"),
    ("2", "index vector dimensions changed"),
    (True, "index vector dimensions changed"),
])
def test_missing_and_malformed_persisted_dimensions_are_distinguished(source, width, diagnostic):
    store, _ = source
    meta = store.read_index_meta()
    if width is None:
        del meta["vectorDims"]
    else:
        meta["vectorDims"] = width
    with closing(store.connect()) as db, db:
        db.execute("UPDATE memory_index_meta SET value=? WHERE key=?", (json.dumps(meta), MEMORY_INDEX_META_KEY))
    assert store.index_identity()["reason"] == diagnostic
    assert store.search("signal") == []
    assert not store.embeddings.queries


@pytest.mark.parametrize("rebuild", [False, True])
def test_query_cannot_cross_a_width_change_even_if_a_new_generation_is_ready(source, rebuild):
    store, workspace = source
    provider = store.embeddings
    original = provider.embed_query

    def switched(text):
        previous = original(text)
        store.embeddings = Provider(3)
        if rebuild:
            store.reindex(workspace)
        return previous

    provider.embed_query = switched
    assert store.search("signal") == []


def test_width_change_while_embedding_cannot_publish_or_enter_the_cache(source):
    store, workspace = source
    before = store.read_published_index()
    provider = store.embeddings
    original = provider.embed_documents
    (workspace.root / "MEMORY.md").write_text("- amber sail\n", encoding="utf-8")

    def switched(texts):
        previous = original(texts)
        store.embeddings = Provider(3)
        return previous

    provider.embed_documents = switched
    with pytest.raises(MemoryIndexSourceChangedError, match="owner changed"):
        store.reindex(workspace)
    assert store.read_published_index() == before
    with closing(store.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM memory_embedding_cache").fetchone() == (2,)


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("raw", [
    pytest.param(b"abc", id="unaligned"),
    pytest.param(struct.pack("<dd", math.nan, 0), id="nan"),
    pytest.param(struct.pack("<dd", 1, math.inf), id="infinite"),
    pytest.param("[1e400, 0]", id="json-overflow"),
    pytest.param("[1, null]", id="null-coordinate"),
    pytest.param("[true, 0]", id="boolean-coordinate"),
    pytest.param('["1", 0]', id="string-coordinate"),
    pytest.param("{}", id="object"),
    pytest.param("[", id="incomplete"),
])
def test_malformed_embeddings_follow_the_provider_width_contract(source, declared, raw):
    store, _ = source
    store.embeddings = Provider(declared=declared)
    with closing(store.connect()) as db, db:
        db.execute("UPDATE chunks SET embedding=? WHERE start_line=1", (raw,))
        db.execute("UPDATE chunks SET embedding='[-1, 0]' WHERE start_line=2")

    # A malformed vector would otherwise outrank the valid negative cosine.
    expected = [(2, -1)] if declared else [(1, 0), (2, -1)]
    direct = store.search_vector_candidates([1, 0], limit=2)
    assert [(r.start_line, r.vector_score) for r in direct] == expected
    public = store.search("signal", max_results=2, min_score=-2)
    assert [(r.start_line, r.vector_score) for r in public] == expected
    assert [r.start_line for r in store.search("signal", max_results=1, min_score=0)] == (
        [] if declared else [1]
    )
    assert store.index_identity()["status"] == "valid"


@pytest.mark.parametrize("raw", ["[0, 0]", struct.pack("<dd", 0, 0)])
def test_zero_norm_remains_a_valid_vector_of_the_declared_width(source, raw):
    store, _ = source
    with closing(store.connect()) as db, db:
        db.execute("UPDATE chunks SET embedding=? WHERE start_line=1", (raw,))
        db.execute("UPDATE chunks SET embedding='[-1, 0]' WHERE start_line=2")
    hits = store.search("signal", max_results=1, min_score=0)
    assert [(hit.start_line, hit.vector_score) for hit in hits] == [(1, 0)]


def test_declared_queries_do_not_score_the_shared_prefix_of_wrong_width_rows(source):
    store, _ = source
    with closing(store.connect()) as db, db:
        db.execute("UPDATE chunks SET embedding='[1, 0, 0]' WHERE start_line=1")
    assert [row.start_line for row in store.search("signal")] == [2]
    assert [row.start_line for row in store.search_vector_candidates([1, 0], limit=2)] == [2]
    assert store.search_vector_candidates([1, 0, 0], limit=2) == []


@pytest.mark.parametrize("returned", [1, 3])
def test_query_provider_must_return_its_declared_width(source, returned):
    store, _ = source
    store.embeddings.embed_query = lambda _: [1] + [0] * (returned - 1)
    assert store.search("signal") == []


def test_missing_provider_still_allows_verified_lexical_reopen(source):
    old, workspace = source
    before = old.read_published_index()
    lexical = SQLiteMemoryStore(old.config, None)
    lexical.refresh_on_open(workspace)
    result = lexical.search("amber", max_results=1)[0]
    assert result.start_line == 1 and result.vector_score == 0
    assert lexical.read_published_index() == before


def test_memory_tool_explains_width_drift_without_calling_the_wrong_provider(source):
    old, workspace = source
    store = SQLiteMemoryStore(old.config, Provider(3))
    blocked = memory_search(old.config, store, query="signal", corpus="memory")
    assert blocked["unavailable"] and blocked["results"] == []
    assert "index vector dimensions changed" in blocked["warning"]
    assert "reindex" in blocked["action"]
    assert not store.embeddings.queries and not store.embeddings.batches
    store.reindex(workspace)
    fresh = memory_search(old.config, store, query="signal", corpus="memory")
    assert fresh["results"][0]["startLine"] == 1


@pytest.mark.parametrize("declared", [False, True])
def test_previous_valid_publication_survives_failed_width_repair(source, declared):
    old, workspace = source
    current = Provider(3)
    store = SQLiteMemoryStore(old.config, current)
    snapshot = old.read_published_index()
    with closing(old.connect()) as db:
        cache = db.execute("SELECT * FROM memory_embedding_cache ORDER BY hash").fetchall()
    assert len(cache) == 2
    current.embed_documents = lambda texts: [[0, 1] for _ in texts]
    with pytest.raises(ValueError, match="malformed vector response"):
        store.reindex(workspace)
    assert old.read_published_index() == snapshot
    with closing(old.connect()) as db:
        assert db.execute("SELECT * FROM memory_embedding_cache ORDER BY hash").fetchall() == cache
    assert store.search("signal") == []
    reopened = SQLiteMemoryStore(old.config, Provider(2, declared=declared))
    assert reopened.index_identity() == {"status": "valid"}
    assert reopened.search("signal", max_results=1)[0].start_line == 1


def test_declared_alias_does_not_force_a_repair_of_an_empty_index(source):
    old, workspace = source
    (workspace.root / "MEMORY.md").unlink()
    old.reindex(workspace)
    provider = Provider(3)
    provider.model = "alternate"
    provider.index_identity_aliases = [
        {"model": old.embeddings.model, "cacheKeyData": old.embeddings.cache_key_data()},
    ]
    store = SQLiteMemoryStore(old.config, provider)
    assert store.index_identity() == {"status": "valid"}
    assert store.reindex(workspace) == 0
    assert not provider.batches


def test_wrong_width_slice_preserves_earlier_validated_progress(source):
    old, workspace = source
    provider = Provider(3)
    provider.max_inputs_per_request = 1
    store = SQLiteMemoryStore(old.config, provider)
    snapshot = old.read_published_index()
    dispatch = provider.embed_documents

    def submit(texts):
        vectors = dispatch(texts)
        return [[1, 0]] if len(provider.batches) == 2 else vectors

    provider.embed_documents = submit
    with pytest.raises(ValueError, match="malformed vector response"):
        store.reindex(workspace)
    assert old.read_published_index() == snapshot
    with closing(old.connect()) as db:
        assert db.execute("SELECT dims FROM memory_embedding_cache ORDER BY dims").fetchall() == [(2,), (3,)]
    store.reindex(workspace)
    assert len(provider.batches) == 3 and provider.batches[2] == provider.batches[1]
    assert store.read_index_meta()["vectorDims"] == 3
    assert store.search("signal", max_results=1)[0].start_line == 1


def test_force_rebuild_replaces_only_wrong_width_cached_vectors_under_the_same_key(source):
    store, workspace = source
    key = store.read_index_meta()["providerKey"]
    with closing(store.connect()) as db, db:
        db.execute("UPDATE memory_embedding_cache SET embedding=?, dims=3 "
                   "WHERE hash=(SELECT hash FROM memory_embedding_cache ORDER BY hash LIMIT 1)",
                   (encode_memory_embedding([1, 0, 0]),))
    provider = Provider()
    reopened = SQLiteMemoryStore(store.config, provider)
    reopened.reindex(workspace, force=True)
    assert len(provider.batches) == 1 and len(provider.batches[0]) == 1
    assert reopened.read_index_meta()["providerKey"] == key
    with closing(reopened.connect()) as db:
        assert db.execute("SELECT provider_key,dims FROM memory_embedding_cache").fetchall() == [(key, 2)] * 2
    assert reopened.search("signal", max_results=1)[0].start_line == 1


def test_pinned_identity_call_does_not_infer_a_declaration_from_extra_fields(source):
    store, _ = source
    meta = store.read_index_meta()
    assert meta["vectorDims"] == 2
    assert resolve_memory_index_identity_state(
        meta=meta, provider={"id": meta["provider"], "model": meta["model"], "dimensions": 3},
        provider_key=meta["providerKey"], configured_sources=meta["sources"],
        configured_scope_hash=meta["scopeHash"], chunk_tokens=meta["chunkTokens"],
        chunk_overlap=meta["chunkOverlap"], vector_ready=True, has_indexed_chunks=True,
        fts_tokenizer=meta["ftsTokenizer"],
    ) == {"status": "valid"}
