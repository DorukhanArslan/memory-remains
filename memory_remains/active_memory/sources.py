"""Recheck local authorization and indexed content at each helper release boundary."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from memory_remains.bootstrap.files import read_workspace_bootstrap_file
from memory_remains.index.identity import INDEX_SOURCES_TABLE, hash_text
from memory_remains.index.sqlite_store import SQLiteMemoryStore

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

    def pin(self, path: str, digest: str | None) -> None:
        if not digest or self.files.setdefault(path, digest) != digest:
            self.valid = False
            raise PermissionError("The memory source changed")

    def before_get(self, path: str) -> None:
        relative, _ = self.memory.workspace.resolve_memory_read_path(path)
        self.pin(relative, live_digest(self.memory, relative))

    def check_search(self, paths: Iterable[str], revision: int | None) -> bool:
        store = self.memory.store
        if not isinstance(store, SQLiteMemoryStore):
            return False
        with store._search_connection(None) as db:
            if store.index_revision(db=db) != revision:
                return False
            for path in set(paths):
                row = db.execute(
                    f"SELECT hash FROM {INDEX_SOURCES_TABLE} WHERE path=? AND source='memory'",
                    (path,),
                ).fetchone()
                if not row:
                    return False
                self.pin(path, row[0].removeprefix("profile-v1:"))
        return self.current()

    def current(self) -> bool:
        return self.valid and all(
            live_digest(self.memory, path) == digest for path, digest in self.files.items()
        )
