"""Measure provider calls and persistent writes when an embedding owner changes."""

from contextlib import closing

import pytest

from memory_remains.cancellation import CancellationSignal, OperationAbortedError
from memory_remains.config import MemoryConfig
from memory_remains.index import sqlite_store
from memory_remains.index.sqlite_store import MemoryIndexSourceChangedError, SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace
from tests.unit.test_embedding_declared_width import Provider
from tests.unit.test_embedding_policy import failure


CHANGES = [
    "key", "provider", "model", "width", "width-type", "replace", "unavailable", "detached", "detached-width",
    "alias", "drop-declaration", "compatible",
]


@pytest.fixture
def source(tmp_path):
    (tmp_path / "MEMORY.md").write_text("- amber compass\n- cobalt sail\n", encoding="utf-8")
    workspace = MemoryWorkspace(tmp_path)
    store = SQLiteMemoryStore(MemoryConfig(tmp_path), Provider())
    store.reindex(workspace)
    return store, workspace


def _switch(store, change):
    captured = store.embeddings
    if change == "replace":
        store.embeddings = Provider(weights="new")
    elif change == "unavailable":
        store.embeddings = None
    elif change == "width":
        captured.output_dimensions = 3
    elif change == "width-type":
        captured.output_dimensions = 2.0
    elif change == "provider":
        captured.provider_id = "other"
    elif change == "model":
        captured.model = "updated"
    elif change == "key":
        captured.weights = "new"
    elif change == "detached":
        # The current owner still has the original key. The captured adapter,
        # which performs the actual retry, has changed independently.
        store.embeddings = Provider()
        captured.weights = "changed"
    elif change == "detached-width":
        store.embeddings = Provider()
        captured.output_dimensions = 3
    elif change == "alias":
        captured.index_identity_aliases = [{"model": "legacy", "cacheKeyData": {"name": "legacy"}}]
    elif change == "drop-declaration":
        del captured.output_dimensions
    elif change == "compatible":
        store.embeddings = Provider()
    else:
        raise AssertionError(change)


def _cache(store):
    with closing(store.connect()) as db:
        return db.execute("SELECT * FROM memory_embedding_cache ORDER BY hash").fetchall()


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("stage", ["partial", "response", "retry", "wait"])
def test_query_rechecks_owner_before_each_call_and_after_response(source, monkeypatch, change, stage):
    store, _ = source
    initial = store.read_published_index(), _cache(store)
    provider = store.embeddings
    original = provider.embed_query
    attempts, events, waits = [], [], []

    def notify(rows):
        events.append(bool(rows))
        if rows and stage == "partial":
            _switch(store, change)

    def dispatch(text):
        attempts.append(text)
        if len(attempts) == 1:
            if stage == "response":
                result = original(text)
                _switch(store, change)
                return result
            if stage in {"retry", "wait"}:
                if stage == "retry":
                    _switch(store, change)
                raise failure(status=429)
        return original(text)

    def wait(*_):
        waits.append(True)
        if stage == "wait":
            _switch(store, change)

    monkeypatch.setattr(provider, "embed_query", dispatch)
    monkeypatch.setattr("memory_remains.index.embedding_policy._wait", wait)
    hits = store.search("amber", min_score=0, on_partial_results=notify)
    if change == "compatible":
        assert len(attempts) == (2 if stage in {"retry", "wait"} else 1)
        assert events == [True] and hits
    else:
        assert len(attempts) == (0 if stage == "partial" else 1)
        assert events == [True, False] and hits == []
    assert len(waits) == int(stage == "wait" or (stage == "retry" and change == "compatible"))
    if store.embeddings is not None and store.embeddings is not provider:
        assert not store.embeddings.queries
    assert (store.read_published_index(), _cache(store)) == initial


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("stage", ["prepare", "response", "retry", "wait", "split"])
def test_index_rechecks_owner_before_each_call_and_after_response(source, monkeypatch, change, stage):
    store, workspace = source
    initial = store.read_published_index(), _cache(store)
    provider = store.embeddings
    original = provider.embed_documents
    prepare = store._prepare_source_chunks
    attempts, waits = [], []
    (workspace.root / "MEMORY.md").write_text("- amber book\n- cobalt ring\n", encoding="utf-8")

    def prepare_chunks(*args):
        rows = prepare(*args)
        if stage == "prepare":
            _switch(store, change)
        return rows

    def dispatch(texts):
        attempts.append(len(texts))
        if len(attempts) == 1:
            if stage == "response":
                result = original(texts)
                _switch(store, change)
                return result
            if stage in {"retry", "split", "wait"}:
                if stage != "wait":
                    _switch(store, change)
                raise failure(status=431 if stage == "split" else 429)
        return original(texts)

    def wait(*_):
        waits.append(True)
        if stage == "wait":
            _switch(store, change)

    monkeypatch.setattr(store, "_prepare_source_chunks", prepare_chunks)
    monkeypatch.setattr(provider, "embed_documents", dispatch)
    monkeypatch.setattr("memory_remains.index.embedding_policy._wait", wait)
    if change == "compatible":
        assert store.reindex(workspace) == 1
        assert attempts == {"retry": [2, 2], "wait": [2, 2], "split": [2, 1, 1]}.get(stage, [2])
        assert store.search_memory_keywords("book")
    else:
        with pytest.raises(MemoryIndexSourceChangedError, match="owner changed"):
            store.reindex(workspace)
        assert attempts == ([] if stage == "prepare" else [2])
        assert (store.read_published_index(), _cache(store)) == initial
    assert len(waits) == int(stage == "wait" or (stage == "retry" and change == "compatible"))
    if store.embeddings is not None and store.embeddings is not provider:
        assert not store.embeddings.batches


