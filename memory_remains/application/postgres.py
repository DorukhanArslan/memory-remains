"""Transactional PostgreSQL snapshots for isolated, short-lived subject workspaces."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from typing import Any

from memory_remains.live import SAFE_ID_RE
from memory_remains.project_name import DIST_NAME, RUNTIME_SLUG

# Only these SDK-owned files may cross the workspace boundary in either direction.
# Search indexes, caller traces, lock files and arbitrary uploads stay local.
_DURABLE = re.compile(
    r"(?:MEMORY|USER|PROACTIVE_PREFERENCES|DREAMS|dreams)\.md"
    r"|memory/(?:dreaming/(?:light|rem|deep)/)?[0-9]{4}-[0-9]{2}-[0-9]{2}\.md"
    r"|memory/\.dreams/(?:short-term-recall|daily-ingestion|phase-signals|consolidation-preimages)\.json"
    r"|\.application/records\.sqlite3"
)
_CASE_ALIAS = re.compile(_DURABLE.pattern, re.ASCII | re.IGNORECASE)
_DIRECTORIES = {
    ".application",
    "memory",
    "memory/.dreams",
    "memory/dreaming",
    "memory/dreaming/light",
    "memory/dreaming/rem",
    "memory/dreaming/deep",
}
_Snapshot = dict[str, tuple[int, bytes]]


def _driver() -> tuple[Any, type[Exception]]:
    """Load the optional psycopg API only when a PostgreSQL operation is requested."""
    try:
        from psycopg.rows import tuple_row
        from psycopg.errors import UndefinedTable
    except ImportError as exc:
        raise ImportError(f"Install {DIST_NAME}[postgres] for PostgreSQL storage") from exc
    return tuple_row, UndefinedTable


class PostgresConflictError(RuntimeError):
    """A concurrent writer published a newer revision of this subject."""


def _validate_id(value: str, label: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) > 255
        or not SAFE_ID_RE.fullmatch(value)
        or not value.strip(".")
    ):
        raise ValueError(f"Invalid {label}")


def _check_diary(files: _Snapshot, name: str) -> None:
    if name in {"DREAMS.md", "dreams.md"} and ("DREAMS.md" in files or "dreams.md" in files):
        raise ValueError("Diary paths differ only by case")


def _snapshot(folder: Path) -> _Snapshot:
    """Read a closed subject workspace. Fail closed on incomplete or redirected files."""
    if not folder.is_dir() or folder.resolve() != folder:
        raise ValueError("Subject workspace is missing or redirected")
    current: _Snapshot = {}

    def visit(directory: Path) -> None:
        for path in directory.iterdir():
            name = path.relative_to(folder).as_posix()
            if name in _DIRECTORIES:
                if not stat.S_ISDIR(path.lstat().st_mode):
                    raise ValueError("Expected a regular subject directory")
                visit(path)
            elif name.lower().startswith(".application/records.sqlite3-"):
                raise ValueError("Close the application database before saving the workspace")
            elif _DURABLE.fullmatch(name):
                _check_diary(current, name)
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("Expected a regular subject file with one link")
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                with os.fdopen(os.open(path, flags), "rb") as source:
                    opened = os.fstat(source.fileno())
                    if not os.path.samestat(info, opened) or opened.st_nlink != 1:
                        raise ValueError("Subject file changed while opening")
                    content = source.read()
                    after = os.fstat(source.fileno())
                    if len(content) != info.st_size or after.st_ctime_ns != info.st_ctime_ns:
                        raise ValueError("Subject file changed while reading")
                    current[name] = (info.st_mtime_ns, content)
            elif name.lower() in _DIRECTORIES or _CASE_ALIAS.fullmatch(name):
                raise ValueError("Unexpected case in subject path")

    visit(folder)
    return current


class PostgresStorage:
    """Use one caller-owned synchronous psycopg 3 connection per active transaction.

    Each workspace runs in a transaction, or a savepoint inside an existing transaction.
    Scope authorization and retry decisions belong to the caller.
    """

    def __init__(self, connection: Any, *, tenant_id: str) -> None:
        _validate_id(tenant_id, "tenant_id")
        self._connection = connection
        self._tenant_id = tenant_id

    def initialize(self) -> None:
        """Create the two tables in the connection's current schema during setup."""
        with self._connection.transaction(), self._connection.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS application_memory_subjects (
                    tenant_id text COLLATE "C" NOT NULL,
                    subject_id text COLLATE "C" NOT NULL,
                    revision bigint NOT NULL,
                    PRIMARY KEY (tenant_id, subject_id)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS application_memory_files (
                    tenant_id text COLLATE "C" NOT NULL,
                    subject_id text COLLATE "C" NOT NULL,
                    path text COLLATE "C" NOT NULL,
                    modified_ns bigint NOT NULL,
                    content bytea NOT NULL,
                    PRIMARY KEY (tenant_id, subject_id, path),
                    FOREIGN KEY (tenant_id, subject_id)
                        REFERENCES application_memory_subjects ON DELETE CASCADE
                )
            """)

    @contextmanager
    def workspace(self, subject_id: str) -> Iterator[Path]:
        """Restore one subject and publish changed files after a successful close."""
        _validate_id(subject_id, "subject_id")
        tuple_row, _ = _driver()

        scope = (self._tenant_id, subject_id)
        with self._connection.transaction(), TemporaryDirectory(prefix=f"{RUNTIME_SLUG}-") as temp:
            root = Path(temp).resolve()
            folder = root / "subjects" / subject_id
            folder.mkdir(parents=True)
            with self._connection.cursor(row_factory=tuple_row) as cursor:
                # A single statement keeps files and revision on the same snapshot
                # even at READ COMMITTED. Take no row lock while the host works.
                cursor.execute(
                    """
                    SELECT revision, path, modified_ns, content
                    FROM application_memory_subjects
                    LEFT JOIN application_memory_files USING (tenant_id, subject_id)
                    WHERE tenant_id = %s AND subject_id = %s
                """,
                    scope,
                )
                before: _Snapshot = {}
                revision = 0
                for revision, name, modified_ns, content in cursor:
                    if name is None:
                        continue
                    if not _DURABLE.fullmatch(name):
                        raise ValueError("Unexpected path in stored subject")
                    _check_diary(before, name)
                    path = folder / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as target:
                        target.write(content)
                    os.utime(path, ns=(modified_ns, modified_ns))
                    before[name] = (modified_ns, content)
            yield root
            after = _snapshot(folder)
            if before != after:
                self._publish(scope, revision, before, after)

    def _publish(
        self,
        scope: tuple[str, str],
        revision: int,
        before: _Snapshot,
        after: _Snapshot,
    ) -> None:
        with self._connection.cursor() as cursor:
            if revision == 0:
                cursor.execute(
                    """
                    INSERT INTO application_memory_subjects (tenant_id, subject_id, revision)
                    VALUES (%s, %s, 1) ON CONFLICT DO NOTHING
                """,
                    scope,
                )
            else:
                cursor.execute(
                    """
                    UPDATE application_memory_subjects SET revision = revision + 1
                    WHERE tenant_id = %s AND subject_id = %s AND revision = %s
                """,
                    (*scope, revision),
                )
            if cursor.rowcount != 1:
                raise PostgresConflictError("Subject changed since this workspace was opened")
            removed = before.keys() - after.keys()
            if removed:
                cursor.execute(
                    """
                    DELETE FROM application_memory_files
                    WHERE tenant_id = %s AND subject_id = %s AND path = ANY(%s)
                """,
                    (*scope, list(removed)),
                )
            changed = [
                (*scope, name, *value) for name, value in after.items() if before.get(name) != value
            ]
            if changed:
                cursor.executemany(
                    """
                    INSERT INTO application_memory_files (tenant_id, subject_id, path, modified_ns, content)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (tenant_id, subject_id, path) DO UPDATE
                    SET modified_ns = EXCLUDED.modified_ns, content = EXCLUDED.content
                """,
                    changed,
                )
