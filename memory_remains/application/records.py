"""Subject-local records for applications that own their transcript and its identifiers."""

from __future__ import annotations

import json
import math
from memory_remains.embeddings import EmbeddingProvider
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

from memory_remains.index.fts import keyword_query_terms
from memory_remains.index.keywords import is_query_stop_word_token
from memory_remains.privacy import in_private_session
from memory_remains.session_catalog import _is_private_session


def search_terms(query: str) -> list[str]:
    return [t for t in keyword_query_terms(query) if not is_query_stop_word_token(t.lower())][:64]


def _validate_string(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{name} must be a nonempty string without NUL characters")
    value.encode("utf-8")


def _validate_limit(limit: int) -> None:
    if type(limit) is not int or not 0 <= limit < 2**63:
        raise ValueError("limit must be a nonnegative SQLite integer")


def _json_value(value: Any) -> Any:
    # JSON silently converts non-string dictionary keys, which can merge distinct IDs.
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("metadata keys must be strings")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _encode_metadata(metadata: Mapping[str, Any]) -> str:
    if not isinstance(metadata, Mapping):
        raise ValueError("metadata must be a mapping")
    try:
        return json.dumps(_json_value(metadata), allow_nan=False, sort_keys=True)
    except (TypeError, RecursionError) as exc:
        raise ValueError("metadata must contain only JSON values") from exc


@dataclass(frozen=True, slots=True, init=False)
class MemoryRecord:
    """A host reference and a snapshot of the text approved for retrieval."""

    reference_id: str
    text: str
    session_id: str
    _metadata_json: str = field(repr=False)
    score: float
    source_ids: tuple[str, ...]

    def __init__(
        self,
        reference_id: str,
        text: str,
        session_id: str,
        metadata: Mapping[str, Any] | None = None,
        score: float = 0.0,
        *,
        source_ids: Collection[str] = (),
    ) -> None:
        object.__setattr__(self, "reference_id", reference_id)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(
            self, "_metadata_json", _encode_metadata({} if metadata is None else metadata)
        )
        object.__setattr__(self, "score", score)
        sources = _references(source_ids)
        if reference_id in sources:
            raise ValueError("a record cannot cite itself")
        object.__setattr__(self, "source_ids", tuple(sources))

    def __setstate__(self, state: list[Any]) -> None:
        # The frozen 0.4.0 dataclass serialized its five slots in declaration order.
        names = ("reference_id", "text", "session_id", "_metadata_json", "score", "source_ids")
        if len(state) == 5:
            state = [*state, ()]
        for name, value in zip(names, state, strict=True):
            object.__setattr__(self, name, value)

    @property
    def metadata(self) -> Mapping[str, Any]:
        """Return a read-only mapping with fresh copies of any nested lists and objects."""
        return MappingProxyType(json.loads(self._metadata_json))


def _references(refs: Collection[str]) -> list[str]:
    if isinstance(refs, str) or not isinstance(refs, Collection):
        raise ValueError("expected a collection of reference IDs")
    for ref in refs:
        _validate_string(ref, "reference_id")
    return list(dict.fromkeys(refs))


@dataclass(frozen=True)
class SyncResult:
    changed: int
    deleted: int
    embedded: int = 0


class SearchCapabilityError(RuntimeError):
    """A selected backend lacks a required search feature."""


class SearchBackend(Protocol):
    """Bound to one tenant and subject. Return raw candidates in descending relevance."""

    def get(self, reference_id: str) -> MemoryRecord | None: ...
    def recent(self, limit: int) -> list[MemoryRecord]: ...
    def keyword(
        self, query: str, limit: int, allowed: set[str] | None, prefix: bool = False
    ) -> list[MemoryRecord]: ...
    def write(
        self, records: list[MemoryRecord], deletes: list[str], insert_only: bool
    ) -> tuple[int, int]: ...
    def forgotten(self, ids: list[str]) -> set[str]: ...
    def cascade(self, reference_id: str, dry_run: bool) -> dict[str, tuple[str, ...]]: ...
    def rebuild(self) -> None: ...
    def pending(
        self, key: str, allowed: set[str] | None, width: int | None = None
    ) -> list[MemoryRecord]: ...
    def save_vectors(self, key: str, rows: list[tuple[MemoryRecord, list[float]]]) -> None: ...
    def vector(
        self, vector: list[float], key: str, limit: int, allowed: set[str] | None
    ) -> list[MemoryRecord]: ...


class RecordStore:
    """Bulk operations accept approved records. A retry preserves unchanged recency."""

    def __init__(
        self,
        subject_root: Path,
        *,
        backend: SearchBackend | None = None,
        subject=None,
        embedding_provider: EmbeddingProvider | None = None,
        search_mode: str = "keyword",
        vector_weight: float = 0.7,
        text_weight: float = 0.3,
        embedding_fallback: str = "error",
    ):
        if search_mode not in ("keyword", "hybrid", "semantic"):
            raise ValueError("search_mode must be keyword, hybrid or semantic")
        if embedding_fallback not in ("error", "keyword"):
            raise ValueError("embedding_fallback must be error or keyword")
        total = vector_weight + text_weight
        if not math.isfinite(total) or min(vector_weight, text_weight) < 0 or total <= 0:
            raise ValueError("weights must be finite and nonnegative with a positive sum")
        self.provider = embedding_provider
        self.mode = search_mode
        self.weights = vector_weight / total, text_weight / total
        self.fallback = embedding_fallback
        from .sqlite_records import SQLiteRecords

        self._backend = backend if backend is not None else SQLiteRecords(subject_root)
        self._subject = subject

    def _visible(self, records):
        if in_private_session():
            return []
        if self._subject is None or not records:
            return records
        from .preferences import private_sessions

        sessions = {r.session_id for r in records}
        # When the catalog changes, a public summary can depend on a newly
        # private conversation. Apply its visibility before invoking a resolver.
        parents = {}
        unknown = set()
        memory = self._subject.memory
        if memory.workspace.session_catalog is not None or memory.session_visibility is not None:
            current = {r.reference_id: r for r in records}
            for ref in {source for r in records for source in r.source_ids}:
                parent = current.get(ref) or self._backend.get(ref)
                if parent is None:
                    unknown.add(ref)
                if parent is not None:
                    parents[ref] = parent.session_id
                    sessions.add(parent.session_id)
        blocked = private_sessions(self._subject, sessions)
        return [
            r
            for r in records
            if r.session_id not in blocked
            and unknown.isdisjoint(r.source_ids)
            and not any(parents.get(ref) in blocked for ref in r.source_ids)
        ]

    def remember(
        self,
        text: str,
        *,
        reference_id: str,
        session_id: str,
        metadata: Mapping[str, Any] | None = None,
        source_ids: Collection[str] = (),
    ) -> MemoryRecord:
        record = MemoryRecord(reference_id, text, session_id, metadata, source_ids=source_ids)
        self.upsert_many([record])
        if record.source_ids:
            stored = self.get(reference_id)
            if stored is None:
                raise RuntimeError("derived record was removed during publication")
            return stored
        return record

    def _lineage(self, items):
        """Retain every ancestor even if a host later evicts an intermediate record."""
        if not any(r.source_ids for r in items):
            return items
        batch = {r.reference_id: r for r in items}
        result = []
        for row in items:
            ancestors = dict.fromkeys(row.source_ids)
            pending = list(ancestors)
            while pending:
                ref = pending.pop()
                if ref == row.reference_id:
                    raise ValueError("cycle in record sources")
                parent = batch.get(ref) or self._backend.get(ref)
                if parent is None:
                    if self.forgotten([ref]):
                        raise ValueError("cannot cite a forgotten source")
                    raise ValueError("missing source record, supply it in this batch or first")
                if ref not in batch and not self._visible([parent]):
                    raise ValueError("private source")
                for other in parent.source_ids:
                    if other not in ancestors:
                        ancestors[other] = None
                        pending.append(other)
            result.append(
                MemoryRecord(
                    row.reference_id,
                    row.text,
                    row.session_id,
                    row.metadata,
                    source_ids=tuple(ancestors),
                )
            )
        return result

    def _write(self, records, deletes=(), *, insert_only=False):
        if in_private_session():
            raise ValueError("cannot modify records in a private session")
        items = list(records)
        removed = _references(deletes)
        seen = set(removed)
        for r in items:
            if not isinstance(r, MemoryRecord):
                raise ValueError("expected MemoryRecord objects")
            _validate_string(r.reference_id, "reference_id")
            _validate_string(r.session_id, "session_id")
            _validate_string(r.text, "text")
            if r.reference_id in seen:
                raise ValueError("conflicting operations for one record")
            seen.add(r.reference_id)
            if _is_private_session("main", r.session_id, None, None):
                raise ValueError("cannot store records from an incognito session")
        if len(self._visible(items)) != len(items):
            raise ValueError("cannot store records from a private session")
        if not items and not removed:
            return SyncResult(0, 0)
        return SyncResult(*self._backend.write(self._lineage(items), removed, insert_only))

    def insert_many(self, records: Iterable[MemoryRecord]) -> int:
        return self._write(records, insert_only=True).changed

    def upsert_many(self, records: Iterable[MemoryRecord]) -> int:
        return self._write(records).changed

    def remove_many(self, ids: Collection[str]) -> int:
        return self._write([], ids).deleted

    def sync(
        self,
        records: Iterable[MemoryRecord] = (),
        *,
        deletes: Collection[str] = (),
        allowed_ids: Collection[str] | None = None,
        resolver=None,
        rebuild: bool = False,
    ) -> SyncResult:
        from .retrieval import Authorization, EmbeddingUnavailable, index_pending

        access = Authorization(resolver, allowed_ids)
        result = self._write(records, deletes)
        if rebuild:
            self._backend.rebuild()
        if self.mode == "keyword":
            return result
        try:
            _, _, count = index_pending(self, access, rebuild=rebuild)
        except (SearchCapabilityError, EmbeddingUnavailable):
            if self.fallback == "error":
                raise
            return result
        return SyncResult(result.changed, result.deleted, count)

    def _blocked_sources(self, ids: list[str]) -> set[str]:
        hidden = self.forgotten(ids)
        if self._subject is not None:
            memory = self._subject.memory
            if (
                memory.workspace.session_catalog is not None
                or memory.session_visibility is not None
            ):
                for ref in ids:
                    row = self._backend.get(ref)
                    if row is None or not self._visible([row]):
                        hidden.add(ref)
        return hidden

    def forgotten(self, ids: list[str]) -> set[str]:
        return self._backend.forgotten(_references(ids)) if ids else set()

    def get(self, reference_id: str) -> MemoryRecord | None:
        _validate_string(reference_id, "reference_id")
        row = None if in_private_session() else self._backend.get(reference_id)
        return row if row and self._visible([row]) else None

    def remove(self, reference_id: str) -> bool:
        return bool(self.remove_many([reference_id]))

    def recent(self, *, limit: int = 6) -> list[MemoryRecord]:
        _validate_limit(limit)
        return [] if in_private_session() else self._visible(self._backend.recent(limit))

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        allowed_ids: Collection[str] | None = None,
        resolver=None,
        strict_min_score: bool = False,
        min_score: float = 0.0,
        keyword_min_score: float | None = None,
        focused: bool = False,
        min_vector_score: float = 0.0,
    ) -> list[MemoryRecord]:
        from .retrieval import Authorization

        access = Authorization(resolver, allowed_ids)
        rows = self._search(
            query,
            limit,
            access,
            strict_min_score,
            min_score,
            focused,
            min_vector_score,
            [],
            keyword_min_score=keyword_min_score,
        )
        if resolver is None:
            return access.filter(rows)
        return [
            MemoryRecord(
                r.reference_id,
                approved_text,
                r.session_id,
                score=r.score,
                source_ids=r.source_ids,
            )
            for r in access.filter(rows)
            if (approved_text := access.values[r.reference_id]) is not None
        ]

    def _search(
        self,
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
        from .retrieval import rank

        _validate_limit(limit)
        if not isinstance(query, str) or "\x00" in query:
            raise ValueError("query must be a string without NUL characters")
        if not limit or in_private_session():
            return []
        return rank(
            self,
            query,
            limit,
            access,
            strict,
            minimum,
            focused,
            vector_floor,
            diagnostics,
            keyword_min_score=keyword_min_score,
        )
