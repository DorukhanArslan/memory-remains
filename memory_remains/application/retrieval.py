"""One authorization, embedding and ranking pipeline for both record backends."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import math
import unicodedata

from memory_remains.embeddings.openai_compatible import InvalidEmbeddingResponseError
from memory_remains.index.embedding_cache import validate_memory_embedding_batch
from memory_remains.index.hybrid import (
    HybridKeywordResult,
    HybridVectorResult,
    merge_hybrid_results,
    select_hybrid_search_results,
)
from memory_remains.index.identity import resolve_memory_index_provider_identities
from memory_remains.privacy import in_private_session

from .context import Decision
from .records import MemoryRecord, _references, _validate_limit, search_terms


@dataclass(frozen=True)
class SnapshotResolver:
    """Keep cached text resolution separate from a live per-request encoder grant."""

    records: Mapping[str, MemoryRecord]
    may_encode: Callable[[], bool]

    def __call__(self, refs: tuple[str, ...]) -> dict[str, str]:
        return {ref: self.records[ref].text for ref in refs if ref in self.records}


class _GrantRevoked(Exception):
    """Stop a multi-batch submission without falling back to keyword search."""


class Authorization:
    """Cache decisions for a single request, including denials."""

    def __init__(self, resolver, allowed_ids=None, exclude_ids=()):
        self.resolver = resolver
        self.allowed = None if allowed_ids is None else set(_references(allowed_ids))
        self.excluded = set(_references(exclude_ids))
        self.values: dict[str, str | None] = {}

    def permits(self, ref):
        return ref not in self.excluded and (self.allowed is None or ref in self.allowed)

    def resolve(self, ids):
        requested = tuple(dict.fromkeys(i for i in ids if self.permits(i) and i not in self.values))
        if requested and self.resolver is not None:
            answer = self.resolver(requested)
            if not isinstance(answer, Mapping):
                raise TypeError(
                    "resolver must return a mapping from reference ID to authorized text"
                )
            for ref in requested:
                value = answer.get(ref)
                self.values[ref] = value if isinstance(value, str) and value.strip() else None
        return {ref: self.values[ref] for ref in ids if self.values.get(ref)}

    def filter(self, records, *, embedding=False):
        permitted = [
            r
            for r in records
            if self.permits(r.reference_id) and all(map(self.permits, r.source_ids))
        ]
        if self.resolver is None:
            return permitted
        approved = self.resolve([i for r in permitted for i in (r.reference_id, *r.source_ids)])
        # Never send an indexed snapshot that differs from the approved current text.
        return [
            r
            for r in permitted
            if r.reference_id in approved
            and all(i in approved for i in r.source_ids)
            and (not embedding or r.text == approved[r.reference_id])
        ]


class EmbeddingUnavailable(RuntimeError):
    """A missing provider or a failed provider request, never an authorization failure."""


class EncoderPermissionError(PermissionError):
    """The batch callback explicitly refused this request."""


class InvalidEmbeddingResponse(InvalidEmbeddingResponseError):
    """A malformed result must never switch the search policy."""


def _provider_key(provider):
    if provider is None:
        raise EmbeddingUnavailable("semantic and hybrid searches require an embedding provider")
    size = getattr(provider, "output_dimensions", getattr(provider, "dimensions", None))
    metadata = getattr(provider, "cache_key_data", None)
    if callable(metadata):
        metadata = metadata()
    identity = {"id": provider.provider_id, "model": provider.model}
    return resolve_memory_index_provider_identities(
        identity,
        cache_key_data={
            **identity,
            "dimensions": size,
            "settings": metadata,
        },
    )[0]["providerKey"], size


def _call(callback, data, count, size, access):
    # Check outside the provider exception handler. A denial must never be
    # interpreted as a provider outage or reuse the cached resolver verdict.
    if isinstance(access.resolver, SnapshotResolver) and not access.resolver.may_encode():
        raise _GrantRevoked
    try:
        result = callback(data)
    except (InvalidEmbeddingResponse, EncoderPermissionError):
        raise
    except Exception as exc:
        if isinstance(access.resolver, SnapshotResolver) and isinstance(
            exc, (PermissionError, InvalidEmbeddingResponseError)
        ):
            raise
        raise EmbeddingUnavailable(str(exc)) from exc
    vectors = [result] if isinstance(data, str) else result
    width = validate_memory_embedding_batch(vectors, count, size)
    if any(not any(v) for v in vectors):
        raise ValueError("zero vectors cannot be compared by cosine")
    return vectors, width


def index_pending(store, access, *, rebuild=False, query=None):
    provider = store.provider
    key, size = _provider_key(provider)
    backend = store._backend
    query_vector = None
    if size is None and query is not None:
        # Width is part of eligibility even when an adapter omits output_dimensions.
        values, size = _call(provider.embed_query, query, 1, None, access)
        query_vector = values[0]
    pending = store._visible(backend.pending("" if rebuild else key, access.allowed, size))
    rows = access.filter(pending, embedding=True)
    batch = getattr(provider, "max_inputs_per_request", None) or 128
    if type(batch) is not int or batch < 1:
        raise ValueError("max_inputs_per_request must be a positive integer")
    vectors = []
    unique = list(dict.fromkeys(row.text for row in rows))
    for offset in range(0, len(unique), batch):
        texts = unique[offset : offset + batch]
        values, size = _call(provider.embed_documents, texts, len(texts), size, access)
        vectors.extend(values)
    if query_vector is None and query is not None:
        values, _ = _call(provider.embed_query, query, 1, size, access)
        query_vector = values[0]
    if key != _provider_key(provider)[0]:
        raise ValueError("embedding provider changed while indexing")
    if vectors:
        by_text = dict(zip(unique, vectors, strict=True))
        backend.save_vectors(key, [(row, by_text[row.text]) for row in rows])
    return key, query_vector, len(vectors)


def _terms(text):
    folded = "".join(
        c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c)
    )
    return list(dict.fromkeys(t[:5] for t in search_terms(folded) if len(t) >= 3))


def _focus(query, rows):
    # A shared attribute alone is weak evidence. Keep paraphrases with no lexical
    # overlap eligible for semantic retrieval and compare partial hits with peers.
    terms = _terms(query)
    if not terms:
        return {}, set()
    overlap = {r.reference_id: set(terms).intersection(_terms(r.text)) for r in rows}
    best = max(map(len, overlap.values()), default=0)
    rejected = {
        ref
        for ref, shared in overlap.items()
        if shared
        and (
            len(shared) * 2 < best
            or (len(shared) == 1 and terms[0] not in shared and len(terms[0]) >= 5)
        )
    }
    return {i: len(v) for i, v in overlap.items()}, rejected


def validate_minimum_scores(minimum, vector_floor, keyword_min_score):
    floors = (
        (minimum, vector_floor)
        if keyword_min_score is None
        else (minimum, vector_floor, keyword_min_score)
    )
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and 0 <= x <= 1 for x in floors):
        raise ValueError("minimum scores must be between zero and one")


def rank(
    store,
    query,
    limit,
    access,
    strict,
    minimum,
    focused,
    vector_floor,
    diagnostics,
    *,
    keyword_min_score=None,
):
    _validate_limit(limit)
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be a string without NUL characters")
    if not limit or in_private_session():
        return []

    mode = store.mode
    validate_minimum_scores(minimum, vector_floor, keyword_min_score)
    backend = store._backend
    semantic = []
    if mode != "keyword":
        from .records import SearchCapabilityError

        try:
            key, vec, _ = index_pending(store, access, query=query)
            semantic = store._visible(backend.vector(vec, key, limit, access.allowed))
        except _GrantRevoked:
            return []
        except (EmbeddingUnavailable, SearchCapabilityError):
            if store.fallback != "keyword":
                raise
            mode = "keyword"
    if mode == "keyword" and keyword_min_score is not None:
        minimum = keyword_min_score
    lexical = (
        []
        if mode == "semantic"
        else store._visible(backend.keyword(query, limit, access.allowed, focused))
    )
    if mode == "keyword" and not focused:
        if strict:
            diagnostics.extend(
                Decision("match", r.reference_id, r.score, "below_threshold")
                for r in lexical
                if r.score < minimum
            )
            lexical = [r for r in lexical if r.score >= minimum]
        return lexical
    records = {r.reference_id: r for r in (*semantic, *lexical)}
    eligible = {r.reference_id for r in access.filter(list(records.values()))}
    for ref in records.keys() - eligible:
        diagnostics.append(
            Decision("match", ref, None, "excluded" if not access.permits(ref) else "unresolved")
        )
    coverage, rejected = _focus(query, [records[i] for i in eligible]) if focused else ({}, set())
    vectors = [
        HybridVectorResult(
            r.reference_id, r.reference_id, 1, 1, "memory", r.text, min(r.score, 1.0)
        )
        for r in semantic
        if r.reference_id in eligible and r.score > 0 and math.isfinite(r.score)
    ]
    # In tiny indexes every term may occur in most documents. BM25 approaches
    # zero there, even when several independent terms match a short query.
    term_count = max(len(_terms(query)), 1) if focused else 1

    def confidence(row):
        count = coverage.get(row.reference_id, 0)
        return max(row.score, count / term_count) if count >= 2 else row.score

    keywords = [
        HybridKeywordResult(r.reference_id, r.reference_id, 1, 1, "memory", r.text, confidence(r))
        for r in lexical
        if r.reference_id in eligible
    ]
    if mode == "keyword":
        # Retain backend recency for ties and prefer more distinct query terms.
        ordered = sorted(lexical, key=lambda r: -coverage.get(r.reference_id, 0))
        merged = [r for r in ordered if r.reference_id in eligible]
        for r in merged:
            if r.reference_id in rejected or (strict and r.score < minimum):
                diagnostics.append(
                    Decision(
                        "match",
                        r.reference_id,
                        r.score,
                        "weak_overlap" if r.reference_id in rejected else "below_threshold",
                    )
                )
        return [
            r
            for r in merged
            if r.reference_id not in rejected and (not strict or r.score >= minimum)
        ]
    vw, tw = store.weights if mode == "hybrid" else (1.0, 0.0)
    combined = merge_hybrid_results(
        vector=vectors, keyword=keywords, vector_weight=vw, text_weight=tw
    )
    candidates = []
    for hit in combined:
        if hit.path in rejected or hit.vector_score < vector_floor:
            diagnostics.append(
                Decision(
                    "match",
                    hit.path,
                    hit.score,
                    "weak_overlap" if hit.path in rejected else "below_threshold",
                )
            )
        else:
            candidates.append(hit)
    chosen = select_hybrid_search_results(
        merged=candidates,
        keyword=keywords,
        vector_candidates=vectors,
        max_results=limit,
        min_score=minimum,
        strict_min_score=strict,
    )
    scores = {hit.path: hit.score for hit in chosen}
    for hit in candidates:
        if hit.path not in scores:
            diagnostics.append(
                Decision(
                    "match",
                    hit.path,
                    hit.score,
                    "below_threshold" if hit.score < minimum else "limit",
                )
            )
    return [
        MemoryRecord(
            ref,
            records[ref].text,
            records[ref].session_id,
            records[ref].metadata,
            score,
            source_ids=records[ref].source_ids,
        )
        for ref, score in scores.items()
    ]