def test_cancellation_still_precedes_a_provider_change(source):
    store, _ = source
    signal = CancellationSignal()

    def cancel(rows):
        assert rows
        signal.abort()
        _switch(store, "width")

    with pytest.raises(OperationAbortedError):
        store.search("amber", min_score=0, on_partial_results=cancel, signal=signal)
    assert not store.embeddings.queries


@pytest.mark.parametrize("change", ["width", "replace", "cancel"])
def test_provider_callback_cannot_change_dispatch_during_identity_read(source, change):
    store, _ = source
    provider = store.embeddings
    key = provider.cache_key_data
    signal = CancellationSignal()
    events = []

    def change_during_check():
        provider.cache_key_data = key
        if change == "cancel":
            signal.abort()
        else:
            _switch(store, change)
        return key()

    def notify(rows):
        events.append(bool(rows))
        if rows:
            provider.cache_key_data = change_during_check

    if change == "cancel":
        with pytest.raises(OperationAbortedError):
            store.search("amber", min_score=0, on_partial_results=notify, signal=signal)
        assert events == [True]
    else:
        assert store.search("amber", min_score=0, on_partial_results=notify) == []
        assert events == [True, False]
    assert provider.queries == []
    assert store.embeddings.queries == []


def test_rejected_query_still_propagates_original_error_on_cancellation(source, monkeypatch):
    store, _ = source
    signal = CancellationSignal()
    error = failure(status=429)
    attempts = []

    def reject(text):
        attempts.append(text)
        signal.abort()
        raise error

    monkeypatch.setattr(store.embeddings, "embed_query", reject)
    with pytest.raises(RuntimeError) as outcome:
        store.search("amber", min_score=0, signal=signal)
    assert outcome.value is error
    assert attempts == ["amber"]


def test_owner_change_between_slices_retains_only_previously_validated_work(source, monkeypatch):
    store, workspace = source
    initial = store.read_published_index()
    before = _cache(store)
    provider = store.embeddings
    provider.max_inputs_per_request = 1
    provider.batches.clear()
    save = sqlite_store.upsert_memory_embedding_cache

    def switch_after_save(*args, **kwargs):
        save(*args, **kwargs)
        _switch(store, "key")

    (workspace.root / "MEMORY.md").write_text("- amber book\n- cobalt ring\n", encoding="utf-8")
    monkeypatch.setattr(sqlite_store, "upsert_memory_embedding_cache", switch_after_save)
    with pytest.raises(MemoryIndexSourceChangedError, match="owner changed"):
        store.reindex(workspace)
    assert [len(batch) for batch in provider.batches] == [1]
    after = _cache(store)
    assert len(after) == len(before) + 1
    assert all(row in after for row in before)
    assert store.read_published_index() == initial


@pytest.mark.parametrize("change", CHANGES)
def test_no_partial_callback_needed_to_catch_owner_change_at_admission(source, monkeypatch, change):
    store, _ = source
    provider = store.embeddings
    resolve = store.index_identity
    checks = []

    def change_after_admission(*args, **kwargs):
        result = resolve(*args, **kwargs)
        checks.append(result["status"])
        if len(checks) == 1:
            _switch(store, change)
        return result

    monkeypatch.setattr(store, "index_identity", change_after_admission)
    hits = store.search("amber", min_score=0)
    assert checks[0] == "valid"
    attempts = len(provider.queries)
    if store.embeddings is not None and store.embeddings is not provider:
        attempts += len(store.embeddings.queries)
    if change == "compatible":
        assert hits and attempts == 1
    else:
        assert hits == [] and attempts == 0


@pytest.mark.parametrize("operation", ["query", "document"])
@pytest.mark.parametrize("callback", ["cache_key_data", "index_identity_aliases"])
@pytest.mark.parametrize("relationship", ["same", "active", "captured", "stable"])
def test_identity_callback_refreshing_weights_cannot_dispatch_under_the_previous_key(
    source, monkeypatch, operation, callback, relationship,
):
    store, workspace = source
    captured = store.embeddings
    captured.batches.clear()
    initial = store.read_published_index(), _cache(store)
    refreshed = []

    def arm():
        if relationship in {"active", "captured"}:
            store.embeddings = Provider()
        adapter = store.embeddings
        key_data = adapter.cache_key_data

        def refresh():
            previous = key_data() if callback == "cache_key_data" else []
            if not refreshed:
                refreshed.append(True)
                if relationship != "stable":
                    # A compatible replacement can also refresh the still-bound
                    # adapter through a shared model registry.
                    target = captured if relationship == "captured" else adapter
                    target.weights = "updated"
            return previous

        monkeypatch.setattr(adapter, callback, refresh, raising=False)

    if operation == "query":
        events = []

        def notify(rows):
            events.append(bool(rows))
            if rows:
                arm()

        hits = store.search("amber", min_score=0, on_partial_results=notify)
        if relationship == "stable":
            assert hits and events == [True] and len(captured.queries) == 1
        else:
            assert hits == [] and events == [True, False]
    else:
        (workspace.root / "MEMORY.md").write_text("- amber book\n- cobalt ring\n", encoding="utf-8")
        original = store._prepare_source_chunks

        def prepare(*args):
            rows = original(*args)
            arm()
            return rows

        monkeypatch.setattr(store, "_prepare_source_chunks", prepare)
        if relationship == "stable":
            assert store.reindex(workspace) == 1 and len(captured.batches) == 1
        else:
            with pytest.raises(MemoryIndexSourceChangedError, match="owner changed"):
                store.reindex(workspace)

    assert refreshed
    if relationship != "stable":
        assert not captured.queries and not captured.batches
        assert not store.embeddings.queries and not store.embeddings.batches
        assert (store.read_published_index(), _cache(store)) == initial
