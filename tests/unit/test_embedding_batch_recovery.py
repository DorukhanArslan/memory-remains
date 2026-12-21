"""Retry and split contracts for provider and SQLite cache admission."""

from contextlib import closing

import httpx
import pytest

from memory_remains import MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.cancellation import CancellationSignal
from memory_remains.index.embedding_cache import decode_memory_embedding
from memory_remains.index.embedding_policy import run_memory_embedding_batch_retry_with_split
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


@pytest.fixture
def waits(monkeypatch):
    delays = []
    monkeypatch.setattr("memory_remains.index.embedding_policy._wait", lambda ms, _: delays.append(ms))
    return delays


def failure(message, **fields):
    error = RuntimeError(message)
    vars(error).update(fields)
    return error


@pytest.mark.parametrize("error,expected", [
    (failure("input array max 2"), [5, 2, 2, 1]),
    (failure("embeddings max input length is 2"), [5, 2, 2, 1]),
    (failure("batch size is invalid, it should not be larger than 2"), [5, 2, 2, 1]),
    (failure("Embeddings API input limit exceeded: max 2, got 5"), [5, 2, 2, 1]),
    (failure("input\u6570\u7ec4\u6700\u5927\u4e0d\u5f97\u8d85\u8fc72\u6761"), [5, 2, 2, 1]),
    (failure("wrapped", status=400, errorBody="x" * 300 + " input array max 2"), [5, 2, 2, 1]),
    (failure("too many tokens overall, split into more batches"), [5, 3, 2, 1, 2]),
    (failure("memory embeddings batch timed out after 30s"), [5, 3, 2, 1, 2]),
    (failure("embeddings max input length is 1.5"), [5, 3, 2, 1, 2]),
    (failure("embeddings max input length is 0"), [5, 3, 2, 1, 2]),
    (failure("embeddings max input length is 2, embeddings max input length is 3"), [5, 3, 2, 1, 2]),
])
def test_ordered_splits_only_accept_each_input_once(error, expected, waits):
    attempts, saved = [], []

    def dispatch(items):
        attempts.append(len(items))
        if len(items) > 2:
            raise error
        return [item.upper() for item in items]

    result = run_memory_embedding_batch_retry_with_split(
        list("abcde"), dispatch,
        on_success=lambda items, vectors: saved.extend(zip(items, vectors, strict=True)),
    )
    assert attempts == expected
    assert saved == list(zip("abcde", "ABCDE", strict=True))
    assert result == list("ABCDE")
    assert waits == []


@pytest.mark.parametrize("error", [
    failure("too many tokens in input, max 8192 per input"),
    failure("input array max 2 tokens per item"),
    failure("input array max 2", code="INVALID_EMBEDDING_RESPONSE"),
    failure("expected 429 vectors, got 500", code="INVALID_EMBEDDING_RESPONSE"),
    failure("model-500", embeddingErrorMessage="malformed JSON response"),
    failure("rate limit", status=429, code="quota_exceeded"),
    failure("input array max 2", status=403),
])
def test_terminal_failure_never_retries_or_splits(error, waits):
    calls = []

    def dispatch(items):
        calls.append(items)
        raise error

    with pytest.raises(RuntimeError) as caught:
        run_memory_embedding_batch_retry_with_split(
            [1, 2, 3], dispatch, on_success=lambda *_: pytest.fail("no valid response"),
        )
    assert caught.value is error
    assert calls == [[1, 2, 3]]
    assert waits == []


