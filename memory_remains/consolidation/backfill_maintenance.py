"""Explicit workspace maintenance for historical diary entries and grounded evidence."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import time

from memory_remains.config import MemoryConfig
from memory_remains.consolidation import store
from memory_remains.consolidation._backfill_diary import DiaryMode, edit_diary
from memory_remains.consolidation._backfill_prune import plan_grounded_prune
from memory_remains.consolidation._history_batch import (
    _JOURNAL,
    _Change,
    _digest,
    _encode,
    _read,
    _receipt,
    _require,
    _store,
    check_pending,
)
from memory_remains.consolidation._util import iso_ms
from memory_remains.consolidation.artifacts import resolve_dreams_path


@dataclass(frozen=True)
class SessionBackfillMaintenance:
    """Content-free preview. The revision binds the workspace, inputs and selected files."""

    diary_removed: int
    diary_written: int
    grounded_removed: int
    signals_removed: int
    revision: str


def _protect_receipts(root: Path, diary: _Change | None, removed: frozenset[str]) -> None:
    """A legacy cleanup must leave each completed batch independently reversible."""
    journal = root / _JOURNAL
    if not journal.exists():
        return
    for path in journal.iterdir():
        if not re.fullmatch(r"[a-f0-9]{32}\.json", path.name):
            continue
        data = _read(root, path)
        _require(data is not None, "Backfill receipt disappeared")
        receipt = _receipt(data)
        _require(receipt["id"] == path.stem, "Mismatched backfill receipt")
        _require(
            removed.isdisjoint(receipt.get("recall", {}).get("entries", {})),
            "A backfill receipt owns grounded evidence",
        )
        if diary is None or diary.before == diary.after:
            continue
        proof = receipt["insertions"].get(diary.path.name)
        if proof is not None:
            # Even removing an unrelated earlier block can shift a receipt's offset.
            start = proof["offset"]
            end = start + proof["length"]
            _require(
                all(
                    data is not None and 0 <= start < end <= len(data)
                    and _digest(data[start:end]) == proof["hash"]
                    for data in (diary.before, diary.after)
                ),
                "A backfill receipt depends on this diary range",
            )


def maintain_session_backfill(
    *,
    config: MemoryConfig,
    diary_mode: DiaryMode | None = None,
    entries: Sequence[dict] = (),
    prune_grounded: bool = False,
    apply: SessionBackfillMaintenance | None = None,
) -> SessionBackfillMaintenance:
    """Preview workspace maintenance or apply an unchanged preview under the workspace lock.

    Supply plain host diary entries for replace or preserve. Keep session imports on
    the authorized batch path. Grounded pruning is an independent, workspace-wide
    opt-in. It leaves mixed evidence, origins, ingestion state and corpus files alone.
    On interruption, preview again before retrying the remaining changes.
    """
    if type(prune_grounded) is not bool or (diary_mode is None and not prune_grounded):
        raise ValueError("Select a diary operation or explicitly request grounded pruning")
    if entries and diary_mode not in ("replace", "preserve"):
        raise ValueError("Diary entries require replace or preserve mode")
    root = Path(config.workspace_dir).resolve()
    # Reject unsafe journal ancestors before acquiring a lease beneath them.
    check_pending(root)

    def prepare() -> tuple[SessionBackfillMaintenance, list[_Change]]:
        changes: list[_Change] = []
        revision = [str(root), config.agent_id, diary_mode, prune_grounded]
        diary = None
        removed = written = signals = 0
        keys: frozenset[str] = frozenset()
        if diary_mode is not None:
            path = resolve_dreams_path(root)
            before = _read(root, path)
            edit = edit_diary(before, mode=diary_mode, entries=entries)
            removed, written = edit.removed, edit.written
            diary = _Change(path, before, edit.content)
            changes.append(diary)
            revision.extend([path.name, _digest(edit.content) if edit.content is not None else None])

        if prune_grounded:
            recall_path = store.recall_store_path(root)
            phase_path = store.phase_signal_store_path(root)
            raw_recall, recall = _store(root, recall_path)
            raw_phases, phases = _store(root, phase_path)
            for document in (recall, phases):
                _require(
                    type(document["version"]) is int
                    and isinstance(document.get("updatedAt"), str | None),
                    "Invalid dreaming store metadata",
                )
            plan = plan_grounded_prune(recall, phases)
            keys = plan.recall_keys
            signals = len(plan.phase_slots)
            # Synchronous writes keep the lease until every accepted write settles.
            # Publish phases first so a failed recall write leaves the selection
            # available to a fresh preview, even across a process restart.
            stamp = iso_ms(time.time_ns() // 1_000_000)
            for path, raw, document, slots in (
                (phase_path, raw_phases, phases, plan.phase_slots),
                (recall_path, raw_recall, recall, keys),
            ):
                if keys:
                    for slot in slots:
                        del document["entries"][slot]
                    document["updatedAt"] = stamp
                changes.append(_Change(path, raw, _encode(document) if keys else raw))

        if any(change.before != change.after for change in changes):
            _protect_receipts(root, diary, keys)
        revision.extend(_digest(c.before) if c.before is not None else None for c in changes)
        return SessionBackfillMaintenance(removed, written, len(keys), signals, _digest(revision)), changes

    if apply is None:
        return prepare()[0]
    with store.memory_workspace_lock(root):
        check_pending(root)
        preview, changes = prepare()
        _require(preview == apply, "Backfill maintenance preview changed")
        # Outside editors need not respect the SDK lease. Check both sides of
        # the recall/phase dependency again after staging each replacement.
        expected = {change.path: change.before for change in changes}

        def verify_snapshot() -> None:
            check_pending(root)
            if diary_mode is not None:
                _require(resolve_dreams_path(root) in expected, "Selected diary changed")
            for path, data in expected.items():
                _require(_read(root, path) == data, "Backfill maintenance input changed")

        for change in changes:
            change.publish(root, guard=verify_snapshot)
            expected[change.path] = change.after
        return preview
