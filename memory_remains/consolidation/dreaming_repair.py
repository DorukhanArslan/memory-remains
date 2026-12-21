"""Repair recall evidence after archiving sources or during a managed deep dreaming sweep."""
from copy import deepcopy
from pathlib import Path
from memory_remains.consolidation._util import iso_ms, write_json_atomic
from memory_remains.consolidation.concepts import _classify_concept_tag_script, derive_concept_tags
from memory_remains.consolidation.corpus_archive import CorpusArchive, pending_corpus_archive, read_archive_snapshot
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


def _repair_view(payload: dict, now_ms: int) -> dict:
    """Keep both physical rows when a generated key overlaps an explicit one."""
    rows = payload["entries"]
    if "" not in rows:
        return normalize_short_term_recall_store(payload, now_ms)
    named = {key: row for key, row in rows.items() if key}
    store = normalize_short_term_recall_store({**payload, "entries": named}, now_ms)
    fallback = normalize_short_term_recall_store({"entries": {"": rows[""]}}, now_ms)
    for key, entry in fallback["entries"].items():
        slot = "" if key in store["entries"] else key
        store["entries"][slot] = entry
    return store


def _preserve_collision_rows(payload: dict, original: dict, store: dict) -> dict:
    """Preserve physical identities and extension fields in the ambiguous document."""
    retained = store["entries"]
    for slot, entry in retained.items():
        # Only the repaired dates and concept tags belong to this pass.
        updates = {
            field: entry[field] for field in ("recallDays", "conceptTags")
            if entry[field] != original[slot][field]
        }
        retained[slot] = {**payload["entries"][slot], **updates}
    return {**payload, **store}


def _dangling_keys(workspace: Path, store: dict) -> set[str]:
    entries = store["entries"]
    # Two different source files may have the same canonical key.
    candidates = [entry if slot else {**entry, "key": slot} for slot, entry in entries.items()]
    live = filter_live_short_term_recall_entries(workspace, candidates)
    return entries.keys() - {entry["key"] for entry in live}


def audit_workspace_recall(workspace: Path, now_ms: int):
    from memory_remains.consolidation.audit import ShortTermAuditIssue, ShortTermAuditSummary

    path, lock = recall_store_path(workspace), promotion_lock_path(workspace)
    issues = []

    def warn(code, message):
        issues.append(ShortTermAuditIssue("warn", code, message, True))

    try:
        raw, archive = read_archive_snapshot(path, lambda p: read_store_entries(p, "recall"))
    except (OSError, UnicodeError, ValueError):
        return ShortTermAuditSummary(True, 0, 0, 0, 0, 0, (
            ShortTermAuditIssue("error", "recall-store-unreadable",
                                "Short-term recall store could not be read.", False),),
            store_path=str(path), lock_path=str(lock))
    store = _repair_view(raw, now_ms)
    entries = list(store["entries"].values())
    exists = bool(raw["entries"])
    invalid = len(raw["entries"]) - len(entries)
    archived = archive.matching_keys(raw["entries"]) if archive else set()
    if archived:
        for key in archived:
            del raw["entries"][key]
        store = _repair_view(raw, now_ms)
    dangling = len(archived) + len(_dangling_keys(workspace, store))
    if invalid:
        noun = "entry" if invalid == 1 else "entries"
        warn("recall-store-invalid", f"Short-term recall store contains {invalid} invalid {noun}.")
    if dangling:
        noun = "entry" if dangling == 1 else "entries"
        warn("recall-store-dangling", f"Short-term recall store contains {dangling} {noun} "
             "whose source file was archived, is missing or is not a regular file.")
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


def _remove_archived_keys(workspace: Path, raw: dict, keys: set[str]) -> None:
    # Keep unrelated rows and metadata exactly as stored, without applying retention.
    if keys:
        phase_keys = keys.copy()
        # Empty keys are stored verbatim but ranked under a derived key. Remove
        # that signal only if the last observation using the key was retired.
        rows = raw["entries"]
        if "" in rows:
            derived = normalize_short_term_recall_store({"entries": {"": rows[""]}}, 0)["entries"]
            if "" in keys:
                phase_keys.update(derived)
            else:
                phase_keys.difference_update(derived)
        for key in keys:
            del rows[key]
        _write_repaired_recall(workspace, raw, phase_keys - rows.keys())


def _read_for_cleanup(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError(f"Refusing to update symlinked recall store: {path}")
    return read_store_entries(path, "recall")


def resume_corpus_cleanup(workspace: Path) -> int:
    """Retire old claims under lock before a writer can reuse their keys or drop their rows."""
    path = recall_store_path(workspace)
    archive = pending_corpus_archive(path)
    if not archive:
        return 0
    raw = _read_for_cleanup(path)
    keys = archive.matching_keys(raw["entries"])
    _remove_archived_keys(workspace, raw, keys)
    archive.finish()
    return len(keys)


def prune_archived_recall_entries(
    workspace: Path, source: Path, now_ms: int, archive: CorpusArchive | None = None
) -> None:
    """Prune only evidence for the path just moved under the caller's workspace lock."""
    raw = _read_for_cleanup(recall_store_path(workspace))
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
    if archive:
        keys |= archive.matching_keys(raw["entries"])
    _remove_archived_keys(workspace, raw, keys)
    if archive:
        archive.finish()


def repair_workspace_recall(workspace: Path, now_ms: int):
    """Prune individual recoverable rows while preserving unreadable store bytes."""
    from memory_remains.consolidation.audit import ShortTermRepairResult
    timestamp = iso_ms(now_ms)
    lock = promotion_lock_path(workspace)
    removed_lock = lock.exists() and lock_is_stale(lock, now_ms) and remove_stale_lock(lock, now_ms)
    invalid = overflow = 0
    dangling = set()
    path = recall_store_path(workspace)
    with memory_workspace_lock(workspace, now_ms=now_ms):
        archived = resume_corpus_cleanup(workspace)
        rewrote = bool(archived)
        if path.exists():
            payload = _read_for_cleanup(path)
            store = _repair_view(payload, now_ms)
            original = deepcopy(store["entries"])
            invalid = max(0, len(payload.get("entries", {})) - len(original))
            for entry in store["entries"].values():
                tags = derive_concept_tags(entry["path"], entry["snippet"])
                if tags:
                    entry["conceptTags"] = tags
                if not entry["recallDays"]:
                    day = normalize_iso_day(entry["lastRecalledAt"]) or timestamp[:10]
                    entry["recallDays"] = merge_recent_distinct(entry["recallDays"], day, MAX_RECALL_DAYS)
            dangling = _dangling_keys(workspace, store)
            for key in dangling:
                del store["entries"][key]
            rows = store["entries"]
            if len(rows) > SHORT_TERM_RECALL_MAX_ENTRIES and "" in rows and rows[""]["key"] in rows:
                # The duplicate has no independent ranking slot. At capacity it
                # must not evict a named entry or displace its own explicit owner.
                del rows[""]
                overflow = 1
            overflow += _enforce_short_term_recall_store_retention(store)
            if invalid or dangling or overflow or store["entries"] != original:
                store["updatedAt"] = timestamp
                retained = store["entries"]
                phase_keys = dangling - {entry["key"] for entry in retained.values()}
                if "" in original:
                    store = _preserve_collision_rows(payload, original, store)
                _write_repaired_recall(workspace, store, phase_keys)
                rewrote = True
    return ShortTermRepairResult(
        rewrote or removed_lock, invalid, rewrote, removed_lock, archived + len(dangling), overflow
    )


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
