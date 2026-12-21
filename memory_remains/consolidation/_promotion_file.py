"""Read and publish a promotion against one workspace MEMORY.md."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import stat

from memory_remains import atomic_publication
from memory_remains.memory_paths import UnsafeMemoryPathError
from memory_remains.memory_read import read_memory_file_bytes
from memory_remains.tools.get_paths import MemoryGetReadPath


def _directory(path: Path) -> tuple[int, int] | None:
    try:
        parent = path.parent.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(parent.st_mode):
        raise UnsafeMemoryPathError("Promotion requires a workspace directory")
    return parent.st_dev, parent.st_ino


def _generation(path: Path) -> tuple[int, ...] | None:
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise UnsafeMemoryPathError("Promotion requires a regular MEMORY.md with one link")
    return entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns, entry.st_ctime_ns


def _read_bytes(path: Path) -> bytes:
    return read_memory_file_bytes(MemoryGetReadPath(
        path.name, path, path.parent, suggest_read_fallback=False, follow_parent_symlinks=False,
    )) or b""


@dataclass(frozen=True)
class PromotionFile:
    path: Path
    text: str
    directory: tuple[int, int] | None
    generation: tuple[int, ...] | None

    def check(self) -> None:
        if self.directory != _directory(self.path) or self.generation != _generation(self.path):
            raise atomic_publication.MemoryWriteConflictError()

    def matches(self, current: PromotionFile) -> bool:
        # Acquiring the lock for a first promotion can create the workspace.
        if self.directory is None:
            return current.path == self.path and current.generation is None
        return self == current

    def _read_preimage(self) -> bytes:
        raw = _read_bytes(self.path)
        self.check()
        return raw

    def publish(self, content: str, *, allow_in_place: bool = False) -> None:
        self.check()
        atomic_publication.commit_memory_content(
            self.path, content=content, expected_content=self.text,
            expected_hash=atomic_publication.hash_memory_content(self.text),
            before_publish=self.check, read_preimage=self._read_preimage,
            temp_prefix="MEMORY.md.promotion", allow_in_place_fallback=allow_in_place,
        )


def read_promotion_file(workspace: Path, target: Path | None = None) -> PromotionFile:
    """Resolve the workspace itself, keeping its final directory entry lexical."""
    root = Path(workspace).resolve()
    path = root / "MEMORY.md"
    if target is not None and Path(target).absolute() not in (path, Path(workspace).absolute() / path.name):
        raise UnsafeMemoryPathError("Promotion must use the workspace's MEMORY.md")
    directory = _directory(path)
    if directory is None:
        return PromotionFile(path, "", None, None)
    before = _generation(path)
    note = PromotionFile(path, _read_bytes(path).decode("utf-8"), directory, before)
    note.check()
    return note
