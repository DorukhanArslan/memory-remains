"""Repair recall evidence after archiving sources or during a managed deep dreaming sweep."""
from copy import deepcopy
from pathlib import Path
from memory_remains.consolidation._util import iso_ms, write_json_atomic
from memory_remains.consolidation.concepts import _classify_concept_tag_script, derive_concept_tags
from memory_remains.consolidation.light_phase import filter_live_short_term_recall_entries
from memory_remains.consolidation.recall import MAX_RECALL_DAYS, merge_recent_distinct, normalize_iso_day
from memory_remains.consolidation.store import (
    SHORT_TERM_RECALL_MAX_ENTRIES, _enforce_short_term_recall_store_retention, lock_is_stale, memory_workspace_lock, phase_signal_store_path,
    promotion_lock_path, read_store_entries, recall_store_path,
    remove_stale_lock,
)
from memory_remains.consolidation.store_normalization import (
    normalize_short_term_recall_store,
    phase_signal_key,
)


def audit_workspace_recall(workspace: Path, now_ms: int):
    from memory_remains.consolidation.audit import ShortTermAuditIssue, ShortTermAuditSummary

    path, lock = recall_store_path(workspace), promotion_lock_path(workspace)
    issues = []

    def warn(code, message):
        issues.append(ShortTermAuditIssue("warn", code, message, True))

    try:
        raw = read_store_entries(path, "recall")
    except (OSError, UnicodeError, ValueError):
        return ShortTermAuditSummary(True, 0, 0, 0, 0, 0, (
            ShortTermAuditIssue("error", "recall-store-unreadable",
                                "Short-term recall store could not be read.", False),),
            store_path=str(path), lock_path=str(lock))
    store = normalize_short_term_recall_store(raw, now_ms)
    entries = list(store["entries"].values())
    exists = bool(raw["entries"])
    invalid = len(raw["entries"]) - len(entries)
    dangling = len(entries) - len(filter_live_short_term_recall_entries(workspace, entries))
    if invalid:
        noun = "entry" if invalid == 1 else "entries"
        warn("recall-store-invalid", f"Short-term recall store contains {invalid} invalid {noun}.")
    if dangling:
        noun = "entry" if dangling == 1 else "entries"
        warn("recall-store-dangling", f"Short-term recall store contains {dangling} {noun} "
             "whose source file is missing or not a regular file.")
    if len(entries) > SHORT_TERM_RECALL_MAX_ENTRIES:
        warn("recall-store-over-limit", f"Short-term recall store contains {len(entries)} entries; "
             f"only the newest {SHORT_TERM_RECALL_MAX_ENTRIES} are kept at runtime.")
    if lock.exists() and lock_is_stale(lock, now_ms):
        warn("recall-lock-stale", "Short-term promotion lock appears stale.")
    tagged = [entry["conceptTags"] for entry in entries if entry["conceptTags"]]
    scripts = dict.fromkeys(("latinEntryCount", "cjkEntryCount", "mixedEntryCount", "otherEntryCount"), 0)
    for tags in tagged:
        scripts[_classify_concept_tag_script(" ".join(tags)) + "EntryCount"] += 1
    return ShortTermAuditSummary(
        exists, len(entries), sum(bool(e.get("promotedAt")) for e in entries),
        sum(len(e["recallDays"]) > 1 for e in entries), len(tagged), invalid, tuple(issues),
        store_path=str(path), lock_path=str(lock), updated_at=store["updatedAt"] if exists else None,
        concept_tag_scripts=scripts if exists else None, dangling_entry_count=dangling,
    )


def _prune_phase_signals(workspace: Path, keys: set[str]) -> dict | None:
    path = phase_signal_store_path(workspace)
    if path.is_symlink():
        raise ValueError(f"Refusing to update symlinked phase signals: {path}")
    # The released prune deletes just the specified rows, leaving phase metadata untouched.
    signals = read_store_entries(path, "phase signal")
    retained = {
        key: row for key, row in signals["entries"].items() if phase_signal_key(key, row) not in keys
    }
    if len(retained) == len(signals["entries"]):
        return None
    write_json_atomic(path, {**signals, "entries": retained})
    return signals


