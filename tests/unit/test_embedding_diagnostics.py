"""Malformed embedding batches identify the failure without exposing input values."""

from __future__ import annotations

import httpx
import pytest

from memory_remains import OpenAICompatibleEmbeddingProvider
from memory_remains.embeddings.openai_compatible import InvalidEmbeddingResponseError

FIRST = {"embedding": [1, 0], "index": 0}
LAST = {"embedding": [0, 1], "index": 1}
POSITIONAL = {"embedding": [1, 0]}
MIXED = " (mixed indexed and positional entries)"
INDEX = "invalid index at position 1; expected an integer in [0, 1]"


@pytest.mark.parametrize(("rows", "detail"), [
    (None, "missing data array"),
    ({"token": "private"}, "missing data array"),
    ([], "empty data array; expected 2 vectors"),
    ([FIRST], "expected 2 vectors, got 1"),
    ([FIRST, LAST, None], "expected 2 vectors, got 3"),
    ([None, LAST], "missing embedding array at position 0"),
    ([FIRST, {}], "missing embedding array at position 1"),
    ([FIRST, {"embedding": "private"}], "missing embedding array at position 1"),
    ([FIRST, {"embedding": []}], "empty embedding at position 1"),
    ([FIRST, POSITIONAL], "missing index at position 1" + MIXED),
    ([POSITIONAL, LAST], "missing index at position 0" + MIXED),
    ([FIRST, FIRST], "duplicate index 0 at position 1"),
    ([LAST, LAST], "duplicate index 1 at position 1"),
    ([FIRST, dict(LAST, index=None)], INDEX),
    ([FIRST, dict(LAST, index=True)], INDEX),
    ([FIRST, dict(LAST, index="private")], INDEX),
    ([FIRST, dict(LAST, index=1.2)], INDEX),
    ([FIRST, dict(LAST, index=-1)], INDEX),
    ([FIRST, dict(LAST, index=2)], INDEX),
    ([FIRST, dict(FIRST, embedding=[1, "private"])], "non-numeric coordinate at position 1, coordinate 1"),
    ([dict(FIRST, embedding=[False]), LAST], "non-numeric coordinate at position 0, coordinate 0"),
    ([FIRST, dict(LAST, embedding=[1, 10**400])], "non-finite coordinate at position 1, coordinate 1"),
])
def test_rejected_batch_diagnostic(monkeypatch, rows, detail):
    calls = []

    def post(url, *, json, **kwargs):
        calls.append(json["input"])
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": rows})

    monkeypatch.setattr(httpx, "post", post)
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="private", model="private-model", base_url="https://example.invalid/private"
    )
    with pytest.raises(InvalidEmbeddingResponseError) as error:
        provider.embed_documents(["private one", "private two"])
    assert calls == [["private one", "private two"]]
    assert error.value.code == "INVALID_EMBEDDING_RESPONSE"
    assert str(error.value) == "openai embeddings failed: " + detail
