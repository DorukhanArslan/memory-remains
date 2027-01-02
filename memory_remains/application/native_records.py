"""PostgreSQL retrieval primitives for the application ranking pipeline."""

from __future__ import annotations

import json
import unicodedata
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from .postgres import PostgresConflictError, _driver
from .records import MemoryRecord, SearchCapabilityError, search_terms


class PostgresCapabilityError(SearchCapabilityError):
    """A requested PostgreSQL search capability is unavailable."""


def _cursor(connection: Any) -> Any:
    tuple_row, _ = _driver()
    return connection.cursor(row_factory=tuple_row)


@dataclass
class _Lease:
    connection: Any
    scope: tuple[str, str]
    revision: UUID | None
    vectors: bool
    owner: UUID = field(default_factory=uuid4)
    active: bool = True

    def claim(self, cursor: Any) -> None:
        """Fail fast on an active writer, then reject stale workspaces at READ COMMITTED."""
        cursor.execute(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))",
            (json.dumps(self.scope),),
        )
        if not cursor.fetchone()[0]:
            raise PostgresConflictError("Another writer is editing this subject")
        if self.revision is None:
            cursor.execute(
                """INSERT INTO native_memory_subjects AS s (tenant_id,subject_id,revision)
                   VALUES (%s,%s,%s) ON CONFLICT (tenant_id,subject_id) DO UPDATE
                   SET revision = excluded.revision WHERE s.revision = excluded.revision""",
                (*self.scope, self.owner),
            )
        else:
            cursor.execute(
                """UPDATE native_memory_subjects SET revision = %s
                   WHERE tenant_id = %s AND subject_id = %s AND revision IN (%s,%s)""",
                (self.owner, *self.scope, self.revision, self.owner),
            )
        if cursor.rowcount != 1:
            raise PostgresConflictError("Subject changed since this workspace was opened")


def _fold(text: str) -> str:
    # Normalize both sides before sending terms to the simple PostgreSQL dictionary.
    return "".join(
        ch for ch in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(ch)
    )


def _row(row: tuple[Any, ...]) -> MemoryRecord:
    ref, text, session, metadata, sources, *score = row
    return MemoryRecord(
        ref,
        text,
        session,
        json.loads(metadata),
        score[0] if score else 0.0,
        source_ids=tuple(sources),
    )


_COLUMNS = "reference_id, body, session_id, metadata, sources"
_SCOPE = "tenant_id=%s AND subject_id=%s AND corpus=%s"
_SELECT = f"SELECT {_COLUMNS} FROM native_memory_records WHERE {_SCOPE}"
_ALLOWED = " AND (%s::text[] IS NULL OR reference_id = ANY(%s::text[]))"
# Preferences are injected separately. A note search does not authorize sending
# the private profile to the document embedding provider.
_EMBEDDABLE = " AND (corpus != 'memory' OR session_id != 'USER.md')"