@pytest.mark.parametrize("phase", ["before", "request", "success", "failure"])
def test_cancelled_split_never_starts_the_next_slice(phase, waits):
    signal = CancellationSignal()
    reason = RuntimeError("cancelled")
    calls, accepted = [], []
    if phase == "before":
        signal.abort(reason)

    def dispatch(items):
        calls.append(items)
        if phase in {"request", "failure"}:
            signal.abort(reason)
        if phase == "failure":
            raise RuntimeError("ECONNRESET")
        return items

    def accept(items, _):
        accepted.append(items)
        signal.abort(reason)

    with pytest.raises(RuntimeError) as caught:
        run_memory_embedding_batch_retry_with_split(
            [1, 2, 3], dispatch, max_inputs_per_request=2, signal=signal, on_success=accept,
        )
    assert caught.value is reason
    assert calls == ([] if phase == "before" else [[1, 2]])
    assert accepted == ([[1, 2]] if phase == "success" else [])
    assert waits == []


@pytest.mark.parametrize("cap", [0, -1, True, 0.5, 2**53, float("nan")])
def test_ignore_invalid_host_provider_cap(cap):
    calls = []

    def run(items):
        calls.append(items)
        return items

    run_memory_embedding_batch_retry_with_split(
        [1, 2, 3], run, max_inputs_per_request=cap, on_success=lambda *_: None,
    )
    assert calls == [[1, 2, 3]]


def store_for(tmp_path, **kwargs):
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="fixture", model="text-embedding-3-small",
        base_url="https://embeddings.invalid/v1", **kwargs,
    )
    (tmp_path / "MEMORY.md").write_text("".join(f"- entry {i}\n" for i in range(5)))
    return SQLiteMemoryStore(MemoryConfig(tmp_path), provider)


@pytest.mark.parametrize("declare,bad_slice", [(False, 0), (False, 1), (False, 2), (True, 1)])
def test_http_cap_and_failed_slice_keep_only_valid_progress(tmp_path, monkeypatch, waits, declare, bad_slice):
    store = store_for(tmp_path, **({"max_inputs_per_request": 2} if declare else {}))
    requests = []
    fail_at = 2 * bad_slice

    def post(url, *, json, **_):
        request = httpx.Request("POST", url)
        ids = [int(text.split()[-1]) for text in json["input"]]
        requests.append(ids)
        if len(ids) > 2:
            body = {"error": {"message": "input array max 2"}}
            return httpx.Response(400, request=request, json=body)
        rows = [{"index": i, "embedding": [item, 1]} for i, item in enumerate(ids)]
        if ids[0] == fail_at:
            rows[-1]["index"] = 0 if len(ids) > 1 else 1
        return httpx.Response(200, request=request, json={"data": rows[::-1]})

    monkeypatch.setattr(httpx, "post", post)
    workspace = MemoryWorkspace(tmp_path)
    with pytest.raises(ValueError, match="index"):
        store.reindex(workspace)
    expected = [[0, 1], [2, 3], [4]]
    assert requests == ([] if declare else [list(range(5))]) + expected[:bad_slice + 1]
    assert waits == []
    assert store.count_chunks() == 0
    with closing(store.connect()) as db:
        vectors = db.execute("SELECT embedding FROM memory_embedding_cache ORDER BY rowid")
        assert [decode_memory_embedding(r[0]) for r in vectors] == [[i, 1] for i in range(fail_at)]
    requests.clear()
    previous = fail_at
    fail_at = -1
    reopened = SQLiteMemoryStore(store.config, store.embeddings)
    reopened.reindex(workspace)
    assert requests == (
        ([list(range(previous, 5))] if not declare and previous < 3 else []) + expected[bad_slice:]
    )
    with closing(reopened.connect()) as db:
        rows = db.execute(
            "SELECT c.start_line, e.embedding FROM chunks c "
            "JOIN memory_index_chunk_details d ON d.chunk_id=c.id "
            "JOIN memory_embedding_cache e ON e.hash=d.hash ORDER BY c.start_line"
        )
        assert [(line, decode_memory_embedding(v)) for line, v in rows] == [
            (i + 1, [i, 1]) for i in range(5)
        ]


