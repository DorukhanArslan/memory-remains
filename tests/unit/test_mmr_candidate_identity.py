"""MMR must preserve candidate identity independently of storage IDs."""

from types import SimpleNamespace

import pytest

from memory_remains.index import mmr_rerank
from memory_remains.index import mmr


@pytest.mark.parametrize("texts", [
    ["!", "! ", "?"],
    ["😀", "\ufeff😀", "🙂"],
    ["", "\t", "!"],
    ["\u200b", "\u200b", ""],
    ["one", "one", "two"],
    ["\u8def\u7531\u5668", "\u8def\u7531\u5668", "\u4e66\u7c4d"],
    ["!\u041f\u0440\u0438\u0432\u0435\u0442!", "\u043f\u0440\u0438\u0432\u0435\u0442", "\u041f\u043e\u043a\u0430"],
])
@pytest.mark.parametrize("ids", [["a", "b", "c"], ["a", "a", "a"], [1, 1, "1"]])
@pytest.mark.parametrize("weight", [0, 0.2])
def test_public_and_hybrid_rerank_by_position(texts, ids, weight):
    rows = [
        {"content": text, "score": score, "id": ident}
        for text, score, ident in zip(texts, [1, 0.95, 0.94], ids, strict=True)
    ]
    original = [dict(item) for item in rows]
    objects = [SimpleNamespace(snippet=t["content"], score=t["score"]) for t in rows]
    public = mmr_rerank(rows, enabled=True, lambda_=weight)
    hybrid = mmr.apply_mmr_to_hybrid_results(objects, enabled=True, lambda_=weight)
    assert [id(item) for item in public] == [id(rows[i]) for i in (0, 2, 1)]
    assert [id(item) for item in hybrid] == [id(objects[i]) for i in (0, 2, 1)]
    assert rows == original


@pytest.mark.parametrize(("left", "right", "value"), [
    ("!", "?", 0), ("?", " ? ", 1), (" ", "", 1),
    ("", "😀", 0), ("😀", "😁", 0), ("router", "ROUTER!", 1),
    ("one two", "two three", 1 / 3), ("", "node", 0),
])
def test_text_similarity_uses_literal_fallback_only_without_tokens(left, right, value):
    assert mmr.text_similarity(left, right) == value
    assert mmr.text_similarity(right, left) == value
    assert mmr.jaccard_similarity(set(), set()) == 1


def test_repeated_objects_and_equal_values_keep_each_occurrence():
    a = {"id": "same", "content": "teal", "score": "2"}
    b = a.copy()
    c = {**a, "content": "plum"}
    ranked = mmr_rerank([a, b, a, c], enabled=True, lambda_=-1)
    assert list(map(id, ranked)) == list(map(id, (a, c, b, a)))


def test_relevance_only_and_disabled_preserve_the_original_contract(monkeypatch):
    items = [{"score": "0.3"}, {"score": "0.9"}, {"score": 0.9}]
    monkeypatch.setattr(mmr, "tokenize", lambda _: pytest.fail("redundant tokenization"))
    assert mmr_rerank(items) == items
    assert mmr_rerank(items, enabled=True, lambda_=1.5) == [items[1], items[2], items[0]]
    assert mmr_rerank([], enabled=True) == []


def test_one_tokenization_per_candidate_and_one_comparison_per_pair(monkeypatch):
    seen, calls = [], []
    tokenize = mmr.tokenize
    compare = mmr.jaccard_similarity

    def trace_text(text):
        seen.append(text)
        return tokenize(text)

    def trace_pair(left, right):
        calls.append((left, right))
        return compare(left, right)

    monkeypatch.setattr(mmr, "tokenize", trace_text)
    monkeypatch.setattr(mmr, "jaccard_similarity", trace_pair)
    rows = [{"id": i % 2, "content": i, "score": "1"} for i in range(13)]
    assert len(mmr_rerank(rows, enabled=True)) == len(rows)
    assert seen == [str(i) for i in range(len(rows))]
    assert len(calls) == 78
