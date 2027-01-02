"""Copy a locked PostgresStorage snapshot without modifying the rollback source."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from .native_core import _INDEXABLE, _chunks
from .native_records import _cursor
from .postgres import PostgresConflictError, PostgresStorage, _snapshot, _validate_id
from .records import MemoryRecord
from .sqlite_records import SQLiteRecords, _DATABASE

if TYPE_CHECKING:
    from .native import NativePostgresStorage


@dataclass(frozen=True)
class SnapshotMigration:
    """A dry run returns counts. A verified import also returns a rollback token."""

    snapshot_revision: int
    records: int
    files: int
    chunks: int
    forgotten: int
    migration_id: UUID | None = None


def _records(folder: Path) -> tuple[list[MemoryRecord], list[str], dict[str, list[str]]]:
    raw = SQLiteRecords(folder)
    with raw._open() as db:
        if db is None:
            return [], [], {}
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("The snapshot database failed its integrity check")
        expected = db.execute("SELECT count(*) FROM records").fetchone()[0]
        texts = db.execute("SELECT count(*) FROM record_text").fetchone()[0]
        forgotten = []
        evicted: dict[str, list[str]] = {}
        if raw._modern(db):
            for child, parent in db.execute(
                "SELECT child,parent FROM record_sources WHERE child NOT IN (SELECT reference_id FROM records)"
            ):
                evicted.setdefault(child, []).append(parent)
            # A missing root may never have been a child. Its empty ancestry is
            # still authoritative for every retained reference that cites it.
            for (parent,) in db.execute(
                "SELECT DISTINCT parent FROM record_sources WHERE parent NOT IN (SELECT reference_id FROM records)"
            ):
                evicted.setdefault(parent, [])
            forgotten = [row[0] for row in db.execute("SELECT reference_id FROM forgotten")]
    rows = raw.recent(expected + 1)[::-1]
    if len(rows) != expected or texts != expected:
        raise ValueError("The snapshot contains orphaned record text or identifiers")
    return rows, forgotten, evicted


def _lock_source(cursor: Any, scope: tuple[str, str]) -> int:
    cursor.execute(
        """SELECT revision FROM application_memory_subjects
           WHERE tenant_id=%s AND subject_id=%s FOR SHARE""",
        scope,
    )
    source = cursor.fetchone()
    if not source:
        raise ValueError("No snapshot exists for this subject")
    return source[0]


def migrate(storage: NativePostgresStorage, subject_id: str, dry_run: bool) -> SnapshotMigration:
    _validate_id(subject_id, "subject_id")
    if type(dry_run) is not bool:
        raise ValueError("dry_run must be a boolean")
    connection = storage._connection
    scope = (storage._tenant_id, subject_id)
    snapshot = PostgresStorage(connection, tenant_id=storage._tenant_id)
    with connection.transaction(), _cursor(connection) as cursor:
        revision = _lock_source(cursor, scope)
        with snapshot.workspace(subject_id) as source:
            folder = source / "subjects" / subject_id
            files = _snapshot(folder)
            files.pop(_DATABASE, None)
            rows, forgotten, evicted = _records(folder)
        chunks = [
            row
            for path, (_, data) in files.items()
            if _INDEXABLE.fullmatch(path)
            for row in _chunks(path, data)
        ]
        with storage.workspace(subject_id):
            records = storage.backend(subject_id)
            lease = records.lease
            if lease.revision is not None:
                raise PostgresConflictError("Migration requires an empty native subject")
            counts = (revision, len(rows), len(files), len(chunks), len(forgotten))
            if dry_run:
                return SnapshotMigration(*counts)
            lease.claim(cursor)
            if forgotten:
                cursor.execute(
                    """INSERT INTO native_memory_forgotten
                       SELECT %s,%s,'records',unnest(%s::text[])""",
                    (*scope, forgotten),
                )
            records.write(rows, [], True)
            if evicted:
                cursor.executemany(
                    "INSERT INTO native_memory_evictions VALUES(%s,%s,'records',%s,%s)",
                    [(*scope, child, parents) for child, parents in evicted.items()],
                )
                cursor.execute(
                    "SELECT reference_id,sources FROM native_memory_evictions WHERE tenant_id=%s AND subject_id=%s AND corpus='records'",
                    scope,
                )
                if dict(cursor.fetchall()) != evicted:
                    raise ValueError("Evicted record lineage verification failed")
            workspace = storage._active
            assert workspace is not None
            workspace.backend.write(chunks, [], True)
            if files:
                cursor.executemany(
                    "INSERT INTO native_memory_files VALUES (%s,%s,%s,%s,%s)",
                    [
                        (*scope, name, modified, content)
                        for name, (modified, content) in files.items()
                    ],
                )
            cursor.execute(
                """SELECT path,modified_ns,content FROM native_memory_files
                   WHERE tenant_id=%s AND subject_id=%s""",
                scope,
            )
            actual = {name: (modified, content) for name, modified, content in cursor}
            if (
                files != actual
                or rows != records.recent(len(rows) + 1)[::-1]
                or chunks != workspace.backend.recent(len(chunks) + 1)[::-1]
                or set(forgotten) != records.forgotten(forgotten)
            ):
                raise ValueError("Snapshot verification failed. No data was imported.")
            cursor.execute(
                """UPDATE native_memory_subjects SET migration_id=revision,migrated_from=%s
                   WHERE tenant_id=%s AND subject_id=%s""",
                (revision, *scope),
            )
            return SnapshotMigration(*counts, lease.owner)


def rollback(storage: NativePostgresStorage, subject_id: str, migration_id: UUID) -> None:
    _validate_id(subject_id, "subject_id")
    if not isinstance(migration_id, UUID):
        raise ValueError("A successful migration token is required")
    scope = (storage._tenant_id, subject_id)
    connection = storage._connection
    with connection.transaction(), _cursor(connection) as cursor:
        source = _lock_source(cursor, scope)
        cursor.execute(
            """DELETE FROM native_memory_subjects WHERE tenant_id=%s AND subject_id=%s
               AND revision=migration_id AND migration_id=%s AND migrated_from=%s""",
            (*scope, migration_id, source),
        )
        if cursor.rowcount != 1:
            raise PostgresConflictError(
                "Migration is absent, has a different token or changed after verification"
            )