@pytest.mark.parametrize("code,status,headers,attempts", [
    ("insufficient_quota", 429, {}, 1),
    ("quota_exceeded", 429, {}, 1),
    ("rate_limit_error", 429, {"Retry-After": "7"}, 5),
    ("invalid_api_key", 401, {}, 1),
])
def test_http_error_metadata_stays_out_of_public_messages(
    tmp_path, monkeypatch, waits, code, status, headers, attempts,
):
    store = store_for(tmp_path)
    calls = []

    def post(url, **_):
        calls.append(url)
        body = {"error": {"code": code, "message": "private provider detail"}}
        return httpx.Response(status, headers=headers, request=httpx.Request("POST", url), json=body)

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        store.reindex(MemoryWorkspace(tmp_path))
    assert "private provider detail" not in str(caught.value)
    assert len(calls) == attempts
    assert len(waits) == attempts - 1
    assert all(7_000 <= delay <= 8_400 for delay in waits)
    assert store.count_chunks() == 0


def test_openai_document_caps_are_transport_settings():
    fields = {"api_key": "fixture", "model": "text-embedding-3-small"}
    direct = OpenAICompatibleEmbeddingProvider(**fields)
    router = OpenAICompatibleEmbeddingProvider(**fields, base_url="https://embeddings.invalid/v1")
    smaller = OpenAICompatibleEmbeddingProvider(**fields, max_inputs_per_request=16)
    assert direct.max_inputs_per_request == 2048
    assert router.max_inputs_per_request is None
    assert smaller.max_inputs_per_request == 16
    assert direct.cache_key_data() == smaller.cache_key_data()
    with pytest.raises(ValueError, match="max_inputs_per_request"):
        OpenAICompatibleEmbeddingProvider(**fields, max_inputs_per_request=True)


def test_malformed_json_with_retryable_looking_offset_is_terminal(tmp_path, monkeypatch, waits):
    store = store_for(tmp_path)
    calls = []

    def post(url, **_):
        calls.append(url)
        return httpx.Response(200, request=httpx.Request("POST", url), content=b" " * 429 + b"?")

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(ValueError, match="Malformed embedding JSON") as error:
        store.reindex(MemoryWorkspace(tmp_path))
    assert error.value.code == "INVALID_EMBEDDING_RESPONSE"
    assert len(calls) == 1
    assert waits == []
    assert store.count_chunks() == 0


@pytest.mark.parametrize("status,reason,code,split", [
    (431, None, "request_rejected", True),
    (431, b"Rejected", "request_rejected", True),
    (400, b"Request Header Fields Too Large", "request_rejected", True),
    (431, None, "insufficient_quota", False),
    (403, b"Request Header Fields Too Large", "forbidden", False),
    (413, None, "request_rejected", False),
])
def test_http_batch_split_preserves_status_and_reason(tmp_path, monkeypatch, waits, status, reason, code, split):
    store = store_for(tmp_path)
    (tmp_path / "MEMORY.md").write_text("- north\n- south\n")
    calls = []

    def post(url, *, json, **_):
        texts = json["input"]
        calls.append(len(texts))
        request = httpx.Request("POST", url)
        if len(texts) > 1:
            return httpx.Response(
                status, request=request, extensions={"reason_phrase": reason} if reason else {},
                json={"error": {"code": code, "message": "Reduce the request size"}},
            )
        vector = [1, 0] if texts[0].strip() == "- north" else [0, 1]
        return httpx.Response(200, request=request, json={"data": [{"index": 0, "embedding": vector}]})

    monkeypatch.setattr(httpx, "post", post)
    if split:
        store.reindex(MemoryWorkspace(tmp_path))
    else:
        with pytest.raises(httpx.HTTPStatusError) as caught:
            store.reindex(MemoryWorkspace(tmp_path))
        assert caught.value.response.status_code == status
    assert waits == []
    assert calls == ([2, 1, 1] if split else [2])
    assert store.count_chunks() == (2 if split else 0)
    with closing(store.connect()) as db:
        entries = db.execute("SELECT embedding FROM memory_embedding_cache ORDER BY rowid")
        assert [decode_memory_embedding(v) for v, in entries] == ([[1, 0], [0, 1]] if split else [])