class NativeRecordBackend:
    """One corpus of a trusted subject. SQL owns scope, filtering and bounded candidate reads."""

    def __init__(self, lease: _Lease, corpus: str = "records"):
        self.lease = lease
        self.scope = (*lease.scope, corpus)

    def transaction(self) -> AbstractContextManager[Any]:
        if not self.lease.active:
            raise RuntimeError("Native workspace is closed")
        return self.lease.connection.transaction()

    def cursor(self) -> Any:
        if not self.lease.active:
            raise RuntimeError("Native workspace is closed")
        return _cursor(self.lease.connection)

    def get(self, reference_id: str) -> MemoryRecord | None:
        with self.cursor() as cursor:
            cursor.execute(_SELECT + " AND reference_id=%s", (*self.scope, reference_id))
            result = cursor.fetchone()
            return _row(result) if result else None

    def recent(self, limit: int) -> list[MemoryRecord]:
        with self.cursor() as cursor:
            cursor.execute(_SELECT + " ORDER BY seq DESC LIMIT %s", (*self.scope, limit))
            return [_row(row) for row in cursor]

    def forgotten(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        with self.cursor() as cursor:
            cursor.execute(
                f"SELECT reference_id FROM native_memory_forgotten WHERE {_SCOPE} "
                "AND reference_id = ANY(%s)",
                (*self.scope, ids),
            )
            return {row[0] for row in cursor}

    def write(
        self, records: list[MemoryRecord], deletes: list[str], insert_only: bool
    ) -> tuple[int, int]:
        if not records and not deletes:
            return 0, 0
        with self.transaction(), self.cursor() as cursor:
            self.lease.claim(cursor)
            ids = [r.reference_id for r in records]
            if self.forgotten(ids + [ref for r in records for ref in r.source_ids]):
                raise ValueError("A forgotten record or source cannot be restored")
            if insert_only and ids:
                cursor.execute(
                    f"SELECT 1 FROM native_memory_records WHERE {_SCOPE} "
                    "AND reference_id = ANY(%s) LIMIT 1",
                    (*self.scope, ids),
                )
                if cursor.fetchone():
                    raise ValueError("Duplicate reference_id")
            if self.scope[2] == "records":
                # Enforce stable provenance under the subject writer lock. Retain no
                # content when evicting an intermediate row before cascade cleanup.
                if deletes:
                    cursor.execute(
                        f"""INSERT INTO native_memory_evictions
                            SELECT tenant_id,subject_id,corpus,reference_id,sources
                            FROM native_memory_records WHERE {_SCOPE}
                            AND reference_id=ANY(%s)
                            ON CONFLICT DO NOTHING""",
                        (*self.scope, deletes),
                    )
                if ids:
                    derived = [r.reference_id for r in records if r.source_ids]
                    cursor.execute(
                        f"""SELECT reference_id,sources FROM native_memory_records
                            WHERE {_SCOPE} AND reference_id=ANY(%s)
                            AND (cardinality(sources)>0 OR reference_id=ANY(%s))
                            UNION ALL SELECT reference_id,sources FROM native_memory_evictions
                            WHERE {_SCOPE} AND reference_id=ANY(%s)""",
                        (*self.scope, ids, derived, *self.scope, ids),
                    )
                    prior = dict(cursor.fetchall())
                    if any(
                        r.reference_id in prior and set(prior[r.reference_id]) != set(r.source_ids)
                        for r in records
                    ):
                        raise ValueError("record lineage is immutable, use a new reference")
                    if prior:
                        cursor.execute(
                            f"DELETE FROM native_memory_evictions WHERE {_SCOPE} AND reference_id=ANY(%s)",
                            (*self.scope, list(prior)),
                        )
            deleted = self._delete(cursor, deletes)
            if not records:
                return 0, deleted
            # A single statement works for a batch of arbitrary size without a per-row
            # round trip. Do not recompute the tsvector for identical retries.
            reset = (
                ", embedding = CASE WHEN r.body = excluded.body THEN r.embedding END"
                if self.lease.vectors
                else ""
            )
            cursor.execute(
                f"""WITH incoming AS (
                      SELECT * FROM json_to_recordset(%s::json)
                      AS x(position int, ref text, body text, session_id text, metadata text,
                           sources text[], folded text)
                    )
                    INSERT INTO native_memory_records AS r
                    (tenant_id,subject_id,corpus,{_COLUMNS},lexical)
                    SELECT %s,%s,%s,i.ref,i.body,i.session_id,i.metadata,i.sources,
                           to_tsvector('simple', i.folded)
                    FROM incoming i WHERE NOT EXISTS (
                       SELECT 1 FROM native_memory_records WHERE {_SCOPE}
                       AND reference_id=i.ref AND body=i.body AND session_id=i.session_id
                       AND metadata=i.metadata AND sources=i.sources
                    )
                    ORDER BY i.position
                    ON CONFLICT (tenant_id,subject_id,corpus,reference_id) DO UPDATE SET
                     body=excluded.body, session_id=excluded.session_id, metadata=excluded.metadata,
                     sources=excluded.sources, lexical=excluded.lexical, seq=excluded.seq,
                     provider=CASE WHEN r.body=excluded.body THEN r.provider END {reset}""",
                (
                    json.dumps(
                        [
                            dict(
                                position=i,
                                ref=r.reference_id,
                                body=r.text,
                                session_id=r.session_id,
                                metadata=r._metadata_json,
                                sources=r.source_ids,
                                folded=_fold(r.text),
                            )
                            for i, r in enumerate(records)
                        ],
                        ensure_ascii=False,
                    ),
                    *self.scope,
                    *self.scope,
                ),
            )
            return cursor.rowcount, deleted

    def _delete(self, cursor: Any, ids: list[str]) -> int:
        if not ids:
            return 0
        cursor.execute(
            f"DELETE FROM native_memory_records WHERE {_SCOPE} AND reference_id=ANY(%s)",
            (*self.scope, ids),
        )
        return cursor.rowcount

    def cascade(self, reference_id: str, dry_run: bool) -> dict[str, tuple[str, ...]]:
        return self.cascade_many([reference_id], dry_run)[0]

    def cascade_many(
        self, roots: list[str], dry_run: bool
    ) -> tuple[dict[str, tuple[str, ...]], set[str]]:
        with self.transaction(), self.cursor() as cursor:
            if not dry_run:
                self.lease.claim(cursor)
            cursor.execute(
                f"""WITH RECURSIVE graph AS NOT MATERIALIZED (
                      SELECT reference_id,sources,true AS live FROM native_memory_records WHERE {_SCOPE}
                      UNION ALL SELECT reference_id,sources,false FROM native_memory_evictions WHERE {_SCOPE}
                    ), affected(id) AS (
                      SELECT unnest(%s::text[]) COLLATE "C" UNION
                      SELECT reference_id FROM graph JOIN affected ON sources @> ARRAY[affected.id]
                    )
                    SELECT id,sources,live FROM affected LEFT JOIN graph ON reference_id=id ORDER BY id""",
                (*self.scope, *self.scope, roots),
            )
            rows = cursor.fetchall()
            links = {ref: tuple(sources or ()) for ref, sources, _ in rows}
            present = {ref for ref, _, live in rows if live}
            if not dry_run:
                cursor.execute(
                    """INSERT INTO native_memory_forgotten
                       SELECT %s,%s,%s,unnest(%s::text[]) ON CONFLICT DO NOTHING""",
                    (*self.scope, list(links)),
                )
                self._delete(cursor, list(links))
                cursor.execute(
                    f"DELETE FROM native_memory_evictions WHERE {_SCOPE} AND reference_id=ANY(%s)",
                    (*self.scope, list(links)),
                )
            return links, present

    def rebuild(self) -> None:
        """Reapply the same Unicode fold in bounded batches and refresh only this corpus."""
        with self.transaction(), self.cursor() as cursor:
            self.lease.claim(cursor)
            last = 0
            while True:
                cursor.execute(
                    f"""SELECT seq, reference_id, body FROM native_memory_records
                        WHERE {_SCOPE} AND seq>%s ORDER BY seq LIMIT 256""",
                    (*self.scope, last),
                )
                rows = cursor.fetchall()
                if not rows:
                    return
                last = rows[-1][0]
                cursor.execute(
                    f"""UPDATE native_memory_records SET lexical=to_tsvector('simple', x.folded)
                        FROM unnest(%s::text[], %s::text[]) x(ref,folded)
                        WHERE {_SCOPE} AND reference_id=x.ref""",
                    ([row[1] for row in rows], [_fold(row[2]) for row in rows], *self.scope),
                )

    def keyword(
        self, query: str, limit: int, allowed: set[str] | None, prefix: bool = False
    ) -> list[MemoryRecord]:
        terms = [_fold(term) for term in search_terms(query)]
        terms = [t[:5] + ":*" if prefix and len(t) >= 5 else t for t in terms if t]
        if not terms or not limit:
            return []
        permitted = None if allowed is None else list(allowed)
        # All tokens are literal Unicode words. Only this code supplies tsquery operators.
        with self.cursor() as cursor:
            cursor.execute(
                f"""WITH q AS (SELECT to_tsquery('simple',%s) AS terms)
                    SELECT {_COLUMNS},ts_rank(lexical,terms,0) AS rank
                    FROM native_memory_records CROSS JOIN q WHERE {_SCOPE} {_ALLOWED}
                    AND lexical @@ terms ORDER BY rank DESC,seq DESC LIMIT %s""",
                (" | ".join(terms[:64]), *self.scope, permitted, permitted, limit),
            )
            # OpenClaw's unnormalized frequency calibration is monotone. Apply it only
            # to retained candidates immediately before the shared hybrid merge.
            return [_row((*row[:-1], row[-1] / (row[-1] + 0.0027))) for row in cursor]

    def require_vectors(self) -> None:
        if not self.lease.vectors:
            raise PostgresCapabilityError(
                "Semantic search requires pgvector. Install the vector extension in a trusted "
                "schema on search_path and rerun initialize(), or select keyword search."
            )

    def pending(
        self, key: str, allowed: set[str] | None, width: int | None = None
    ) -> list[MemoryRecord]:
        self.require_vectors()
        permitted = None if allowed is None else list(allowed)
        with self.cursor() as cursor:
            cursor.execute(
                _SELECT
                + _ALLOWED
                + _EMBEDDABLE
                + " AND (provider IS DISTINCT FROM %s OR embedding IS NULL OR (%s::int IS NOT NULL AND vector_dims(embedding)<>%s)) ORDER BY seq",
                (*self.scope, permitted, permitted, key, width, width),
            )
            return [_row(row) for row in cursor]

    def save_vectors(self, key: str, rows: list[tuple[MemoryRecord, list[float]]]) -> None:
        self.require_vectors()
        if not rows:
            return
        with self.transaction(), self.cursor() as cursor:
            self.lease.claim(cursor)
            cursor.execute(
                f"""UPDATE native_memory_records SET provider=%s, embedding=v.value::vector
                    FROM unnest(%s::text[],%s::text[],%s::text[]) AS v(ref,content,value)
                    WHERE {_SCOPE} AND reference_id=v.ref AND body=v.content""",
                (
                    key,
                    [r.reference_id for r, _ in rows],
                    [r.text for r, _ in rows],
                    [json.dumps(vec, allow_nan=False) for _, vec in rows],
                    *self.scope,
                ),
            )
            if cursor.rowcount != len(rows):
                raise PostgresConflictError("Record changed during embedding")

    def vector(
        self, vector: list[float], key: str, limit: int, allowed: set[str] | None
    ) -> list[MemoryRecord]:
        self.require_vectors()
        permitted = None if allowed is None else list(allowed)
        with self.cursor() as cursor:
            # Exact cosine preserves filtered top-k even for small authorization scopes.
            cursor.execute(
                f"""SELECT {_COLUMNS}, coalesce(nullif(1 - (embedding <=> %s::vector),'NaN'::float8),0) AS similarity
                    FROM native_memory_records WHERE {_SCOPE} {_ALLOWED} {_EMBEDDABLE} AND provider=%s
                    AND vector_dims(embedding)=%s
                    ORDER BY similarity DESC, seq DESC LIMIT %s""",
                (
                    json.dumps(vector, allow_nan=False),
                    *self.scope,
                    permitted,
                    permitted,
                    key,
                    len(vector),
                    limit,
                ),
            )
            return [_row(row) for row in cursor]
