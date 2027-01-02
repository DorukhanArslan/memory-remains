"""Recheck local authorization and indexed content at each helper release boundary."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from memory_remains.bootstrap.files import read_workspace_bootstrap_file
from memory_remains.index.identity import INDEX_ARCHIVE_OWNERS_TABLE, INDEX_SOURCES_TABLE, hash_text
from memory_remains.index.sqlite_store import SQLiteMemoryStore, read_index_source
from memory_remains.privacy import blocked_sessions
from memory_remains.session_visibility import (
    SessionVisibilityContext,
    extract_transcript_identity_from_sessions_memory_hit,
    filter_memory_search_hits_by_session_visibility,
)

if TYPE_CHECKING:
    from memory_remains.client import Memory


def live_digest(memory: Memory, path: str) -> str | None:
    root = memory.workspace.root
    file = read_workspace_bootstrap_file(root / path, root)
    if file.content is None:
        return None
    ledger = memory.store.artifact_provenance
    if ledger is not None:
        record = ledger.read(workspace_dir=root, relative_path=path, require_valid=True)
        if record is not None and record.origin_class == "untrusted":
            return None
    return hash_text(file.content)


class LocalSources:
    """Hold only paths and digests of files actually used, including across cache hits."""

    def __init__(self, memory: Memory):
        self.memory = memory
        self.files: dict[str, str] = {}
        self.valid = True
        self.sessions: dict[str, tuple[str, str | None]] = {}
        self._hits: list[dict[str, Any]] = []
        self._scope: Mapping[str, Any] = {}
        self._visibility: SessionVisibilityContext | None = None

    def pin(self, path: str, digest: str | None) -> None:
        if not digest or self.files.setdefault(path, digest) != digest:
            self.valid = False
            raise PermissionError("The memory source changed")

    def before_get(self, path: str) -> None:
        relative, _ = self.memory.workspace.resolve_memory_read_path(path)
        self.pin(relative, live_digest(self.memory, relative))

    def pin_search(
        self,
        hits: Sequence[Mapping[str, Any]],
        revision: int,
        scope: Mapping[str, Any] | None,
        visibility: SessionVisibilityContext | None,
    ) -> bool:
        """Pin one index snapshot. The helper checks current() before returning the hits."""
        store = self.memory.store
        if not isinstance(store, SQLiteMemoryStore):
            return False
        self._scope, self._visibility = scope or {}, visibility
        with store._search_connection(None) as db:
            if store.index_revision(db=db) != revision:
                return False
            for hit in hits:
                path, kind = hit["path"], hit["source"]
                if kind != "memory" and not (kind == "sessions" and scope):
                    return False
                row = db.execute(
                    f"SELECT hash, session_id FROM {INDEX_SOURCES_TABLE} "
                    f"LEFT JOIN {INDEX_ARCHIVE_OWNERS_TABLE} USING (source, path) "
                    "WHERE source=? AND path=?",
                    (kind, path),
                ).fetchone()
                if not row:
                    return False
                if kind == "memory":
                    self.pin(path, row[0].removeprefix("profile-v1:"))
                else:
                    if self.sessions.setdefault(path, (row[0], row[1])) != tuple(row):
                        return False
                    self._hits.append(
                        {k: hit[k] for k in ("path", "source", "startLine", "endLine")}
                    )
        return True

    def _sessions_current(self) -> bool:
        workspace = self.memory.workspace
        agent = self.memory.config.agent_id
        ids = set()
        for path, (_, owner) in self.sessions.items():
            identity = extract_transcript_identity_from_sessions_memory_hit(path)
            if not identity or (identity["archived"] and not owner):
                return False
            ids.add(owner or identity["stem"])
        if blocked_sessions(agent, ids, workspace.session_catalog, self._visibility):
            return False
        catalog = workspace.session_catalog
        if catalog is None or self._visibility is None:
            return False
        views = [self._visibility]
        # A custom host view can narrow access but may lag a change to the live catalog.
        binding = self._visibility._privacy_source
        if binding is None or binding() != (self._visibility.load_catalog, catalog):
            views.append(SessionVisibilityContext.from_catalog(catalog))
        for view in views:
            if self._hits != filter_memory_search_hits_by_session_visibility(
                self._hits,
                context=view,
                agent_id=agent,
                requester_session_key=self._scope["anchorSessionKey"],
                conversation_recall=self._scope,
            ):
                return False
        live = {
            source.path: source.publication_identity
            for file in workspace.discover_session_transcript_files(paths=set(self.sessions))
            if (source := read_index_source(file)) is not None
        }
        return live == self.sessions

    def current(self) -> bool:
        return (
            self.valid
            and (not self.sessions or self._sessions_current())
            and all(live_digest(self.memory, path) == digest for path, digest in self.files.items())
        )
