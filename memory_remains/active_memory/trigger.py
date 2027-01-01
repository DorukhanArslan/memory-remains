"""OpenClaw v2026.12.4 trigger-recall.ts and the local memory-core adapter.

The selector only consumes provider-authorized facts. The local provider reads
published metadata and rechecks the original files before releasing any text.
See LICENSE.openclaw.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from memory_remains._icu import is_letter_or_number, locale_sort_key, lowercase, script_name
from memory_remains.bootstrap._js import js_trim, truncate_utf16_safe, utf16_len
from memory_remains.index.identity import INDEX_SOURCES_TABLE
from memory_remains.index.preparation import (
    INVALID_PROJECT_ANNOTATION_KEY,
    strip_memory_annotation_carriers,
)
from memory_remains.index.publication import CHUNK_PROVENANCE_TABLE, CHUNK_RECALL_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.privacy import in_private_session

from .policy import build_prompt_prefix
from .sources import live_digest

if TYPE_CHECKING:
    from memory_remains.client import Memory

_CANDIDATE_LIMIT = 24
_CURATED_LIMIT = 512
_INJECTION_LIMIT = 3
_MAX_CONTEXT_CHARS = 1800
_STRONG_MATCH = 0.65
_UNSPACED = {b"Hani", b"Hira", b"Kana", b"Hang"}


@dataclass(frozen=True)
class TriggerCandidate:
    """An authorized provider hit. Only trusted provider code may set eligible."""

    reference_id: str
    excerpt: str = field(repr=False)
    triggers: str = field(default="", repr=False)
    score: float = 0.0
    eligible: bool = False
    project_keys: tuple[str, ...] = ()
    provider_id: str = "markdown"
    fragment: str = ""
    citations: tuple[str, ...] = ()
    revision: str = ""


@dataclass(frozen=True)
class TriggerMatch(TriggerCandidate):
    match_score: float = 0.0


def merge_trigger_candidates(
    candidates: Iterable[TriggerCandidate],
) -> tuple[TriggerCandidate, ...]:
    """Merge lexical and curated provider hits with OpenClaw's eligibility precedence."""
    entries: dict[tuple[str, ...], TriggerCandidate] = {}
    for hit in candidates:
        key = hit.provider_id, hit.reference_id, hit.fragment, hit.revision
        current = entries.get(key)
        if current is None or (hit.eligible is True, hit.score) > (
            current.eligible is True,
            current.score,
        ):
            entries[key] = hit
    return tuple(entries.values())


def _words(text: str) -> set[str]:
    # JS /[\p{L}\p{N}_]+/gu, with length counted in UTF-16 units.
    words = set()
    start = 0
    for i, char in enumerate(text + " "):
        if char != "_" and not is_letter_or_number(char):
            if i > start and utf16_len(text[start:i]) > 1:
                words.add(text[start:i])
            start = i + 1
    return words


def _phrase_score(words: set[str], message: str, message_words: set[str]) -> float:
    overlap = sum(
        word in message_words
        or (any(script_name(c) in _UNSPACED for c in word) and word in message)
        for word in words
    )
    if not overlap:
        return 0.0
    if len(words) == 1:
        return 0.85
    return (overlap / len(words)) * 0.8 + min(1, overlap / 2) * 0.2


def _fragment_key(fragment: str) -> bytes:
    # Prefix each line number with its digit count so L2 precedes L10 under ICU.
    def numbered(match: re.Match[str]) -> str:
        digits = match[0].lstrip("0") or "0"
        return f"{len(digits):010}{digits}"

    return locale_sort_key(re.sub(r"[0-9]+", numbered, fragment))


def select_strong_trigger_matches(
    message: str,
    candidates: Iterable[TriggerCandidate],
    active_project_keys: Sequence[str] = (),
) -> tuple[TriggerMatch, ...]:
    """Score the best phrase of each eligible hit against the latest user message."""
    matches = []
    message_words: set[str] | None = None
    active = set(active_project_keys)
    for entry in candidates:
        if (
            entry.eligible is not True
            or not entry.triggers
            or not active.issuperset(entry.project_keys)
        ):
            continue
        best = 0.0
        for phrase in re.split(r"[\n;|]+", entry.triggers):
            words = _words(lowercase(js_trim(phrase)))
            if not words:
                continue
            if message_words is None:
                message = lowercase(message)
                message_words = _words(message)
            best = max(best, _phrase_score(words, message, message_words))
        score = best * 0.8 + max(min(entry.score, 1), 0) * 0.2
        if score >= _STRONG_MATCH:
            matches.append(TriggerMatch(**(vars(entry) | {"match_score": score})))
    matches.sort(
        key=lambda hit: (
            -hit.match_score,
            locale_sort_key(hit.provider_id),
            locale_sort_key(hit.reference_id),
            _fragment_key(hit.fragment),
        )
    )
    return tuple(matches[:_INJECTION_LIMIT])


