"""Recognize archived recall observations if a corpus move outlives its writer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import stat
from typing import Any

from memory_remains.consolidation._util import write_json_atomic

SESSION_CORPUS_RELATIVE_DIR = "memory/.dreams/session-corpus"
_DESTINATION = re.compile(r"[0-9T-]+Z/session-corpus\.[0-9a-f-]{36}")


def _observations(entries: dict, *, workspace: Path | None = None) -> dict[str, str]:
    from memory_remains.consolidation.promotion import _resolve_short_term_source_path_candidates
    from memory_remains.consolidation.recall import normalize_memory_path

    # The same line or even the same claim key can be written again. Include
    # the first observation, without persisting a second copy of the snippet.
    result = {}
    for key, row in entries.items():
        if not isinstance(row, dict) or row.get("source") != "memory":
            continue
        if not isinstance(row.get("path"), str):
            continue
        path = normalize_memory_path(row["path"])
        if workspace is not None:
            # Select the affected sources only at preparation time. Path() alone
            # collapses prefixes that allow a live memory/<basename> fallback.
            corpus = workspace / SESSION_CORPUS_RELATIVE_DIR
            candidate = workspace / path
            if ".." in candidate.parts or not candidate.is_relative_to(corpus):
                continue
            if not path.startswith("memory/") and any(
                not source.is_relative_to(corpus) and source.is_file()
                for source in _resolve_short_term_source_path_candidates(workspace, path)
            ):
                continue
        identity = (
            key,
            path,
            row.get("startLine"),
            row.get("endLine"),
            row.get("firstRecalledAt"),
            row.get("claimHash"),
            row.get("snippet"),
        )
        result[key] = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return result


@dataclass(frozen=True)
class CorpusArchive:
    receipt: Path
    observations: frozenset[str]

    def matching_keys(self, entries: dict) -> set[str]:
        return {
            key for key, digest in _observations(entries).items() if digest in self.observations
        }

    def finish(self) -> None:
        # Only the workspace lock owner may retire a receipt after both writes.
        self.receipt.unlink(missing_ok=True)


def _receipt_path(recall_path: Path) -> Path:
    return recall_path.with_name("pending-corpus-archive.json")


def prepare_corpus_archive(recall_path: Path, destination: Path) -> CorpusArchive | None:
    """Write intent before rename. A failed move must never invalidate a live row."""
    from memory_remains.consolidation.store import read_store_entries

    if recall_path.is_symlink():
        return None
    try:
        entries = read_store_entries(recall_path, "recall")["entries"]
    except (ValueError, OSError):
        # Archiving still preserves the source. Cleanup reports the unreadable store.
        return None
    observations = frozenset(
        _observations(entries, workspace=recall_path.parents[2]).values()
    )
    if not observations:
        return None
    receipt = _receipt_path(recall_path)
    write_json_atomic(
        receipt,
        {
            "destination": f"{destination.parent.name}/{destination.name}",
            "observations": sorted(observations),
        },
    )
    return CorpusArchive(receipt, observations)


def pending_corpus_archive(recall_path: Path) -> CorpusArchive | None:
    """A unique archive destination distinguishes a committed move from a failed one."""
    path = _receipt_path(recall_path)
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"Refusing to read a non-file archive receipt: {path}")
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    destination = data.get("destination") if isinstance(data, dict) else None
    observations = data.get("observations") if isinstance(data, dict) else None
    if (
        not isinstance(destination, str)
        or not _DESTINATION.fullmatch(destination)
        or not isinstance(observations, list)
        or not all(
            isinstance(item, str) and re.fullmatch(r"[a-f0-9]{64}", item) for item in observations
        )
    ):
        raise ValueError(f"Invalid pending corpus archive: {path}")
    workspace = path.parents[2].resolve()
    if path.parent.resolve() != workspace / "memory/.dreams":
        raise ValueError(f"Refusing to use a symlinked archive receipt directory: {path.parent}")
    target = workspace / ".openclaw-repair/dreaming" / destination
    if target.resolve() != target:
        raise ValueError(f"Refusing to follow symlinks to a corpus archive: {target}")
    try:
        moved = stat.S_ISDIR(target.stat().st_mode)
    except FileNotFoundError:
        moved = False
    return CorpusArchive(path, frozenset(observations) if moved else frozenset())


def read_archive_snapshot(
    path: Path, read: Callable[[Path], Any]
) -> tuple[Any, CorpusArchive | None]:
    """Read recall rows and the receipt from the same archive generation."""
    archive = pending_corpus_archive(path)
    for _ in range(3):
        raw = read(path)
        current = pending_corpus_archive(path)
        if archive == current:
            return raw, archive
        # Cleanup writes both stores before unlinking its receipt. A read that
        # straddles that unlink must discard the pre-cleanup recall rows.
        archive = current
    raise OSError("The session corpus archive changed repeatedly during the recall read.")
