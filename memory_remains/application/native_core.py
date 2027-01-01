"""Adapt the built-in memory tools to a PostgreSQL corpus of native Markdown chunks."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from memory_remains.client import Memory, _IndexedMemoryCurator
from memory_remains.config import MemoryConfig
from memory_remains.curation import (
    _hidden_profile_lines,
    MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES,
    CurationError,
)
from memory_remains.embeddings import EmbeddingProvider
from memory_remains.index.chunking import attach_memory_headings, chunk_markdown
from memory_remains.index.preparation import strip_memory_annotation_carriers
from memory_remains.workspace import MemoryWorkspace
from memory_remains.privacy import in_private_session, private_key

from .native_records import NativeRecordBackend, _Lease, _SCOPE
from .postgres import _Snapshot, _DURABLE, _snapshot, _check_diary, PostgresConflictError
from .records import MemoryRecord, RecordStore

_INDEXABLE = re.compile(r"(?:MEMORY|USER|memory/[0-9]{4}-[0-9]{2}-[0-9]{2})\.md")


def _chunks(name: str, data: bytes) -> list[MemoryRecord]:
    text = data.decode("utf-8")
    hidden = _hidden_profile_lines(text) if name == "USER.md" else frozenset()
    chunks = chunk_markdown(
        name,
        strip_memory_annotation_carriers(text),
        per_entry=name in ("USER.md", "MEMORY.md"),
        hidden_lines=hidden,
    )
    return [
        MemoryRecord(
            chunk.id,
            chunk.text,
            name,
            {
                "path": name,
                "startLine": chunk.start_line,
                "endLine": chunk.end_line,
            },
        )
        for chunk in attach_memory_headings(chunks, text, 400, hidden_lines=hidden)
        if chunk.text.strip()
    ]


class NativeWorkspace(MemoryWorkspace):
    """Fetch an individual source only for a file operation, never for SQL search."""

    def __init__(self, folder: Path, lease: _Lease):
        super().__init__(folder)
        self.lease = lease
        self.backend = NativeRecordBackend(lease, "memory")
        self._loaded: set[str] = set()
        self._before: _Snapshot = {}
        self._full = False

    def restore(self, name: str | None = None) -> None:
        if self._full or name in self._loaded:
            return
        if name is not None and not _DURABLE.fullmatch(name):
            return
        scope = self.lease.scope
        with self.backend.cursor() as cursor:
            cursor.execute(
                """SELECT path,modified_ns,content FROM native_memory_files
                   WHERE tenant_id=%s AND subject_id=%s AND (%s::text IS NULL OR path=%s)""",
                (*scope, name, name),
            )
            for path, modified, data in cursor:
                if path in self._loaded:
                    continue
                if not _DURABLE.fullmatch(path) or path.endswith(".sqlite3"):
                    raise ValueError("Unexpected path in native memory files")
                _check_diary(self._before, path)
                target = self.root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.parent.resolve() != target.parent:
                    raise ValueError("Redirected native workspace directory")
                with target.open("xb") as handle:
                    handle.write(data)
                os.utime(target, ns=(modified, modified))
                self._before[path] = (modified, data)
                self._loaded.add(path)
        if name is None:
            self._full = True
        else:
            self._loaded.add(name)

    def append_daily_memory(self, rel_path: str, entry: str, **options: Any) -> Path:
        self.restore(rel_path)
        return super().append_daily_memory(rel_path, entry, **options)

    def publish(self) -> int:
        after = _snapshot(self.root)
        if any(name.endswith(".sqlite3") for name in after):
            raise ValueError("Use the native records backend in a native workspace")
        changed = {
            k for k in self._before.keys() | after.keys() if self._before.get(k) != after.get(k)
        }
        if not changed:
            return 0
        with self.backend.transaction(), self.backend.cursor() as cursor:
            self.lease.claim(cursor)
            for name in sorted(changed):
                scope = (*self.lease.scope, name)
                if name not in after:
                    cursor.execute(
                        """DELETE FROM native_memory_files
                           WHERE tenant_id=%s AND subject_id=%s AND path=%s""",
                        scope,
                    )
                else:
                    cursor.execute(
                        """INSERT INTO native_memory_files (tenant_id,subject_id,path,modified_ns,content)
                           VALUES (%s,%s,%s,%s,%s)
                           ON CONFLICT (tenant_id,subject_id,path) DO UPDATE SET
                           content=excluded.content,modified_ns=excluded.modified_ns WHERE %s""",
                        (*scope, *after[name], name in self._before),
                    )
                    if cursor.rowcount != 1:
                        raise PostgresConflictError("Native file was modified without loading it")
                if _INDEXABLE.fullmatch(name):
                    chunks = _chunks(name, after[name][1]) if name in after else []
                    cursor.execute(
                        f"""SELECT reference_id FROM native_memory_records
                            WHERE {_SCOPE} AND session_id=%s""",
                        (*self.backend.scope, name),
                    )
                    removed = {row[0] for row in cursor} - {chunk.reference_id for chunk in chunks}
                    self.backend.write(chunks, list(removed), False)
        self._before = after
        self._loaded.update(changed)
        return len(changed)


class NativeCore:
    """Implement the search manager interface used by Memory.search and automatic Dreaming."""

    session_catalog = None
    artifact_provenance = None

    def __init__(
        self,
        workspace: NativeWorkspace,
        config: MemoryConfig,
        provider: EmbeddingProvider | None,
        mode: str,
        fallback: str,
    ):
        self.bound_workspace = workspace
        self.config = config
        self.flags = config.effective_flags()
        self.embeddings = provider if mode != "keyword" else None
        self.records = RecordStore(
            workspace.root,
            backend=workspace.backend,
            embedding_provider=provider,
            search_mode=mode,
            vector_weight=config.vector_weight,
            text_weight=config.text_weight,
            embedding_fallback=fallback,
        )

    def index_identity(self) -> dict[str, str]:
        return {"status": "valid"}

    def count_chunks(self) -> int:
        backend = self.bound_workspace.backend
        with backend.cursor() as cursor:
            cursor.execute(
                f"SELECT count(*) FROM native_memory_records WHERE {_SCOPE}", backend.scope
            )
            return cursor.fetchone()[0]

    def reindex(self, workspace: MemoryWorkspace) -> int:
        if workspace.root != self.bound_workspace.root:
            raise ValueError("Cannot publish another subject's notes")
        return self.bound_workspace.publish()

    def reindex_sources(self, workspace: MemoryWorkspace, *, sources: Any) -> int:
        return self.reindex(workspace) if "memory" in sources else 0

    def search(
        self,
        query: str,
        *,
        max_results: int,
        min_score: float,
        sources: set[str] | None,
        signal: Any,
        **options: Any,
    ) -> list[dict[str, Any]]:
        if in_private_session() or private_key(options.get("session_key")):
            return []
        if sources is not None and "memory" not in sources:
            return []
        signal.throw_if_aborted()
        rows = self.records.search(query, limit=max_results, min_score=min_score)
        signal.throw_if_aborted()
        return [
            dict(row.metadata, source="memory", snippet=row.text, score=row.score) for row in rows
        ]


class _NativeCurator(_IndexedMemoryCurator):
    """Load the source before the curator establishes its local conflict checks."""

    workspace: NativeWorkspace

    def _read_target(self, name: str) -> str | None:
        # The profile is read by ordinary recall. Keep it in PostgreSQL until an edit.
        ws = self.workspace
        if name == "USER.md" and not ws._full and name not in ws._loaded:
            with ws.backend.cursor() as cursor:
                cursor.execute(
                    """SELECT content FROM native_memory_files
                       WHERE tenant_id=%s AND subject_id=%s AND path=%s""",
                    (*ws.lease.scope, name),
                )
                row = cursor.fetchone()
                if not row:
                    return None
                if len(row[0]) > MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES:
                    raise CurationError("Profile exceeds the workspace byte limit")
                return row[0].decode("utf-8")
        self.workspace.restore(name)
        return super()._read_target(name)

    def _edit(self, operation: str, name: str, edit: Any, **options: Any) -> Any:
        self.workspace.restore(name)
        return super()._edit(operation, name, edit, **options)

    def append_daily_note(
        self, text: str, *, date: str | None = None, memory_flush: bool = False
    ) -> Any:
        day = self.today() if date is None else date
        self.workspace.restore(f"memory/{day}.md")
        return super().append_daily_note(text, date=day, memory_flush=memory_flush)


@dataclass(frozen=True)
class NativeMemory(Memory):
    workspace: NativeWorkspace
    # Memory is annotated for the original concrete SQLite implementation.
    # The tool dispatcher also accepts independent managers by structural typing.
    store: Any

    def get(self, path: str, **options: Any) -> dict:
        self.workspace.restore(path)
        return super().get(path, **options)

    def curator(self, **options: Any) -> _NativeCurator:
        base = super().curator(**options)
        curator = _NativeCurator(
            self.workspace.root,
            flags=base.flags,
            layout=base.layout,
            policy=base.policy,
            timezone=options.get("timezone", "UTC"),
            now_ms=options.get("now_ms"),
            after_write=base.after_write,
        )
        curator.workspace = self.workspace
        curator._index_after_write = base.after_write
        return curator
