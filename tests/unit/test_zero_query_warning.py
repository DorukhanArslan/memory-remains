"""A zero query embedding degrades recall without invalidating keyword results."""

import logging

import pytest

from memory_remains.cancellation import CancellationSignal, OperationAbortedError
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.tools.memory_search import memory_search
from memory_remains.workspace import MemoryWorkspace


class _Provider:
    provider_id = "private-adapter"
    model = "private-model"

    def __init__(self, declared=True):
        if declared:
            self.output_dimensions = 4
        self.vector = [0, -0.0, 0.0, 0]
        self.calls = 0

    def cache_key_data(self):
        return {"key": "private-key"}

    def embed_documents(self, texts):
        return [[1, 0, 0, 0] for _ in texts]

    def embed_query(self, text):
        self.calls += 1
        return self.vector


def _index(root, *, declared=True, text=True, vector=True):
    (root / "MEMORY.md").write_text("- cobalt private note", encoding="utf-8")
    flags = FeatureFlags(text_search=text, vector_search=vector, temporal_decay=False, mmr=False)
    store = SQLiteMemoryStore(MemoryConfig(root, flags=flags), _Provider(declared))
    store.reindex(MemoryWorkspace(root))
    return store


def _warnings(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]


_WARNING = (
    "Memory search query embedding is all zeros. Vector recall skipped. "
    "Check the embedding service and retry."
)


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("partial", [True, False])
def test_zero_query_warns_once_and_keeps_keyword_hits_then_recovers(tmp_path, caplog, declared, partial):
    store = _index(tmp_path, declared=declared)
    before = store.read_published_index()
    snapshots = []
    hits = store.search("cobalt", on_partial_results=snapshots.append if partial else None)
    assert [(hit.path, hit.vector_score) for hit in hits] == [("MEMORY.md", 0)]
    assert len(snapshots) == int(partial)
    assert store.embeddings.calls == 1
    assert _warnings(caplog) == [_WARNING]

    caplog.clear()
    store.embeddings.vector = [1, 0, 0, 0]
    assert store.search("cobalt")[0].vector_score == 1
    assert store.embeddings.calls == 2
    assert _warnings(caplog) == []
    assert store.read_published_index() == before


def test_tool_preserves_its_response_and_keeps_private_values_out_of_the_log(tmp_path, caplog):
    store = _index(tmp_path)
    result = memory_search(store.config, store, query="cobalt", corpus="memory", min_score=0)
    assert [row["path"] for row in result["results"]] == ["MEMORY.md"]
    assert "warning" not in result and "unavailable" not in result
    assert store.embeddings.calls == 1
    assert _warnings(caplog) == [_WARNING]
    assert not any(record.args for record in caplog.records if record.levelno == logging.WARNING)


def test_vector_only_zero_query_warns_without_inventing_lexical_hits(tmp_path, caplog):
    store = _index(tmp_path, text=False)
    assert store.search("cobalt") == []
    assert _warnings(caplog) == [_WARNING]


@pytest.mark.parametrize(("declared", "vector"), [
    (False, []), (True, [0] * 6), (True, [False] * 4), (True, [0, 1, 0, 0]),
])
def test_malformed_wrong_width_and_nonzero_vectors_do_not_emit_zero_warning(
    tmp_path, caplog, declared, vector,
):
    store = _index(tmp_path, declared=declared)
    store.embeddings.vector = vector
    store.search("cobalt")
    assert store.embeddings.calls == 1
    assert _warnings(caplog) == []


def test_no_embedding_dispatch_means_no_warning(tmp_path, caplog):
    store = _index(tmp_path, vector=False)
    assert store.search("cobalt")[0].path == "MEMORY.md"
    assert store.embeddings.calls == 0
    assert _warnings(caplog) == []


def test_cancelled_query_does_not_report_a_provider_problem(tmp_path, caplog):
    store = _index(tmp_path)
    signal = CancellationSignal()

    def abort(text):
        signal.abort("cancelled")
        return [0] * 4

    store.embeddings.embed_query = abort
    with pytest.raises(OperationAbortedError):
        store.search("cobalt", signal=signal)
    assert _warnings(caplog) == []


def test_direct_candidate_and_keyword_helpers_do_not_warn(tmp_path, caplog):
    store = _index(tmp_path)
    assert store.search("   ") == []
    assert store.search_vector_candidates([0] * 4, limit=1)
    assert store.search_memory_keywords("cobalt")[0].path == "MEMORY.md"
    assert store.embeddings.calls == 0
    assert _warnings(caplog) == []


def test_discarded_provider_response_stays_silent(tmp_path, caplog):
    store = _index(tmp_path)

    def replace_model(text):
        store.embeddings.model = "replacement"
        return [0] * 4

    store.embeddings.embed_query = replace_model
    assert store.search("cobalt") == []
    assert _warnings(caplog) == []