def _write_repaired_recall(workspace: Path, store: dict, removed_keys: set[str]) -> None:
    # Publish signals first so a failed write always leaves the recall row for a retry.
    previous_signals = _prune_phase_signals(workspace, removed_keys) if removed_keys else None
    try:
        write_json_atomic(recall_store_path(workspace), store)
    except Exception:
        if previous_signals is not None:
            write_json_atomic(phase_signal_store_path(workspace), previous_signals)
        raise


def prune_archived_recall_entries(workspace: Path, source: Path, now_ms: int) -> None:
    """Prune only evidence for the path just moved under the caller's workspace lock."""
    path = recall_store_path(workspace)
    if path.is_symlink():
        raise ValueError(f"Refusing to update symlinked recall store: {path}")
    raw = read_store_entries(path, "recall")
    # A generated key for an unkeyed row can collide with a different persisted row.
    keyed = {key: row for key, row in raw["entries"].items() if key}
    store = normalize_short_term_recall_store({"entries": keyed}, now_ms)
    # Match the original path before following aliases. A regular file at an alternative
    # source such as memory/<basename> still keeps the evidence live.
    affected = []
    for entry in store["entries"].values():
        candidate = workspace / entry["path"]
        if ".." not in candidate.parts and candidate.is_relative_to(source):
            affected.append(entry)
    live = filter_live_short_term_recall_entries(workspace, affected)
    keys = {entry["key"] for entry in affected} - {entry["key"] for entry in live}
    if not keys:
        return

    # Keep unrelated rows and metadata exactly as stored, without applying retention.
    for key in keys:
        del raw["entries"][key]
    _write_repaired_recall(workspace, raw, keys)


def repair_workspace_recall(workspace: Path, now_ms: int):
    """Prune individual recoverable rows while preserving unreadable store bytes."""
    from memory_remains.consolidation.audit import ShortTermRepairResult
    timestamp = iso_ms(now_ms)
    lock = promotion_lock_path(workspace)
    removed_lock = lock.exists() and lock_is_stale(lock, now_ms) and remove_stale_lock(lock, now_ms)
    invalid = overflow = 0
    dangling = set()
    rewrote = False
    path = recall_store_path(workspace)
    with memory_workspace_lock(workspace, now_ms=now_ms):
        if path.exists():
            payload = read_store_entries(path, "recall")
            store = normalize_short_term_recall_store(payload, now_ms)
            original = deepcopy(store["entries"])
            invalid = max(0, len(payload.get("entries", {})) - len(original))
            for entry in store["entries"].values():
                tags = derive_concept_tags(entry["path"], entry["snippet"])
                if tags:
                    entry["conceptTags"] = tags
                if not entry["recallDays"]:
                    day = normalize_iso_day(entry["lastRecalledAt"]) or timestamp[:10]
                    entry["recallDays"] = merge_recent_distinct(entry["recallDays"], day, MAX_RECALL_DAYS)
            live = filter_live_short_term_recall_entries(workspace, list(store["entries"].values()))
            dangling = store["entries"].keys() - {e["key"] for e in live}
            for key in dangling:
                del store["entries"][key]
            overflow = _enforce_short_term_recall_store_retention(store)
            if invalid or dangling or overflow or store["entries"] != original:
                store["updatedAt"] = timestamp
                _write_repaired_recall(workspace, store, dangling)
                rewrote = True
    return ShortTermRepairResult(rewrote or removed_lock, invalid, rewrote, removed_lock, len(dangling), overflow)


def repair_dreaming_recall(workspace, now_ms):
    """Summarize the completed workspace repair for the managed dreaming report."""
    result = repair_workspace_recall(workspace, now_ms)
    actions = []
    if result.rewrote_store:
        detail = ", ".join(f"-{count} {label}" for label, count in (
            ("invalid", result.removed_invalid_entries), ("dangling", result.removed_dangling_entries),
            ("overflow", result.removed_overflow_entries)) if count)
        actions.append("rewrote recall store" + (f" ({detail})" if detail else ""))
    if result.removed_stale_lock:
        actions.append("removed stale promotion lock")
    return ", ".join(actions)
