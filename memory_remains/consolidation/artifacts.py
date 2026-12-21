"""Keep preimages of consolidated memory files and their DREAMS.md history."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from memory_remains import atomic_publication
from memory_remains.bootstrap._js import JS_SPACE, js_trim, js_trim_end, truncate_utf16_safe, utf16_len
from memory_remains.consolidation._preimage_json import read_preimage_document
from memory_remains.consolidation._util import iso_ms, write_json_atomic
from memory_remains.consolidation.markers import extract_promotion_markers
from memory_remains.consolidation.origins import (
    MemoryEntryOriginLedger,
    prune_memory_entry_origins,
)
from memory_remains.consolidation.store import memory_workspace_lock
from memory_remains.memory_read import read_memory_file_bytes
from memory_remains.runtime_identity import RuntimeIdentity
from memory_remains.tools.get_paths import MemoryGetReadPath

CONSOLIDATION_BACKUP_LIMIT = 8
PREIMAGE_FILE = "consolidation-preimages.json"
DREAMS_FILENAMES = ("DREAMS.md", "dreams.md")
FALLBACK_NARRATIVE = "A memory trace surfaced, but details were unavailable in this run."
CONSOLIDATION_HISTORY_HEADING = "## Memory Consolidation History"

T = TypeVar("T")


def preimage_path(workspace: str | Path) -> Path:
    return Path(workspace) / "memory" / ".dreams" / PREIMAGE_FILE


def read_memory_preimages(workspace: str | Path) -> list[dict[str, Any]]:
    """``readMemoryPreimages``: stored MEMORY.md snapshots, oldest first (an unreadable store is empty)."""
    try:
        entries = json.loads(preimage_path(workspace).read_text(encoding="utf-8"))["entries"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    return [item for item in entries if isinstance(item, dict)] if isinstance(entries, list) else []


def store_memory_preimage(
    workspace: str | Path,
    content: str,
    now_ms: int,
    *,
    agent_ids: Iterable[str] = (),
    retained_entry_keys: Collection[str] = frozenset(),
    ledger: MemoryEntryOriginLedger | None = None,
    identity: RuntimeIdentity | None = None,
) -> set[str]:
    """``storeMemoryPreimage``: keep the last :data:`CONSOLIDATION_BACKUP_LIMIT` MEMORY.md snapshots.

    Returns the promotion keys of the snapshots kept. With a ``ledger``, rotation then prunes the
    origins of the keys the previous snapshots held that neither a kept snapshot nor
    ``retained_entry_keys`` (nor a diary or index, see :func:`prune_memory_entry_origins`) retains:
    only expired backup references are released.
    """
    path = preimage_path(workspace)
    document = read_preimage_document(path, for_append=True)
    assert document is not None
    digest = hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest()
    entry = {"createdAt": iso_ms(now_ms), "content": content, "contentHash": digest}
    payload, kept = document.rotate(entry, CONSOLIDATION_BACKUP_LIMIT)

    def markers(entries: Iterable[Any]) -> set[str]:
        return {
            key for item in entries
            if isinstance(item, dict) and isinstance(item.get("content"), str)
            for key in extract_promotion_markers(item["content"], identity=identity)
        }

    # Forget may have committed since our read. Re-enter the promotion lock
    # when called by consolidation, then check the exact bytes before publish.
    with memory_workspace_lock(workspace):
        write_json_atomic(path, payload, expected_hash=document.digest)
        retained = markers(kept)
        if ledger is not None:
            prune_memory_entry_origins(
                ledger,
                workspace_dir=workspace,
                agent_ids=agent_ids,
                entry_keys=markers(document.entries),
                retained_entry_keys={*retained, *retained_entry_keys},
                identity=identity,
            )
    return retained


# --- DREAMS.md -------------------------------------------------------------------------


def resolve_dreams_path(workspace: str | Path) -> Path:
    """``resolveDreamsPath``: the first existing of ``DREAMS.md`` / ``dreams.md``, else ``DREAMS.md``."""
    root = Path(workspace)
    for name in DREAMS_FILENAMES:
        target = root / name
        if os.path.lexists(target):
            return target
    return root / DREAMS_FILENAMES[0]


def read_dreams_file_bytes(path: Path) -> bytes:
    """A missing file, a symlink or a non-file reads as empty."""
    try:
        mode = os.lstat(path).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return b""
    if not stat.S_ISREG(mode):
        return b""
    return path.read_bytes()


def read_dreams_file(path: Path) -> str:
    """Decode strictly so an update never publishes a lossy copy of existing notes."""
    return read_dreams_file_bytes(path).decode("utf-8")


def diary_context_entries(content: str) -> list[str]:
    """Return normalized, bounded diary quotes in file order."""
    start = "<!-- openclaw:dreaming:diary:start -->"
    end = "<!-- openclaw:dreaming:diary:end -->"
    if start not in content or content.find(end) < content.index(start):
        return []
    blocks = content.partition(start)[2].partition(end)[0].split("\n---\n")
    entries = []
    for block in blocks:
        lines = [js_trim(line) for line in block.split("\n")]
        body = " ".join(
            line
            for line in lines
            if line
            and not line.startswith(("#", "<!--"))
            and not (len(line) > 2 and line.startswith("*") and line.endswith("*"))
        )
        body = js_trim(re.sub(JS_SPACE + "+", " ", body))
        # Keep degraded entries on disk, but never use them as evidence for a new narrative.
        if body and body != FALLBACK_NARRATIVE:
            entries.append(
                js_trim_end(truncate_utf16_safe(body, 360)) + "..."
                if utf16_len(body) > 360
                else body
            )
    return entries


def read_recent_dream_diary_entries(workspace: str | Path, limit: int = 3) -> list[str]:
    """Return the newest diary quotes first, omitting unavailable optional context."""
    if limit <= 0:
        return []
    try:
        content = read_dreams_file(resolve_dreams_path(workspace))
    except (PermissionError, UnicodeDecodeError):
        return []
    return diary_context_entries(content)[-limit:][::-1]


_DIARY_CONFLICT = "DREAMS.md changed before the dreaming write could commit"


@dataclass(frozen=True)
class _DiaryPreimage:
    raw: bytes
    check: Callable[[], None]
    read: Callable[[], bytes]


def _diary_preimage(path: Path, workspace: Path) -> _DiaryPreimage:
    """Bind both the chosen diary name and the original directory and file identities."""
    root = path.parent
    admitted = MemoryGetReadPath(path.name, path, root, suggest_read_fallback=False,
                                 follow_parent_symlinks=False)

    def generation():
        directory = root.lstat()
        if workspace.resolve() != root or not stat.S_ISDIR(directory.st_mode):
            raise atomic_publication.MemoryWriteConflictError(_DIARY_CONFLICT)
        if path.name in DREAMS_FILENAMES and resolve_dreams_path(root) != path:
            raise atomic_publication.MemoryWriteConflictError(_DIARY_CONFLICT)
        try:
            info = path.lstat()
        except FileNotFoundError:
            current = None
        else:
            if stat.S_ISLNK(info.st_mode):
                raise OSError("Refusing to write symlinked DREAMS.md")
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise OSError("DREAMS.md must be a regular file with one link")
            current = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        return directory.st_dev, directory.st_ino, current

    initial = generation()

    def check():
        if generation() != initial:
            raise atomic_publication.MemoryWriteConflictError(_DIARY_CONFLICT)

    def read():
        raw = read_memory_file_bytes(admitted)
        check()
        if (raw is None) != (initial[2] is None):
            raise atomic_publication.MemoryWriteConflictError(_DIARY_CONFLICT)
        return raw or b""

    return _DiaryPreimage(read(), check, read)


def write_dreams_file_atomic(
    path: Path, content: str, *, preimage: _DiaryPreimage | None = None,
) -> None:
    """Publish only while the diary used to compose this update remains current."""
    if preimage is None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        root = path.parent.resolve()
        path = root / path.name
        preimage = _diary_preimage(path, root)
    preimage.check()
    atomic_publication.commit_memory_content(
        path, content=content.encode("utf-8"), expected_content=preimage.raw,
        expected_hash=atomic_publication.hash_memory_content(preimage.raw),
        conflict_message=_DIARY_CONFLICT, before_publish=preimage.check,
        read_preimage=preimage.read, temp_prefix=path.name + ".dreams",
    )


def update_dreams_file(workspace: str | Path, updater: Callable[[str, Path], tuple[str | None, T]]) -> T:
    """Run the updater once under the workspace lease. None skips publication.

    The lease permits nested writes, including Forget. Never replay a callback
    with side effects or restore the pre-Forget contents over the nested update.
    """
    requested = Path(workspace)
    root = requested.resolve()
    with memory_workspace_lock(root):
        path = resolve_dreams_path(root)
        preimage = _diary_preimage(path, requested)
        content, result = updater(preimage.raw.decode("utf-8"), requested / path.name)
        if content is not None:
            if not content.endswith("\n"):
                content += "\n"
            write_dreams_file_atomic(path, content, preimage=preimage)
        return result


# --- consolidation history -------------------------------------------------------------


def _history_base(existing: str) -> str:
    if CONSOLIDATION_HISTORY_HEADING in existing:
        return js_trim_end(existing)
    separator = "\n\n" if js_trim(existing) else ""
    return f"{js_trim_end(existing)}{separator}{CONSOLIDATION_HISTORY_HEADING}"


def append_consolidation_summary(
    workspace: str | Path,
    *,
    added: int,
    merged: int,
    superseded: int,
    highlights: Sequence[str],
    now_ms: int,
) -> Path:
    """``appendConsolidationSummary``: one ``### <ISO time>`` block under ``## Memory Consolidation History``."""
    lines = [
        f"### {iso_ms(now_ms)}",
        "",
        f"- Added: {added}",
        f"- Merged: {merged}",
        f"- Superseded: {superseded}",
        *highlights,
        "",
    ]
    return update_dreams_file(
        workspace,
        lambda existing, path: (f"{_history_base(existing)}\n\n" + "\n".join(lines), path),
    )


def append_consolidation_skipped_summary(
    workspace: str | Path, *, now_ms: int, reason: str
) -> None:
    """``appendConsolidationSkippedSummary``: the "rewrite skipped" block with the append-only fallback."""
    block = (
        f"### {iso_ms(now_ms)}\n\n- Rewrite skipped: {reason}.\n- Fallback: append-only promotion.\n"
    )
    update_dreams_file(
        workspace, lambda existing, _path: (f"{_history_base(existing)}\n\n{block}", None)
    )
