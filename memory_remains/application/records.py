"""Subject-local records for applications that own their transcript and its identifiers."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from memory_remains.index.fts import (
    bm25_rank_to_score,
    build_fallback_fts_query,
    keyword_query_terms,
)
from memory_remains.index.keywords import is_query_stop_word_token
from memory_remains.session_catalog import _is_private_session
from memory_remains.workspace import check_writable_memory_file

_DATABASE = ".application/records.sqlite3"
# Keep the ordered records table on the outside of the join. Otherwise SQLite
# can scan and sort the entire virtual table to read the six most recent rows.
_SELECT = """
    SELECT r.reference_id, t.text, r.session_id, r.metadata
    FROM records r CROSS JOIN record_text t ON t.rowid = r.seq
"""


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

    def __init__(
        self,
        reference_id: str,
        text: str,
        session_id: str,
        metadata: Mapping[str, Any] | None = None,
        score: float = 0.0,
    ) -> None:
        object.__setattr__(self, "reference_id", reference_id)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "session_id", session_id)
        object.__setattr__(
            self, "_metadata_json", _encode_metadata({} if metadata is None else metadata)
        )
        object.__setattr__(self, "score", score)

    @property
    def metadata(self) -> Mapping[str, Any]:
        """Return a read-only mapping with fresh copies of any nested lists and objects."""
        return MappingProxyType(json.loads(self._metadata_json))


def _record(row: tuple[str, str, str, str] | tuple[str, str, str, str, float]) -> MemoryRecord:
    reference_id, text, session_id, metadata, *rank = row
    score = bm25_rank_to_score(rank[0]) if rank else 0.0
    return MemoryRecord(reference_id, text, session_id, json.loads(metadata), score)


class RecordStore:
    """Store one searchable text per external reference within a trusted subject root.

    Writes commit the reference and its FTS entry together. IDs and metadata never
    enter the full-text index. Opening a store does not initialize the core workspace.
    """

    def __init__(self, subject_root: Path) -> None:
        self._root = Path(subject_root).absolute()

    @contextmanager
    def _open(
        self, *, write: bool = False, create: bool = False
    ) -> Iterator[sqlite3.Connection | None]:
        path = self._root / _DATABASE
        if self._root.is_symlink():
            raise ValueError("subject root must not be a symlink")
        check_writable_memory_file(self._root, _DATABASE)
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                check_writable_memory_file(self._root, _DATABASE + suffix)
            except FileNotFoundError:
                # A concurrent commit can remove the journal between stat calls.
                continue
        if create:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.exists():
            yield None
            return

        mode = "rwc" if create else "rw" if write else "ro"
        with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS records(
                        seq INTEGER PRIMARY KEY, reference_id TEXT NOT NULL UNIQUE,
                        session_id TEXT NOT NULL, metadata TEXT NOT NULL
                    )"""
                )
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS record_text USING fts5(text)")
            elif db.execute("PRAGMA schema_version").fetchone()[0] == 0:
                # The first writer may have created the file but not committed
                # the schema and initial record yet.
                yield None
                return
            yield db

    def remember(
        self,
        text: str,
        *,
        reference_id: str,
        session_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> MemoryRecord:
        """Replace an existing reference. Exact retries preserve its original recency."""
        _validate_string(reference_id, "reference_id")
        _validate_string(session_id, "session_id")
        _validate_string(text, "text")
        if _is_private_session("main", session_id, None, None):
            raise ValueError("cannot store records from an incognito session")
        record = MemoryRecord(reference_id, text, session_id, metadata)
        with self._open(write=True, create=True) as db:
            assert db is not None
            previous = db.execute(_SELECT + " WHERE r.reference_id = ?", (reference_id,)).fetchone()
            if previous is not None:
                if _record(previous) == record:
                    return record
                self._delete(db, reference_id)
            cursor = db.execute(
                "INSERT INTO records(reference_id, session_id, metadata) VALUES (?, ?, ?)",
                (reference_id, session_id, record._metadata_json),
            )
            db.execute(
                "INSERT INTO record_text(rowid, text) VALUES (?, ?)", (cursor.lastrowid, text)
            )
        return record

    def get(self, reference_id: str) -> MemoryRecord | None:
        _validate_string(reference_id, "reference_id")
        with self._open() as db:
            if db is None:
                return None
            row = db.execute(_SELECT + " WHERE r.reference_id = ?", (reference_id,)).fetchone()
            return _record(row) if row else None

    @staticmethod
    def _delete(db: sqlite3.Connection, reference_id: str) -> bool:
        row = db.execute(
            "SELECT seq FROM records WHERE reference_id = ?", (reference_id,)
        ).fetchone()
        if row is None:
            return False
        db.execute("DELETE FROM records WHERE seq = ?", row)
        db.execute("DELETE FROM record_text WHERE rowid = ?", row)
        # Merge deleted terms before the host snapshots this database. The
        # FTS5 secure-delete option would change the on-disk index format.
        db.execute("INSERT INTO record_text(record_text) VALUES('optimize')")
        return True

    def remove(self, reference_id: str) -> bool:
        _validate_string(reference_id, "reference_id")
        with self._open(write=True) as db:
            return db is not None and self._delete(db, reference_id)

    def recent(self, *, limit: int = 6) -> list[MemoryRecord]:
        """Return the most recently changed records across this subject's sessions."""
        _validate_limit(limit)
        with self._open() as db:
            if db is None:
                return []
            return [
                _record(row)
                for row in db.execute(_SELECT + " ORDER BY r.seq DESC LIMIT ?", (limit,))
            ]

    def search(self, query: str, *, limit: int = 20) -> list[MemoryRecord]:
        """Rank matching records by BM25, resolving ties in favor of newer records."""
        _validate_limit(limit)
        if not isinstance(query, str) or "\x00" in query:
            raise ValueError("query must be a string without NUL characters")
        # Keep short identifiers and numbers without letting conversational
        # filler words fill the match budget when nothing relevant is stored.
        terms = [
            term
            for term in keyword_query_terms(query)
            if not is_query_stop_word_token(term.lower())
        ]
        match = build_fallback_fts_query(" ".join(terms[:64]))
        if not match or not limit:
            return []
        with self._open() as db:
            if db is None:
                return []
            rows = db.execute(
                """SELECT r.reference_id, t.text, r.session_id, r.metadata, t.rank
                   FROM record_text t JOIN records r ON t.rowid = r.seq
                   WHERE record_text MATCH ? ORDER BY t.rank, r.seq DESC LIMIT ?""",
                (match, limit),
            )
            return [_record(row) for row in rows]
