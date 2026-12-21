"""Opt-in, bounded session backfill over a trusted host catalog."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from itertools import groupby
from pathlib import Path
import re
from typing import Any

from memory_remains.bootstrap._js import js_trim, locale_sort_key
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation._history_batch import (
    SessionBackfillConflict,
    apply_batch,
    check_pending,
    load_checkpoint,
)
from memory_remains.consolidation.origins import MemoryEntryOriginLedger, read_owned_session_tombstones
from memory_remains.consolidation.store import memory_workspace_lock
from memory_remains.session_artifacts import is_primary_session_transcript_file_name
from memory_remains.session_entry import (
    is_cron_run_session_key,
    is_dreaming_narrative_session_store_key,
)
from memory_remains.session_visibility import is_incognito_session_key


@dataclass(frozen=True)
class SessionHistorySource:
    """Host-authorized catalog row. Supply both visibility decisions explicitly."""

    entry: ingestion.SessionCorpusEntry
    private: bool
    deleted: bool
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SessionHistoryTranscript:
    """Authenticated snapshot with its file or store fingerprint."""

    events: Iterable[object]
    mtime_ms: int
    size: int


@dataclass(frozen=True)
class SessionBackfillProvider:
    """Read-only callbacks for a consistent host snapshot, including retained sessions."""

    sessions: Callable[[str], Iterable[SessionHistorySource]]
    read: Callable[[ingestion.SessionCorpusEntry], SessionHistoryTranscript]


@dataclass(frozen=True)
class SessionBackfillResult:
    """Aggregate counts only. A successful publication also returns its rollback ID."""

    days: tuple[tuple[str, int], ...]
    has_more: bool
    batch_id: str | None = None
    staged_entries: int = 0
    written_diary_entries: int = 0

    @property
    def candidate_count(self) -> int:
        return sum(count for _, count in self.days)


def _day(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", js_trim(value)):
        raise ValueError("Expected a calendar day in YYYY-MM-DD format")
    return date.fromisoformat(js_trim(value)).isoformat()


def _admitted(
    row: SessionHistorySource, agent: str, policy: ingestion.SessionAdmissionPolicy | None
) -> ingestion.SessionIngestionSource | None:
    entry = row.entry
    if (
        row.private is not False
        or row.deleted is not False
        or entry.agent_id != agent
        or entry.transcript_source not in {"sqlite", "file"}
        or entry.artifact_kind not in {"active-session", "retained-session"}
        or entry.generated_by_dreaming_narrative
        or entry.generated_by_cron_run
        or not entry.session_key
        or not entry.session_file
        or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", entry.session_id)
    ):
        return None
    key = js_trim(entry.session_key).lower()
    prefix = f"agent:{agent.lower()}:"
    if not key.startswith("agent:"):
        key = prefix + key
    if (
        not key.startswith(prefix)
        or not key[len(prefix) :]
        or is_incognito_session_key(key)
        or is_cron_run_session_key(key)
        or is_dreaming_narrative_session_store_key(key)
        or ":subagent:" in key
        or key.endswith(":heartbeat")
    ):
        return None
    if entry.transcript_source == "file":
        # Compare the supplied spelling before any path normalization. A nested
        # archive with a familiar basename has no authority over an active file.
        path = Path(entry.session_file)
        if (
            not path.is_absolute()
            or ".." in path.parts
            or str(path) != entry.session_file
            or ingestion.extract_agent_id_from_sessions_dir(str(path.parent)) != agent
        ):
            return None
        filename = path.name
        if filename != f"{entry.session_id}.jsonl" or not is_primary_session_transcript_file_name(filename):
            return None
    source = ingestion.session_ingestion_source_from_corpus(entry)
    if source is None or ingestion.session_exclusion_reason(
        source,
        policy,
        load_session_metadata=lambda *_: row.metadata,
    ):
        return None
    return source


def _sources(
    agent: str,
    provider: SessionBackfillProvider,
    policy: ingestion.SessionAdmissionPolicy | None,
    ledger: MemoryEntryOriginLedger,
) -> dict[str, tuple[ingestion.SessionIngestionSource, ingestion.SessionCorpusEntry]]:
    rows = [row for row in provider.sessions(agent) if row.entry.agent_id == agent]
    sessions: set[str] = set()
    paths: set[str] = set()
    admitted = {}
    for row in rows:
        entry = row.entry
        # Check aliases before any transcript read, including collisions with a
        # private row. A SQLite database may hold many distinct logical sessions.
        # Compare the logical paths even if separate live export cursors
        # would disambiguate their owners.
        path = ingestion.session_path_from_corpus(entry)
        if path in paths or entry.session_id in sessions:
            raise SessionBackfillConflict("Ambiguous session ownership in the host catalog")
        sessions.add(entry.session_id)
        paths.add(path)
        source = _admitted(row, agent, policy)
        if source is not None:
            admitted[entry.session_id] = (source, entry)
    for marker in read_owned_session_tombstones(ledger.database_path(agent), agent, list(admitted)):
        admitted.pop(marker.session_id, None)
    return admitted


def _order(candidate: ingestion.SessionIngestionCandidate) -> tuple:
    return (
        candidate.day,
        candidate.provenance["observedAt"],
        locale_sort_key(candidate.scope),
        candidate.line_number,
    )


def execute_session_backfill_batch(
    *,
    config: MemoryConfig,
    ledger: MemoryEntryOriginLedger,
    provider: SessionBackfillProvider,
    now_ms: int,
    apply: bool = False,
    from_day: str | None = None,
    to_day: str | None = None,
    limit_days: int = 92,
    timezone: str | None = None,
    admission_policy: ingestion.SessionAdmissionPolicy | None = None,
    redact_text: Callable[[str], str] | None = None,
) -> SessionBackfillResult:
    """Preview one batch or publish it with explicit apply=True.

    The host controls continuation and supplies authoritative catalog,
    visibility and provenance facts. A source error aborts the batch.
    """
    start, end = _day(from_day), _day(to_day)
    if start and end and start > end:
        raise ValueError("from_day must not be after to_day")
    if type(limit_days) is not int or limit_days <= 0:
        raise ValueError("limit_days must be a positive integer")
    if type(apply) is not bool:
        raise ValueError("apply must be a boolean")

    def classify(day: str) -> ingestion.DayDisposition:
        return "block" if (start and day < start) or (end and day > end) else "include"

    root = Path(config.workspace_dir).resolve()
    agent = config.agent_id
    check_pending(root)
    checkpoint, state = load_checkpoint(root)
    admitted = _sources(agent, provider, admission_policy, ledger)
    cap = ingestion._session_file_cap(len(admitted))
    scans = {}
    candidates = []
    total = 0
    for source, entry in sorted(admitted.values(), key=lambda pair: locale_sort_key(pair[0].session_path)):
        transcript = provider.read(entry)
        events = list(transcript.events)
        for event in events:
            if not isinstance(event, Mapping):
                continue
            if event.get("type") == "session" and event.get("id", entry.session_id) != entry.session_id:
                raise SessionBackfillConflict("Transcript belongs to another session")
            if event.get("type") == "reset":
                raise SessionBackfillConflict("Host must supply an authorized history slice across resets")
        built = ingestion._build_ingestion_entry(
            events=events,
            mtime_ms=transcript.mtime_ms,
            session_kind="interactive",
            session_key=entry.session_key,
            redact_text=redact_text,
        )
        scan = ingestion._scan_session_entry(
            source=source,
            built=ingestion.SessionFileEntry(built, transcript.mtime_ms, transcript.size),
            previous=state.files.get(source.state_key),
            seen_messages=state.seen_messages,
            timezone=timezone,
            max_candidates=None,
            classify_day=classify,
            accept_provenance=lambda p: p["originClass"] in {"owner", "agent"},
        )
        if scan.candidates:
            total += len(scan.candidates)
            ordered = sorted(scan.candidates, key=_order)
            if len(ordered) > cap:
                omitted = min(c.content_index for c in ordered[cap:])
                scan.scanned_end_index = min(scan.scanned_end_index, omitted)
            scan.candidates = sorted(ordered[:cap], key=lambda c: c.content_index)
            scans[source.state_key] = scan
            candidates.extend(scan.candidates)
    bounded = sorted(candidates, key=_order)[: ingestion.SESSION_INGESTION_MAX_MESSAGES_PER_SWEEP]
    days = [(day, list(rows)) for day, rows in groupby(bounded, key=lambda c: c.day)][:limit_days]
    selected = [c for _, rows in days for c in rows]
    counts = tuple((day, len(rows)) for day, rows in days)
    has_more = total > len(selected)
    if not selected:
        return SessionBackfillResult((), False)

    # Never call the host while holding the publication guard. This also catches
    # a session becoming private or disappearing during a slow transcript read.
    selected_ids = {c.session_origin["sessionId"] for c in selected if c.session_origin}

    def revalidate() -> None:
        current = _sources(agent, provider, admission_policy, ledger)
        if any(current.get(sid) != admitted[sid] for sid in selected_ids):
            raise SessionBackfillConflict("Session eligibility changed during backfill")

    revalidate()
    if not apply:
        return SessionBackfillResult(counts, has_more)

    chosen = {c.hash for c in selected}
    for state_key in {c.state_key for c in selected}:
        scan = scans[state_key]
        cursor = scan.file_state
        assert cursor is not None
        # An earlier line may be outside the date window or deferred by a cap.
        cursor.last_content_line = min(
            scan.scanned_end_index,
            scan.progress_block_index if scan.progress_block_index is not None else scan.scanned_end_index,
            next((c.content_index for c in scan.candidates if c.hash not in chosen), scan.scanned_end_index),
        )
        state.files[state_key] = cursor
    for candidate in selected:
        state.seen_messages.setdefault(candidate.scope, []).append(candidate.hash)

    with memory_workspace_lock(root):
        check_pending(root)
        # Another operation may have held the workspace lease since the scan.
        revalidate()
        with ledger.guard_session_publication([agent]):
            if any(read_owned_session_tombstones(ledger.database_path(agent), agent, sorted(selected_ids))):
                raise SessionBackfillConflict("Session forgotten during backfill")
            batch_id, staged, written = apply_batch(config, ledger, root, days, now_ms, checkpoint, state)
    return SessionBackfillResult(counts, has_more, batch_id, staged, written)
