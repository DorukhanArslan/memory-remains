from __future__ import annotations

import re
from typing import TypeVar

from memory_remains._icu import lowercase, normalize_nfc
from memory_remains.bootstrap._js import js_trim
from memory_remains.index.fts import unicode_word_tokens

T = TypeVar("T", bound=dict)

CJK_RE = re.compile(
    r"[\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u1100-\u11ff]"
)
ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> set[str]:
    lower = normalize_nfc(lowercase(js_trim(text or "")))
    words = unicode_word_tokens(CJK_RE.sub(" ", lower))

    chars = list(lower)
    cjk_data: list[tuple[str, int]] = []
    for index, char in enumerate(chars):
        if CJK_RE.fullmatch(char):
            cjk_data.append((char, index))

    bigrams = [
        char + next_char
        for (char, index), (next_char, next_index) in zip(cjk_data, cjk_data[1:], strict=False)
        if next_index == index + 1
    ]
    unigrams = [char for char, _index in cjk_data]
    return set(words + bigrams + unigrams)


def jaccard_similarity(set_a: set[str], set_b: set[str]) -> float:
    if not set_a and not set_b:
        return 1.0
    if not set_a or not set_b:
        return 0.0
    intersection_size = len(set_a & set_b)
    union_size = len(set_a) + len(set_b) - intersection_size
    return 0.0 if union_size == 0 else intersection_size / union_size


def _prepare_text(text: str) -> tuple[set[str], str | None]:
    tokens = tokenize(text)
    return tokens, None if tokens else lowercase(js_trim(text or ""))


def _similarity(left: tuple[set[str], str | None], right: tuple[set[str], str | None]) -> float:
    if not left[0] and not right[0]:
        return float(left[1] == right[1])
    return jaccard_similarity(left[0], right[0])


def text_similarity(content_a: str, content_b: str) -> float:
    return _similarity(_prepare_text(content_a), _prepare_text(content_b))


def compute_mmr_score(relevance: float, max_similarity: float, lambda_: float) -> float:
    return lambda_ * relevance - (1 - lambda_) * max_similarity


def _mmr_order(scores: list[float], snippets: list[str], weight: float) -> list[int]:
    """Keep one prepared text and running maximum per input position."""
    prepared = [_prepare_text(text) for text in snippets]
    minimum = min(scores)
    spread = max(scores) - minimum
    relevance = [(score - minimum) / spread if spread else 1.0 for score in scores]
    similarities = [0.0] * len(scores)
    remaining = list(range(len(scores)))
    order: list[int] = []
    while remaining:
        best = None
        best_value = float("-inf")
        for index in remaining:
            value = compute_mmr_score(relevance[index], similarities[index], weight)
            if value > best_value or (
                value == best_value and scores[index] > (scores[best] if best is not None else float("-inf"))
            ):
                best_value, best = value, index
        if best is None:
            break
        order.append(best)
        remaining.remove(best)
        for index in remaining:
            similarity = _similarity(prepared[index], prepared[best])
            similarities[index] = max(similarities[index], similarity)
    return order


def mmr_rerank(items: list[T], *, enabled: bool = False, lambda_: float = 0.7) -> list[T]:
    """Rerank dictionary entries without using a storage key as a text identity."""
    if not enabled or len(items) <= 1:
        return list(items)

    weight = max(0.0, min(1.0, lambda_))
    if weight == 1:
        return sorted(items, key=lambda item: float(item["score"]), reverse=True)

    scores = [float(item["score"]) for item in items]
    snippets = [str(item.get("content", "")) for item in items]
    return [items[i] for i in _mmr_order(scores, snippets, weight)]


def apply_mmr_to_hybrid_results(
    results: list, *, enabled: bool = False, lambda_: float = 0.7,
) -> list:
    """Rerank scored snippets using the selected OpenClaw release’s token and weight rules."""
    if not results:
        return results
    if not enabled or len(results) <= 1:
        return list(results)
    if lambda_ == 1:
        return sorted(results, key=lambda item: item.score, reverse=True)
    scores = [item.score for item in results]
    snippets = [item.snippet for item in results]
    return [results[i] for i in _mmr_order(scores, snippets, lambda_)]
