"""Light dreaming selection, publication, and staged signals in OpenClaw."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from functools import cache, cached_property
import math
from pathlib import Path
import re
import stat
from typing import Any, Literal

from memory_remains.atomic_publication import (
    MemoryWriteConflictError, commit_memory_content, hash_memory_content,
)
from memory_remains.bootstrap._js import JS_SPACE, js_trim, js_trim_end
from memory_remains.config import MemoryConfig
from memory_remains.consolidation._phase_signals import record_phase_signals
from memory_remains.consolidation._util import iso_ms, js_to_fixed, parse_ms
from memory_remains.consolidation.artifacts import read_recent_dream_diary_entries
from memory_remains.consolidation.promotion import (
    _resolve_short_term_source_path_candidates,
    format_memory_dreaming_day,
    is_promotion_origin_blocked,
)
from memory_remains.consolidation.recall import is_short_term_memory_path
from memory_remains.consolidation.store import (
    memory_workspace_lock,
    phase_signal_store_path,
    read_canonical_phase_signal_store,
    read_canonical_recall_store,
    recall_store_path,
)
from memory_remains.index.mmr import jaccard_similarity, tokenize
from memory_remains.memory_paths import validate_daily_memory_path
from memory_remains.memory_read import read_memory_file_bytes
from memory_remains.tools.get_paths import MemoryGetReadPath
from memory_remains.workspace import check_writable_memory_file, workspace_file_lock


@dataclass(frozen=True)
class LightDreamingOptions:
    """Resolved light phase settings, for the ordinary host sweep without a narrative subagent."""

    enabled: bool = True
    dedupe_similarity: float = 0.9
    storage_mode: Literal["inline", "separate", "both"] = "separate"
    separate_reports: bool = False
    model: str | None = None
    complete: Callable[[dict], dict] | None = None

    def __post_init__(self):
        if self.storage_mode not in {"inline", "separate", "both"}:
            raise ValueError("unknown light dreaming storage mode")
        if not 0 <= self.dedupe_similarity <= 1:
            raise ValueError("dedupe_similarity must be a fraction between 0 and 1")


@dataclass(frozen=True)
class _Snippet:
    """Skip tokenization for unique paths and literal diary matches."""

    text: str

    @cached_property
    def tokens(self) -> set[str]:
        return tokenize(self.text)

    @cached_property
    def literal(self) -> str:
        return js_trim(self.text).lower()

    def similarity(self, other: _Snippet) -> float:
        # Two empty token sets can represent different punctuation or emoji.
        left, right = self.tokens, other.tokens
        if not left and not right:
            return float(self.literal == other.literal)
        return jaccard_similarity(left, right)


def _fresh(entry, signal):
    if not signal or signal["lightHits"] <= 0:
        return True
    last_light = parse_ms(signal.get("lastLightAt") or "", -math.inf)
    return last_light == -math.inf or parse_ms(entry["lastRecalledAt"], -math.inf) > last_light


def dedupe_dreaming_entries(entries, threshold):
    """Group similar entries at the same path, preserving the first entry and all source keys."""
    groups = []
    by_path: dict[str, list[tuple[dict, _Snippet]]] = {}
    for entry in entries:
        candidates = by_path.setdefault(entry["path"], [])
        prepared = _Snippet(entry["snippet"])
        group = next(
            (item for item, leader in candidates if leader.similarity(prepared) >= threshold),
            None,
        )
        if group is None:
            group = {**deepcopy(entry), "sourceEntryKeys": [entry["key"]]}
            groups.append(group)
            candidates.append((group, prepared))
            continue
        group["sourceEntryKeys"].append(entry["key"])
        # Query history and maxScore describe the first source only.
        for key in ("recallCount", "totalScore"):
            group[key] = max(group[key], entry[key])
        group["conceptTags"] = list(
            dict.fromkeys([*group.get("conceptTags", []), *entry.get("conceptTags", [])])
        )
        group["recallDays"] = sorted(set(group["recallDays"]) | set(entry["recallDays"]))
        if parse_ms(entry["lastRecalledAt"], -math.inf) > parse_ms(
            group["lastRecalledAt"], -math.inf
        ):
            group["lastRecalledAt"] = entry["lastRecalledAt"]
    return groups


def _prioritize_by_diary_coverage(groups: list[dict], diary: list[str]) -> list[dict]:
    if not groups or not diary:
        return groups

    def normalize(text):
        return js_trim(re.sub(JS_SPACE + "+", " ", text.lower()))

    pages = [(normalize(text), _Snippet(text)) for text in diary]

    def covered(entry):
        text = entry["snippet"]
        snippet = normalize(text)
        if not snippet:
            return False
        prepared = _Snippet(text)
        return any(
            snippet in normalized or prepared.similarity(page) >= 0.35
            for normalized, page in pages
        )

    return sorted(groups, key=covered)


def entry_average_score(entry):
    count = sum(entry.get(key, 0) for key in ("recallCount", "dailyCount", "groundedCount"))
    return max(0, min(1, entry["totalScore"] / count)) if count > 0 else 0


def _managed_phase_block(original, heading, phase, body):
    start, end = (
        f"<!-- openclaw:dreaming:{phase}:start -->",
        f"<!-- openclaw:dreaming:{phase}:end -->",
    )
    block = "\n".join((heading, start, body, end))
    pattern = re.compile(
        re.escape(heading)
        + r"(?:[ \t]*(?:\r\n|\n|\r))+[ \t]*"
        + re.escape(start)
        + r"[\s\S]*?"
        + re.escape(end)
    )
    matches = list(pattern.finditer(original))
    if not matches:
        previous = js_trim_end(original)
        return (previous + "\n\n" if previous else "") + block + "\n"
    result = original[: matches[0].start()] + block
    for left, right in zip(matches, matches[1:]):
        between = original[left.end() : right.start()]
        if between.strip(" \t\r\n"):
            result += between
    result += original[matches[-1].end() :]
    return result if result.endswith("\n") else result + "\n"


def _publish(workspace, relative, content):
    target = workspace / relative
    check_writable_memory_file(workspace, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    commit_memory_content(target, content=content, temp_prefix=target.name + ".dreaming")


def _publish_inline_phase(workspace: Path, relative: str, heading: str, phase: str, body: str,
                          has_content: bool) -> bool:
    """Update a daily file only while the exact handwritten preimage remains current."""
    validate_daily_memory_path(relative)
    root = workspace.resolve()
    target = root / relative
    conflict = "Daily memory changed before the dreaming write could commit"
    # A caller may already hold the workspace lease. Never wait on a flush or
    # curated append that may need that lease while it owns the daily file.
    lock = workspace_file_lock(root, relative)
    if not lock.acquire(blocking=False):
        raise MemoryWriteConflictError(conflict)
    try:
        check_writable_memory_file(root, relative)
        if not has_content and not target.parent.exists():
            return False
        if has_content:
            target.parent.mkdir(parents=True, exist_ok=True)
        admitted = MemoryGetReadPath(relative, target, root, suggest_read_fallback=False,
                                     follow_parent_symlinks=False)

        def generation():
            check_writable_memory_file(root, relative)
            directory = target.parent.lstat()
            try:
                info = target.lstat()
            except FileNotFoundError:
                current = None
            else:
                current = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            return directory.st_dev, directory.st_ino, current

        initial = generation()
        missing = initial[2] is None

        def verify():
            if generation() != initial:
                raise MemoryWriteConflictError(conflict)

        def read_preimage():
            raw = read_memory_file_bytes(admitted)
            verify()
            if (raw is None) != missing:
                raise MemoryWriteConflictError(conflict)
            return raw or b""

        original = read_preimage()
        if not has_content and missing:
            return False
        content = _managed_phase_block(original.decode("utf-8"), heading, phase, body)
        commit_memory_content(
            target, content=content, expected_content=original, expected_hash=hash_memory_content(original),
            conflict_message=conflict, before_publish=verify, read_preimage=read_preimage,
            temp_prefix=target.name + ".dreaming",
        )
        return True
    finally:
        lock.release()


def publish_daily_dreaming_phase_block(
    *,
    workspace: Path,
    phase: Literal["light", "rem"],
    day: str,
    lines: list[str],
    has_content: bool,
    now_iso: str,
    storage_mode: str,
    separate_reports: bool,
    on_event: Callable[[dict[str, Any]], None] | None,
) -> list[str]:
    """Publish the daily phase Markdown, emit its outcome, and return written paths."""
    title = {"light": "Light Sleep", "rem": "REM Sleep"}[phase]
    body = "\n".join(lines) if lines else "- No notable updates."
    changed = []
    event = {
        "type": "memory.dream.completed",
        "timestamp": now_iso,
        "phase": phase,
        "outcome": "completed",
        "lineCount": len(lines),
        "storageMode": storage_mode,
    }
    if storage_mode in {"inline", "both"}:
        relative = f"memory/{day}.md"
        if _publish_inline_phase(workspace, relative, f"## {title}", phase, body, has_content):
            changed.append(relative)
            event["inlinePath"] = str(workspace / relative)
    if has_content and (storage_mode in {"separate", "both"} or separate_reports):
        relative = f"memory/dreaming/{phase}/{day}.md"
        _publish(workspace, relative, f"# {title}\n\n{body}\n")
        changed.append(relative)
        event["reportPath"] = str(workspace / relative)
    if on_event is not None:
        on_event(event)
    return changed


def filter_live_short_term_recall_entries(workspace: Path, entries: list[dict]) -> list[dict]:
    """Keep entries with a regular source file, resolving each shared file once per sweep."""

    @cache
    def source_is_file(path: Path) -> bool:
        try:
            return stat.S_ISREG(path.stat().st_mode)
        except FileNotFoundError:
            return False

    return [
        entry
        for entry in entries
        if any(
            source_is_file(path)
            for path in _resolve_short_term_source_path_candidates(workspace, entry["path"])
        )
    ]


def prepare_light_phase(
    *,
    config: MemoryConfig,
    now_ms: int,
    timezone: str,
    limit: int,
    lookback_days: float,
    options: LightDreamingOptions,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    recent_diary: list[str] | None = None,
):
    """Publish the selected group leaders, then mark their keys under the same workspace lock."""
    from memory_remains.consolidation.dreaming import filter_recall_entries_within_lookback

    root = config.workspace_dir
    now_iso = iso_ms(now_ms)
    with memory_workspace_lock(root, now_ms=now_ms):
        store = read_canonical_recall_store(recall_store_path(root), now_ms, for_publication=True)
        signals_path = phase_signal_store_path(root)
        signals = read_canonical_phase_signal_store(signals_path, now_ms, for_publication=True)
        entries = filter_recall_entries_within_lookback(
            entries=list(store["entries"].values()), now_ms=now_ms, lookback_days=lookback_days
        )
        fresh_entries = [
            entry
            for entry in entries
            if is_short_term_memory_path(entry["path"])
            and _fresh(entry, signals["entries"].get(entry["key"]))
        ]
        entries = [
            entry
            for entry in filter_live_short_term_recall_entries(root, fresh_entries)
            if not is_promotion_origin_blocked(entry.get("provenance"))
        ]
        entries.sort(
            key=lambda e: (parse_ms(e["lastRecalledAt"], -math.inf), e["recallCount"]), reverse=True
        )
        groups = dedupe_dreaming_entries(entries, options.dedupe_similarity)
        diary = read_recent_dream_diary_entries(root, limit=4)
        if recent_diary is not None:
            recent_diary.extend(diary)
        selected = _prioritize_by_diary_coverage(groups, diary)[:limit]
        lines = []
        for entry in selected:
            lines.extend(
                (
                    f"- Candidate: {entry['snippet'] or '(no snippet captured)'}",
                    f"  - confidence: {js_to_fixed(entry_average_score(entry), 2)}",
                    f"  - evidence: {entry['path']}:{entry['startLine']}-{entry['endLine']}",
                    f"  - recalls: {entry['recallCount']}",
                    "  - status: staged",
                )
            )
        if not lines:
            lines = ["- No notable updates."]
        changed = publish_daily_dreaming_phase_block(
            workspace=root,
            phase="light",
            day=format_memory_dreaming_day(now_ms, timezone),
            lines=lines,
            has_content=bool(selected),
            now_iso=now_iso,
            storage_mode=options.storage_mode,
            separate_reports=options.separate_reports,
            on_event=on_event,
        )
        recorded = 0
        if selected:
            # Publication may invoke a host callback which updates memory under this reentrant lock.
            store = read_canonical_recall_store(recall_store_path(root), now_ms, for_publication=True)
            recorded = record_phase_signals(
                signals_path, (entry["key"] for entry in selected), "light", now_ms, now_iso,
                known_keys=store["entries"],
            )
            changed.append(str(signals_path.relative_to(root)))
        return selected, changed, recorded
