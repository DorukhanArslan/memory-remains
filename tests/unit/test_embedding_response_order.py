"""Provider identity, response attribution and publication through the real SQLite store."""

from contextlib import closing
import sqlite3

import httpx
import pytest

from memory_remains import Memory, MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.index.embedding_cache import decode_memory_embedding
from memory_remains.index.publication import CHUNK_PROVENANCE_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace

NOTE = "- amber compass\n- cobalt sail\n"
FIRST = [1, 0]
SECOND = [0, 1]
VECTORS = dict(zip(NOTE.splitlines(), (FIRST, SECOND), strict=True), signal=FIRST)


def provider(**kwargs):
    return OpenAICompatibleEmbeddingProvider(
        api_key="fixture", model="text-embedding-3-small",
        base_url="https://embeddings.invalid/v1", output_dimensions=2, **kwargs,
    )


def response_for(monkeypatch, rows):
    requests = []

    def post(url, *, json, **_):
        requests.append(json["input"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": rows})

    monkeypatch.setattr(httpx, "post", post)
    return requests


@pytest.mark.parametrize("rows", [
    [{"index": 1, "embedding": SECOND}, {"index": 0, "embedding": FIRST}],
    [{"index": 1.0, "embedding": SECOND}, {"index": 0, "embedding": FIRST}],
    [{"embedding": FIRST}, {"embedding": SECOND}],
])
def test_restore_complete_permutation_or_preserve_positional_response(monkeypatch, rows):
    calls = response_for(monkeypatch, rows)
    assert provider().embed_documents(["a", "b"]) == [FIRST, SECOND]
    assert calls == [["a", "b"]]


def test_empty_request_needs_no_provider_call(monkeypatch):
    calls = response_for(monkeypatch, [])
    assert provider().embed_documents([]) == []
    assert calls == []


@pytest.mark.parametrize("indices", [
    (0, 0), (0, 2), (1, 2), (-1, 1), (False, True), ("0", "1"), (0, 0.5),
    (None, 1), (0, ...), (..., 1), ([], 1), (0,), (0, 1, 2),
])
def test_no_cache_or_chunks_after_rejected_batch_and_restart(tmp_path, monkeypatch, indices):
    (tmp_path / "MEMORY.md").write_text(NOTE)
    rows = [{"embedding": SECOND, **({} if i is ... else {"index": i})} for i in indices]
    calls = response_for(monkeypatch, rows)
    config = MemoryConfig(tmp_path)
    with pytest.raises(ValueError) as error:
        Memory.from_workspace(tmp_path, config=config, initialize=False, embedding_provider=provider())
    assert error.value.code == "INVALID_EMBEDDING_RESPONSE"
    assert len(calls) == 1
    reopened = SQLiteMemoryStore(config, provider())
    with closing(reopened.connect()) as db:
        for table in ("chunks", "chunks_fts", "memory_embedding_cache"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    assert (tmp_path / "MEMORY.md").read_text() == NOTE


@pytest.mark.parametrize("rows", [
    None, {}, [None], [{}], [{"embedding": [True, 0]}], [{"embedding": [0]}],
    [{"index": 1, "embedding": FIRST}], [{"index": False, "embedding": FIRST}],
])
def test_invalid_query_cannot_select_a_vector(monkeypatch, rows):
    response_for(monkeypatch, rows)
    with pytest.raises(ValueError) as error:
        provider().embed_query("signal")
    assert error.value.code == "INVALID_EMBEDDING_RESPONSE"


def test_legacy_vectors_cannot_return_after_forced_rebuild_or_restart(tmp_path, monkeypatch):
    (tmp_path / "MEMORY.md").write_text(NOTE)
    config = MemoryConfig(tmp_path)
    legacy = provider()
    # Previous cache keys contained no indication of response index validation.
    legacy.cache_key_data = lambda: {
        "provider": legacy.provider_id, "baseUrl": legacy.base_url,
        "model": legacy.model, "outputDimensionality": 2,
    }
    legacy.embed_documents = lambda texts: [SECOND, FIRST]
    legacy.embed_query = lambda text: FIRST
    with Memory.from_workspace(tmp_path, config=config, initialize=False, embedding_provider=legacy) as old:
        assert old.search("signal", max_results=1)["results"][0]["startLine"] == 2

    requests = []

    def post(url, *, json, **_):
        texts = json["input"]
        if texts != ["signal"]:
            requests.append(texts)
        rows = [{"index": i, "embedding": VECTORS[text.strip()]} for i, text in enumerate(texts)]
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": rows[::-1]})

    monkeypatch.setattr(httpx, "post", post)
    assert SQLiteMemoryStore(config, provider()).index_identity()["status"] == "mismatched"
    for force in (False, False, True, False, True):
        with Memory.from_workspace(tmp_path, config=config, initialize=False, embedding_provider=provider()) as mem:
            if force:
                mem.store.reindex(mem.workspace, force=True)
            assert mem.store.index_identity() == {"status": "valid"}
            assert mem.search("signal", max_results=1)["results"][0]["startLine"] == 1
            key = mem.store.read_index_meta()["providerKey"]
            with closing(mem.store.connect()) as db:
                rows = db.execute(
                    "SELECT c.text, e.embedding FROM chunks c "
                    "JOIN memory_index_chunk_details d ON d.chunk_id=c.id "
                    "JOIN memory_embedding_cache e ON e.hash=d.hash WHERE e.provider_key=? "
                    "ORDER BY c.start_line", (key,),
                )
                assert [(t.strip(), decode_memory_embedding(v)) for t, v in rows] == [
                    (text, VECTORS[text]) for text in NOTE.splitlines()
                ]
    assert len(requests) == 1
    assert (tmp_path / "MEMORY.md").read_text() == NOTE


def test_rollback_keeps_order_and_provenance_for_existing_and_fresh_readers(tmp_path, monkeypatch):
    workspace = MemoryWorkspace(tmp_path)
    store = SQLiteMemoryStore(MemoryConfig(tmp_path), provider())
    source = tmp_path / "MEMORY.md"
    source.write_text(NOTE)
    response_for(monkeypatch, [{"index": 0, "embedding": FIRST}, {"index": 1, "embedding": SECOND}])
    store.reindex(workspace)
    with closing(store.connect()) as reader:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute(
            "CREATE TRIGGER stop_publication AFTER INSERT ON chunks BEGIN "
            "SELECT RAISE(ABORT, 'publication interrupted'); END"
        )
        reader.execute("BEGIN")
        query = (
            f"SELECT c.*, p.* FROM chunks c JOIN {CHUNK_PROVENANCE_TABLE} p "
            "ON p.chunk_id=c.id ORDER BY c.start_line"
        )
        snapshot = reader.execute(query).fetchall()
        assert len(snapshot) == 2
        revision = store.index_revision()
        source.write_text("- independent update\n")
        calls = response_for(monkeypatch, [{"index": 0, "embedding": SECOND}])
        with pytest.raises(sqlite3.IntegrityError, match="publication interrupted"):
            store.reindex(workspace, force=True)
        assert reader.execute(query).fetchall() == snapshot
        with closing(store.connect()) as fresh:
            assert fresh.execute(query).fetchall() == snapshot
            assert store.index_revision() == revision
            fresh.execute("DROP TRIGGER stop_publication")
        store.reindex(workspace, force=True)
        assert reader.execute(query).fetchall() == snapshot
        assert len(calls) == 1  # Only the validated cache batch survives publication failure.
        with closing(store.connect()) as fresh:
            assert len(fresh.execute(query).fetchall()) == 1
