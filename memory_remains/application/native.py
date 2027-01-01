"""Native PostgreSQL storage. Keep search and retrieval inside the caller's transaction."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

from memory_remains.config import MemoryConfig
from memory_remains.embeddings import EmbeddingProvider
from memory_remains.live import SubjectMemory
from memory_remains.project_name import RUNTIME_SLUG, DIST_NAME

from .native_core import NativeCore, NativeMemory, NativeWorkspace
from .native_migration import SnapshotMigration, migrate, rollback
from .native_records import NativeRecordBackend, PostgresCapabilityError, _cursor, _Lease
from .postgres import _validate_id

__all__ = ["NativePostgresStorage", "PostgresCapabilityError"]

# Revision 1 is the base keyword schema. Revision 2 adds lineage and deletion fences.
_SCHEMA = (
    """
    CREATE TABLE native_memory_subjects (
        tenant_id text COLLATE "C" NOT NULL, subject_id text COLLATE "C" NOT NULL,
        revision uuid NOT NULL, migrated_from bigint, migration_id uuid,
        PRIMARY KEY (tenant_id,subject_id)
    );
    CREATE TABLE native_memory_files (
        tenant_id text COLLATE "C" NOT NULL, subject_id text COLLATE "C" NOT NULL,
        path text COLLATE "C" NOT NULL, modified_ns bigint NOT NULL, content bytea NOT NULL,
        PRIMARY KEY (tenant_id,subject_id,path),
        FOREIGN KEY (tenant_id,subject_id) REFERENCES native_memory_subjects ON DELETE CASCADE
    );
    CREATE TABLE native_memory_records (
        tenant_id text COLLATE "C" NOT NULL, subject_id text COLLATE "C" NOT NULL,
        corpus text NOT NULL CHECK (corpus IN ('records','memory')),
        reference_id text COLLATE "C" NOT NULL, session_id text COLLATE "C" NOT NULL,
        seq bigserial NOT NULL, body text NOT NULL, metadata text NOT NULL,
        lexical tsvector NOT NULL, provider text,
        PRIMARY KEY (tenant_id,subject_id,corpus,reference_id),
        FOREIGN KEY (tenant_id,subject_id) REFERENCES native_memory_subjects ON DELETE CASCADE
    );
    CREATE INDEX native_memory_lexical ON native_memory_records USING gin (lexical);
    CREATE INDEX native_memory_recent ON native_memory_records (tenant_id,subject_id,corpus,seq);
    CREATE INDEX native_memory_paths ON native_memory_records (tenant_id,subject_id,session_id)
        WHERE corpus='memory';
    """,
    """
    ALTER TABLE native_memory_records ADD COLUMN sources text[] COLLATE "C" NOT NULL DEFAULT '{}';
    CREATE INDEX native_memory_sources ON native_memory_records USING gin (sources);
    CREATE TABLE native_memory_forgotten (
        tenant_id text COLLATE "C" NOT NULL, subject_id text COLLATE "C" NOT NULL,
        corpus text NOT NULL, reference_id text COLLATE "C" NOT NULL,
        PRIMARY KEY (tenant_id,subject_id,corpus,reference_id),
        FOREIGN KEY (tenant_id,subject_id) REFERENCES native_memory_subjects ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE native_memory_evictions (
        tenant_id text COLLATE "C" NOT NULL, subject_id text COLLATE "C" NOT NULL,
        corpus text NOT NULL, reference_id text COLLATE "C" NOT NULL,
        sources text[] COLLATE "C" NOT NULL,
        PRIMARY KEY (tenant_id,subject_id,corpus,reference_id),
        FOREIGN KEY (tenant_id,subject_id) REFERENCES native_memory_subjects ON DELETE CASCADE
    );
    CREATE INDEX native_memory_evicted_sources ON native_memory_evictions USING gin (sources);
    """,
)


class NativePostgresStorage:
    """Bind one checked-out synchronous psycopg 3 connection to one trusted tenant."""

    def __init__(self, connection: Any, *, tenant_id: str):
        _validate_id(tenant_id, "tenant_id")
        self._connection = connection
        self._tenant_id = tenant_id
        self._active: NativeWorkspace | None = None

    def initialize(self) -> None:
        """Install or upgrade the schema. Enable vector search when pgvector is visible."""
        with _cursor(self._connection) as cursor, self._connection.transaction():
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('native_memory_schema'))")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS native_memory_schema (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    version integer NOT NULL
                )
            """)
            cursor.execute("SELECT version FROM native_memory_schema")
            row = cursor.fetchone()
            version = row[0] if row else 0
            if not 0 <= version <= len(_SCHEMA):
                raise PostgresCapabilityError("Unsupported native memory schema revision")
            for step in _SCHEMA[version:]:
                cursor.execute(step)
            cursor.execute(
                """INSERT INTO native_memory_schema (version) VALUES (%s)
                   ON CONFLICT (singleton) DO UPDATE SET version = excluded.version""",
                (len(_SCHEMA),),
            )
            cursor.execute("SELECT to_regtype('vector') IS NOT NULL")
            if cursor.fetchone()[0]:
                cursor.execute(
                    "ALTER TABLE native_memory_records ADD COLUMN IF NOT EXISTS embedding vector"
                )

    def _lease(self, subject_id: str) -> _Lease:
        scope = (self._tenant_id, subject_id)
        with _cursor(self._connection) as cursor:
            cursor.execute(
                """
                SELECT (SELECT revision FROM native_memory_subjects
                        WHERE tenant_id=%s AND subject_id=%s),
                       EXISTS(SELECT 1 FROM pg_attribute
                              WHERE attrelid='native_memory_records'::regclass
                              AND attname='embedding' AND NOT attisdropped),
                       to_regtype('vector') IS NOT NULL,
                       (SELECT version FROM native_memory_schema)
            """,
                scope,
            )
            revision, vectors, visible, version = cursor.fetchone()
            if version != len(_SCHEMA):
                raise PostgresCapabilityError(
                    "Mismatched native schema. Run initialize() to upgrade."
                )
            if vectors and not visible:
                raise PostgresCapabilityError("Add the trusted pgvector schema to search_path")
            return _Lease(self._connection, scope, revision, vectors)

    @contextmanager
    def workspace(self, subject_id: str) -> Iterator[Path]:
        """Own a transaction or nested savepoint and a lazy workspace for core file operations."""
        _validate_id(subject_id, "subject_id")
        if self._active is not None:
            raise RuntimeError("Use a separate connection for each active workspace")
        try:
            from psycopg.errors import UndefinedTable
        except ImportError as exc:
            raise ImportError(f"Install {DIST_NAME}[postgres] for PostgreSQL storage") from exc
        with self._connection.transaction(), TemporaryDirectory(prefix=f"{RUNTIME_SLUG}-") as temp:
            root = Path(temp).resolve()
            folder = root / "subjects" / subject_id
            folder.mkdir(parents=True)
            try:
                lease = self._lease(subject_id)
            except UndefinedTable as exc:
                raise PostgresCapabilityError(
                    "Native memory schema is missing. Check search_path and run initialize()."
                ) from exc
            workspace = NativeWorkspace(folder, lease)
            self._active = workspace
            try:
                yield root
                workspace.publish()
            finally:
                lease.active = False
                self._active = None

    def backend(self, subject_id: str) -> NativeRecordBackend:
        """Provide the currently open subject's records to ApplicationMemory."""
        if self._active is None or self._active.lease.scope != (self._tenant_id, subject_id):
            raise RuntimeError("No matching native workspace")
        return NativeRecordBackend(self._active.lease)

    def open_subject(
        self,
        *,
        workspace_dir: Path,
        subject_id: str,
        embedding_provider: EmbeddingProvider | None = None,
        dreaming: bool = False,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        search_mode: str = "keyword",
        vector_weight: float = 0.7,
        text_weight: float = 0.3,
        embedding_fallback: str = "error",
    ) -> SubjectMemory:
        backend = self.backend(subject_id)
        workspace = self._active
        if workspace is None or workspace.root != workspace_dir / "subjects" / subject_id:
            raise ValueError("Mismatched native subject directory")
        if search_mode != "keyword" and embedding_fallback == "error":
            backend.require_vectors()
        if dreaming:
            workspace.restore()
        config = MemoryConfig(
            workspace.root,
            session_search=False,
            vector_weight=vector_weight,
            text_weight=text_weight,
        )
        store = NativeCore(workspace, config, embedding_provider, search_mode, embedding_fallback)
        memory = NativeMemory(config, workspace, store)
        return SubjectMemory(
            subject_id=subject_id,
            memory=memory._with_dreaming(on_event=on_event) if dreaming else memory,
        )

    def migrate_snapshot(self, subject_id: str, *, dry_run: bool = True) -> SnapshotMigration:
        """Inspect a legacy subject, or import and verify it in one transaction."""
        return migrate(self, subject_id, dry_run)

    def rollback_migration(self, subject_id: str, migration_id: UUID) -> None:
        """Remove only an unchanged import while its original snapshot is still available."""
        rollback(self, subject_id, migration_id)
