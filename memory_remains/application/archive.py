"""Select from an approved host snapshot using the existing record search pipeline."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from memory_remains.index.embedding_cache import validate_memory_embedding_batch
from memory_remains.preemptive_compaction import estimate_string_token_pressure
from memory_remains.privacy import is_private

from .context import Resolver
from .records import MemoryRecord, _validate_limit, _validate_string
from .retrieval import (
    Authorization,
    EncoderPermissionError,
    InvalidEmbeddingResponse,
    SnapshotResolver,
    validate_minimum_scores,
)

if TYPE_CHECKING:
    from . import ApplicationMemory


@dataclass
class BatchEmbeddingProvider:
    """Adapt one symmetric batch encoder without loading a model or downloading weights.

    The callback accepts a list of strings and returns a list of vectors or a matrix
    with a .tolist() method. Set revision and preprocessing whenever weights, prefixes
    or normalization can change independently of the model name.
    """

    encode: Callable[[list[str]], Any] = field(repr=False)
    model: str
    output_dimensions: int
    max_inputs_per_request: int = 128
    lock: AbstractContextManager[Any] | None = field(default=None, repr=False)
    revision: str = ""
    preprocessing: str = ""
    provider_id: str = "batch"

    def __post_init__(self) -> None:
        _validate_string(self.provider_id, "provider_id")
        _validate_string(self.model, "model")
        if not callable(self.encode):
            raise TypeError("encode must be callable")
        for number in (self.output_dimensions, self.max_inputs_per_request):
            if type(number) is not int or number < 1:
                raise ValueError("output dimensions and batch size must be positive integers")

    def cache_key_data(self) -> dict[str, str]:
        return {"revision": self.revision, "preprocessing": self.preprocessing}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        with self.lock if self.lock is not None else nullcontext():
            try:
                result = self.encode(texts)
            except PermissionError as exc:
                raise EncoderPermissionError(str(exc)) from exc
            if hasattr(result, "tolist"):
                result = result.tolist()
        try:
            validate_memory_embedding_batch(result, len(texts), self.output_dimensions)
        except ValueError as exc:
            raise InvalidEmbeddingResponse(str(exc)) from exc
        return result

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def _complete(rows: list[MemoryRecord]) -> list[MemoryRecord]:
    """Reject missing sources and all descendants, even when an old index has the ID."""
    present = {r.reference_id for r in rows}
    children: dict[str, list[str]] = {}
    for row in rows:
        for parent in row.source_ids:
            children.setdefault(parent, []).append(row.reference_id)
    missing = list(children.keys() - present)
    while missing:
        for child in children.pop(missing.pop(), ()):
            if child in present:
                present.remove(child)
                missing.append(child)
    return [r for r in rows if r.reference_id in present]


def recall_authorized(
    self: ApplicationMemory,
    query: str,
    *,
    session_id: str,
    records: Iterable[MemoryRecord],
    resolver: Resolver | None = None,
    is_current: Callable[[], bool] | None = None,
    token_budget: int = 1500,
    match_limit: int = 4,
    candidate_limit: int = 20,
    min_score: float = 0.0,
    keyword_min_score: float | None = None,
    focused: bool = False,
    chronological: bool = True,
    count_tokens: Callable[[str], int] = estimate_string_token_pressure,
) -> tuple[MemoryRecord, ...]:
    """Index a newest-first approved snapshot and return whole records, oldest first.

    Supply all approved ancestors in the snapshot. Missing IDs are excluded for
    this request only. Permanently revoke IDs with forget or forget_many. A fresh
    resolver may veto a row by omitting it or returning different text. Grants
    are rechecked before each document batch and query embedding. The host
    should guard its revision through selection and dispatch when authority can
    change concurrently. A failed revision check discards the selection.
    """

    def current() -> bool:
        return not is_private(self.subject, session_id) and (
            is_current is None or is_current() is True
        )

    if not current():
        return ()
    _validate_string(query, "query")
    validate_minimum_scores(min_score, 0.0, keyword_min_score)
    for limit in (token_budget, match_limit, candidate_limit):
        _validate_limit(limit)
        if not limit:
            return ()
    rows = list(records)
    if not rows:
        return ()
    ids = set()
    for row in rows:
        if not isinstance(row, MemoryRecord):
            raise ValueError("expected MemoryRecord objects")
        _validate_string(row.reference_id, "reference_id")
        if row.reference_id in ids:
            raise ValueError("duplicate reference ID in snapshot")
        ids.add(row.reference_id)

    store = self.records
    retired = store.forgotten(list(ids))
    rows = _complete([r for r in store._visible(rows) if r.reference_id not in retired])
    if resolver is not None:
        rows = _complete(Authorization(resolver).filter(rows, embedding=True))
    if not rows or not current():
        return ()
    # Expand ancestry only within a complete, pre-authorized batch. The backend
    # rechecks retirement and immutable lineage atomically on the write.
    approved = {r.reference_id: r for r in store._lineage(rows)}
    try:
        store.upsert_many(reversed(approved.values()))
    except ValueError:
        # The retirement may have committed between admission and the atomic write.
        if store.forgotten(list(approved)):
            return ()
        raise

    if resolver is not None:
        # A pre-write grant is insufficient to release text to an encoder.
        fresh = Authorization(resolver).filter(approved.values(), embedding=True)
        approved = {r.reference_id: r for r in _complete(fresh)}
        if not approved:
            return ()

    admitted = list(approved.values())
    admitted_ids = list(approved)

    def may_encode() -> bool:
        if not current():
            return False
        if resolver is not None:
            fresh = Authorization(resolver).filter(admitted, embedding=True)
            if len(fresh) != len(admitted) or not current():
                return False
        # Even a local encoder can retire a source between batches. Check the
        # entire grant, including ancestors of pending and already embedded rows.
        return len(store._visible(admitted)) == len(admitted) and not store.forgotten(admitted_ids)

    if not current():
        return ()
    result = self.recall(
        query,
        session_id=session_id,
        allowed_ids=set(approved),
        resolver=SnapshotResolver(approved, may_encode),
        token_budget=token_budget,
        match_limit=match_limit,
        candidate_limit=candidate_limit,
        min_score=min_score,
        keyword_min_score=keyword_min_score,
        strict_min_score=True,
        focused=focused,
        count_tokens=count_tokens,
    )
    selected = result.selected_ids
    if not selected:
        return ()
    contributors = {key for ref in selected for key in (ref, *approved[ref].source_ids)}
    check = [approved[key] for key in contributors]
    if resolver is not None:
        fresh = Authorization(resolver).filter(check, embedding=True)
        if len(fresh) != len(check):
            return ()
    # Run all host callbacks before the final privacy and retirement checks.
    if (
        not current()
        or len(store._visible(check)) != len(check)
        or store.forgotten(list(contributors))
    ):
        return ()
    if chronological:
        chosen = set(selected)
        return tuple(approved[ref] for ref in reversed(approved) if ref in chosen)
    return tuple(approved[ref] for ref in selected)