def build_trigger_recall_context(matches: Sequence[TriggerMatch]) -> str | None:
    """Bound the combined summary before XML escaping, preserving citation labels."""
    if not matches:
        return None
    lines = []
    for entry in matches:
        source = ", ".join(entry.citations) or f"{entry.provider_id}:{entry.reference_id}"
        lines.append(f"- {js_trim(entry.excerpt)} (Source: {source})")
    return build_prompt_prefix(truncate_utf16_safe("\n".join(lines), _MAX_CONTEXT_CHARS))


def _current_files(memory: Memory, db: sqlite3.Connection) -> dict[str, str]:
    """Deny stale chunks after deletion, replacement or a provenance downgrade."""
    return {
        path: digest.removeprefix("profile-v1:")
        for path, digest in db.execute(
            f"SELECT path, hash FROM {INDEX_SOURCES_TABLE} WHERE source='memory' "
            "AND path IN ('MEMORY.md','USER.md')"
        )
        if live_digest(memory, path) == digest.removeprefix("profile-v1:")
    }


def local_trigger_candidates(
    memory: Memory,
    query: str,
    active_project_keys: Sequence[str] = (),
) -> tuple[TriggerCandidate, ...]:
    """Combine the curated trigger catalog with optional local lexical scores.

    Only the trusted catalog supplies text and authority. No session transcript,
    embedding provider, index refresh or model is needed for this path.
    """
    store = memory.store
    if (
        in_private_session()
        or not isinstance(store, SQLiteMemoryStore)
        or not store.flags.memory
        or Path(store.config.workspace_dir).resolve() != memory.workspace.root.resolve()
        or (
            memory.source_policy is not None
            and "memory" not in memory.source_policy.get("searchSources", ())
        )
        or (
            memory.workspace.index_sources is not None
            and "memory" not in memory.workspace.index_sources
        )
    ):
        return ()
    try:
        hits = store.search_memory_keywords(
            query,
            max_results=_CANDIDATE_LIMIT,
            min_score=0,
            active_project_keys=active_project_keys,
        )
    except (OSError, sqlite3.Error):
        hits = []
    retrieved = {
        (h.path, h.start_line, h.end_line): h
        for h in hits
        if h.source == "memory" and isinstance(h.triggers, str) and h.triggers
    }
    active = set(active_project_keys)
    selected: dict[tuple[str, int, int], TriggerCandidate] = {}
    count = 0
    with store._search_connection(None) as db:
        if (
            store._owned_keyword_revision(db) is None
            or store.index_identity(db=db)["status"] != "valid"
        ):
            return ()
        files = _current_files(memory, db)
        if not files:
            return ()
        rows = db.execute(
            "SELECT c.path,c.start_line,c.end_line,c.text,r.triggers,r.project_key FROM chunks c "
            f"JOIN {CHUNK_RECALL_TABLE} r ON r.chunk_id=c.id "
            f"JOIN {CHUNK_PROVENANCE_TABLE} p ON p.chunk_id=c.id "
            "WHERE c.source='memory' AND c.path IN ('MEMORY.md','USER.md') AND r.triggers IS NOT NULL "
            "AND p.origin_class IN ('owner','agent') ORDER BY COALESCE(r.importance,0) DESC,c.path,c.id"
        )
        for path, start, end, excerpt, triggers, projects in rows:
            if count >= _CURATED_LIMIT and not retrieved:
                break
            if path not in files:
                continue
            keys = tuple(key for key in map(js_trim, (projects or "").split(";")) if key)
            if projects is not None and (
                not keys or INVALID_PROJECT_ANNOTATION_KEY in keys or not active.issuperset(keys)
            ):
                continue
            key = (path, start, end)
            hit = retrieved.pop(key, None)
            if count >= _CURATED_LIMIT and hit is None:
                continue
            count += 1
            # The memory-core manager replaces a curated row with its scored
            # snippet. Verify its text against the trusted chunk in this read.
            if hit is not None and excerpt.startswith(hit.snippet):
                excerpt = hit.snippet
            fragment = f"L{start}"
            selected[key] = TriggerCandidate(
                provider_id="memory-core",
                revision=files[path],
                reference_id=path,
                fragment=fragment,
                citations=(f"{path}#{fragment}",),
                excerpt=strip_memory_annotation_carriers(excerpt),
                triggers=triggers,
                eligible=True,
                score=hit.score if hit is not None else 0.0,
                project_keys=keys,
            )
    return tuple(selected.values())
