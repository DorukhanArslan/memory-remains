"""Convert eligible messages from host-supplied transcripts into daily recall signals."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from memory_remains.atomic_publication import MemoryPublicationPathError, append_owned_corpus_lines
from memory_remains.bootstrap._js import JS_SPACE_CLASS, js_trim, js_utf8_encode, truncate_utf16_safe, utf16_len
from memory_remains.config import SAFE_AGENT_ID_RE, MemoryConfig
from memory_remains.consolidation._util import write_json_atomic
from memory_remains.consolidation.corpus_archive import SESSION_CORPUS_RELATIVE_DIR, read_archive_snapshot
from memory_remains.consolidation.daily_ingestion import (
    calculate_lookback_cutoff_ms,
    is_day_within_lookback,
    normalize_memory_day,
)
from memory_remains.consolidation.origins import MemoryEntryOriginLedger, normalize_ledger_agent_id, same_ledger_owner
from memory_remains.consolidation.recall import (
    contains_transcript_turn,
    normalize_memory_path,
    record_short_term_recalls,
)
from memory_remains.consolidation.session_backfill import _contains_nested_turn
from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, RuntimeIdentity
from memory_remains.session_artifacts import parse_usage_counted_session_id_from_file_name
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_corpus import _classify_session_entry, _cron_generated_session_keys
from memory_remains.session_entry import (
    SessionEntry,
    _default_strip_runtime_context,
    build_session_entry,
    matches_session_entry_prefix_hash,
    parse_jsonl_records,
)
from memory_remains.consolidation.store import memory_workspace_lock, read_store_entries, recall_store_path

SESSION_INGESTION_STATE_RELATIVE_PATH = Path("memory") / ".dreams" / "session-ingestion.json"
SESSION_INGESTION_SCORE = 0.58
SESSION_INGESTION_MAX_MESSAGES_PER_SWEEP = 240
SESSION_INGESTION_MAX_MESSAGES_PER_FILE = 80
SESSION_INGESTION_MIN_MESSAGES_PER_FILE = 12
SESSION_INGESTION_MIN_SNIPPET_CHARS = 12
SESSION_INGESTION_MAX_SNIPPET_CHARS = 280
SESSION_INGESTION_MAX_TRACKED_SCOPES = 2048
SESSION_INGESTION_MAX_TRACKED_MESSAGES_PER_SESSION = 4096

_WHITESPACE_RUN_RE = re.compile(f"[{JS_SPACE_CLASS}]+")
_CHECKPOINT_TRANSCRIPT_RE = re.compile(r"\.checkpoint\..+\.jsonl\Z", re.IGNORECASE | re.ASCII)
# A live citation must identify exactly one session for both Forget parsers.
_CITABLE_SESSION_ID = re.compile(rf"[^{JS_SPACE_CLASS}\[\]#;:/)]+")

DayDisposition = Literal["include", "skip", "block"]
ScanStatus = Literal["absent", "excluded", "unavailable", "unchanged", "scanned"]


# --- data ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionCorpusEntry:
    """A host-owned JSONL export or an active transcript in an explicitly bound catalog."""

    agent_id: str
    session_id: str
    session_file: str
    session_key: str | None = None
    session_kind: str | None = "interactive"
    artifact_kind: str = "active-session"
    # "sqlite": the host's session store owns the transcript (upstream: the agent's SQLite store; the
    # logical path is ``sessions/<agent>/<id>``, the scope carries it and the reset-recall cutoff is
    # read from the events). "file": a JSONL transcript file (``sessions/<agent>/<file>``).
    transcript_source: str = "file"
    store_path: str | None = None
    updated_at_ms: float | None = None
    generated_by_dreaming_narrative: bool = False
    generated_by_cron_run: bool = False
    catalog: MemorySessionCatalog | None = None


@dataclass(frozen=True)
class SessionAdmissionPolicy:
    """``SessionAdmissionPolicy`` (``memoryPolicy.excludeSessions``)."""

    hook_external_content_sources: tuple[str, ...] = ()
    channels: tuple[str, ...] = ()
    chat_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class SessionIngestionSource:
    agent_id: str
    absolute_path: str
    foreign: bool
    session_path: str
    state_key: str
    scope: str
    build_options: Mapping[str, Any]
    session_origin: Mapping[str, str] | None = None
    legacy_scope: str | None = None
    citation: str | None = None
    catalog: MemorySessionCatalog | None = None


@dataclass
class SessionIngestionFileState:
    mtime_ms: int
    size: int
    content_hash: str
    line_count: int
    last_content_line: int
    excluded_reason: str | None = None
    catalog_revision: str | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "mtimeMs": self.mtime_ms,
            "size": self.size,
            "contentHash": self.content_hash,
            "lineCount": self.line_count,
            "lastContentLine": self.last_content_line,
        }
        if self.excluded_reason:
            out["excludedReason"] = self.excluded_reason
        if self.catalog_revision:
            out["catalogRevision"] = self.catalog_revision
        return out


@dataclass
class SessionIngestionState:
    files: dict[str, SessionIngestionFileState] = field(default_factory=dict)
    seen_messages: dict[str, list[str]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "version": 3,
            "files": {key: value.to_json() for key, value in self.files.items()},
            "seenMessages": {key: list(value) for key, value in self.seen_messages.items()},
        }


@dataclass(frozen=True)
class SessionIngestionCandidate:
    day: str
    snippet: str
    rendered: str
    provenance: Mapping[str, Any]
    content_index: int
    hash: str
    line_number: int
    scope: str
    state_key: str
    session_origin: Mapping[str, str] | None = None


@dataclass
class SessionIngestionScan:
    status: ScanStatus
    candidates: list[SessionIngestionCandidate]
    file_state: SessionIngestionFileState | None = None
    progress_block_index: int | None = None
    scanned_end_index: int = 0


# --- paths --------------------------------------------------------------------------------


def extract_agent_id_from_sessions_dir(sessions_dir: str) -> str | None:
    parts = [part for part in re.split(r"[\\/]", sessions_dir) if part]
    if len(parts) < 3 or parts[-1] != "sessions" or parts[-3] != "agents" or not parts[-2]:
        return None
    return parts[-2]


def extract_agent_id_from_session_path(abs_path: str) -> str | None:
    """``extractAgentIdFromSessionPath``: the nearest canonical ``agents/<id>/sessions`` ancestor."""
    current = os.path.dirname(os.path.abspath(abs_path))
    while True:
        if os.path.basename(current) == "sessions":
            agent_id = extract_agent_id_from_sessions_dir(current)
            if agent_id:
                return agent_id
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent


def session_path_for_file(abs_path: str) -> str:
    """``sessionPathForFile``: ``sessions/<agent>/<file>`` (``sessions/<file>`` outside an agent directory)."""
    agent_id = extract_agent_id_from_session_path(abs_path)
    parts = ["sessions", *([agent_id] if agent_id else []), os.path.basename(abs_path)]
    return "/".join(parts)


def build_session_scope(agent_id: str, session_id: str) -> str:
    return f"{agent_id}:{session_id}"


def session_path_from_corpus(entry: SessionCorpusEntry) -> str:
    """``sessionPathFromCorpus``."""
    if entry.transcript_source == "sqlite":
        return f"sessions/{entry.agent_id}/{entry.session_id}"
    return session_path_for_file(entry.session_file)


def _session_citation_path(entry: SessionCorpusEntry) -> str:
    """Use the exact session ID in the existing Forget citation grammar."""
    session = entry.session_id
    filename = f"{session}.jsonl"
    # Forget decodes recognized file and archive names once. An ID that
    # already looks like one needs its own suffix, even for SQLite.
    if parse_usage_counted_session_id_from_file_name(session) or (
        entry.transcript_source != "sqlite" and parse_usage_counted_session_id_from_file_name(filename) == session
    ):
        session = filename
    return f"sessions/{entry.agent_id}/{session}"


def session_ingestion_state_key_from_corpus(entry: SessionCorpusEntry) -> str:
    path = session_path_from_corpus(entry)
    citation = _session_citation_path(entry)
    key = f"{entry.agent_id}:{citation}"
    if path == citation:
        return key
    # A host can supply messages.jsonl for many sessions. Never transfer a
    # complete or partial cursor by basename, even if size and mtime match.
    # Keep absolute host paths out of the checkpoint.
    identity = json.dumps([entry.transcript_source, entry.session_id, path], ensure_ascii=True).encode("ascii")
    return f"{key}#export-{hashlib.sha256(identity).hexdigest()}"


def session_ingestion_source_from_corpus(entry: SessionCorpusEntry) -> SessionIngestionSource | None:
    """``sessionIngestionSourceFromCorpus``: only interactive sessions are ingested."""
    session_path = session_path_from_corpus(entry)
    if entry.session_kind != "interactive":
        return None
    sqlite = entry.transcript_source == "sqlite"
    origin: dict[str, str] = {"agentId": entry.agent_id, "sessionId": entry.session_id}
    if entry.session_key:
        origin["sessionKey"] = entry.session_key
    options: dict[str, Any] = {"sessionKind": "interactive"}
    if sqlite:
        options["agentId"] = entry.agent_id
        options["sessionId"] = entry.session_id
    if entry.session_key:
        options["sessionKey"] = entry.session_key
    if entry.store_path:
        options["storePath"] = entry.store_path
    elif sqlite and entry.catalog is not None:
        options["storePath"] = str(entry.catalog.store_path)
    if entry.updated_at_ms is not None:
        options["updatedAtMs"] = entry.updated_at_ms
    if entry.generated_by_dreaming_narrative:
        options["generatedByDreamingNarrative"] = True
    if entry.generated_by_cron_run:
        options["generatedByCronRun"] = True
    return SessionIngestionSource(
        agent_id=entry.agent_id,
        absolute_path=entry.session_file,
        foreign=False,
        session_path=session_path,
        state_key=session_ingestion_state_key_from_corpus(entry),
        scope=f"{entry.agent_id}:{session_path}" if sqlite else build_session_scope(entry.agent_id, entry.session_id),
        session_origin=origin,
        build_options=options,
        legacy_scope=build_session_scope(entry.agent_id, entry.session_id) if sqlite else None,
        citation=f"{entry.agent_id}/{_session_citation_path(entry)}",
        catalog=entry.catalog if sqlite else None,
    )


def foreign_session_ingestion_source(agent_id: str, archive_file: str) -> SessionIngestionSource:
    """``foreignSessionIngestionSource``: a caller-supplied archive; its provenance is never trusted."""
    absolute = os.path.abspath(archive_file)
    normalized = absolute.replace("\\", "/")
    return SessionIngestionSource(
        agent_id=agent_id,
        absolute_path=absolute,
        foreign=True,
        session_path=session_path_for_file(absolute),
        state_key=f"session-backfill:{normalized}",
        scope=f"archive:{agent_id}:{normalized}",
        build_options={"sessionKind": "interactive"},
    )


# --- admission ----------------------------------------------------------------------------


def resolve_admission_policy(plugin_config: Mapping[str, Any] | None) -> SessionAdmissionPolicy | None:
    """``resolveAdmissionPolicy``: ``memoryPolicy.excludeSessions`` of the plugin config."""
    policy_config = plugin_config.get("memoryPolicy") if plugin_config else None
    exclusions = policy_config.get("excludeSessions") if isinstance(policy_config, Mapping) else None
    if not isinstance(exclusions, Mapping):
        return None

    def values(key: str) -> tuple[str, ...]:
        raw = exclusions.get(key)
        if not isinstance(raw, list):
            return ()
        return tuple(text for text in (js_trim(str(item)) for item in raw if isinstance(item, str)) if text)

    policy = SessionAdmissionPolicy(
        values("hookExternalContentSources"), values("channels"), values("chatTypes")
    )
    return policy if (policy.hook_external_content_sources or policy.channels or policy.chat_types) else None


MetadataLoader = Callable[[Mapping[str, str], str | None], Mapping[str, Any] | None]


def session_exclusion_reason(
    source: SessionIngestionSource,
    policy: SessionAdmissionPolicy | None = None,
    forgotten_session_ids: set[str] | None = None,
    *,
    origins: MemoryEntryOriginLedger | None = None,
    load_session_metadata: MetadataLoader | None = None,
) -> str | None:
    """``sessionExclusionReason``: ``forgotten`` (a tombstone) or the admission policy's ``kind:value``."""
    if not source.session_origin:
        return None
    agent_id = source.session_origin["agentId"]
    session_id = source.session_origin["sessionId"]
    if forgotten_session_ids is not None:
        forgotten = session_id in forgotten_session_ids
    elif origins is not None:
        forgotten = bool(origins.list_session_tombstones(agent_id, [session_id]))
    else:
        forgotten = False
    if forgotten:
        return "forgotten"
    if policy is None or load_session_metadata is None:
        return None
    metadata = load_session_metadata(dict(source.session_origin), source.build_options.get("storePath"))
    return _metadata_exclusion(policy, metadata)


def _metadata_exclusion(policy: SessionAdmissionPolicy, metadata: Mapping[str, Any] | None) -> str | None:
    if not metadata:
        return None
    hook_source = metadata.get("hookExternalContentSource")
    if hook_source and hook_source in policy.hook_external_content_sources:
        return f"hookExternalContentSource:{hook_source}"
    channel = metadata.get("channel")
    if channel and channel in policy.channels:
        return f"channel:{channel}"
    chat_type = metadata.get("chatType")
    return f"chatType:{chat_type}" if chat_type and chat_type in policy.chat_types else None


# --- the scan -----------------------------------------------------------------------------


def _collapse(text: str) -> str:
    return _WHITESPACE_RUN_RE.sub(" ", text)


def _build_ingestion_entry(*, redact_text: Callable[[str], str] | None, **options: Any) -> SessionEntry:
    """Filter the whole source message while its logical lines are still available."""
    def strip_context(text: str) -> str:
        visible = _default_strip_runtime_context(text)
        return "" if contains_transcript_turn(visible) else visible

    def redact(text: str) -> str:
        assert redact_text is not None
        masked = redact_text(text)
        return "" if contains_transcript_turn(masked) else masked

    return build_session_entry(
        **options, strip_runtime_context=strip_context, redact_text=redact if redact_text is not None else None,
    )


def normalize_session_corpus_snippet(value: str) -> str:
    if _contains_nested_turn(value):
        return ""
    return truncate_utf16_safe(js_trim(_collapse(value)), SESSION_INGESTION_MAX_SNIPPET_CHARS)


def hash_session_message_id(value: str) -> str:
    return hashlib.sha1(js_utf8_encode(value)).hexdigest()


@dataclass(frozen=True)
class SessionFileEntry:
    """The part of ``SessionFileEntry`` a scan reads (``mtime_ms`` and ``size`` are the file's)."""

    entry: SessionEntry
    mtime_ms: float
    size: int
    catalog_revision: str | None = None


def _stat_fingerprint(path: str) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return None
    mtime_ms = info.st_mtime_ns // 1_000_000
    return max(0, mtime_ms), info.st_size


def build_session_file_entry(
    source: SessionIngestionSource,
    *,
    redact_text: Callable[[str], str] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    origins: MemoryEntryOriginLedger | None = None,
) -> SessionFileEntry | None:
    """``buildSessionEntry`` of a JSONL transcript file (``None`` when it cannot be read)."""
    try:
        with Path(source.absolute_path).open("rb") as handle:
            info = os.fstat(handle.fileno())
            # A host alias can move after discovery or the checkpoint stat.
            if not source.foreign and not _matches_live_source(source, origins, opened=info):
                return None
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    seconds, nanos = divmod(info.st_mtime_ns, 1_000_000_000)
    mtime_ms = seconds * 1000 + nanos / 1e6
    options = source.build_options
    entry = _build_ingestion_entry(
        records=parse_jsonl_records(text),
        mtime_ms=mtime_ms,
        session_kind=options.get("sessionKind") or "unknown",
        # The host's flags are authoritative for a file transcript; the key never classifies it.
        generated_by_dreaming_narrative=bool(options.get("generatedByDreamingNarrative")),
        generated_by_cron_run=bool(options.get("generatedByCronRun")),
        reset_recall_cutoff=None if options.get("agentId") else {"state": "absent"},
        redact_text=redact_text,
        runtime_identity=runtime_identity,
    )
    return SessionFileEntry(entry, mtime_ms, info.st_size)


def _empty_scan(status: ScanStatus, file_state: SessionIngestionFileState | None = None) -> SessionIngestionScan:
    return SessionIngestionScan(
        status, [], file_state, scanned_end_index=file_state.last_content_line if file_state else 0
    )


def _catalog_entry(
    source: SessionIngestionSource,
    previous: SessionIngestionFileState | None,
    *,
    origins: MemoryEntryOriginLedger | None,
    policy: SessionAdmissionPolicy | None,
    redact_text: Callable[[str], str] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    verify_content: bool = False,
    validate_only: bool = False,
) -> SessionFileEntry | SessionIngestionScan:
    """Stat and export one live generation. No host callbacks run inside the read transaction."""
    catalog = source.catalog
    assert catalog is not None
    options = source.build_options
    key = options.get("sessionKey")
    if not key or not _matches_live_source(source, origins):
        return _empty_scan("unavailable", previous)
    if options.get("generatedByDreamingNarrative") or options.get("generatedByCronRun"):
        return _empty_scan("excluded")
    try:
        info = catalog.path.stat()
        with catalog._live_transcript(options["sessionId"], key) as reader:
            if reader is None:
                return _empty_scan("absent")
            if not os.path.samestat(info, catalog.path.stat()):
                return _empty_scan("unavailable", previous)
            row = reader.window
            lineage = reader.lineage()
            cron = _cron_generated_session_keys(lineage)
            if any(_classify_session_entry(name, lineage[name], cron)["session_kind"] != "interactive"
                   for name in {reader.session_key, row["session_key"]}):
                return _empty_scan("excluded")
            if policy and any(_metadata_exclusion(policy, metadata) for metadata in reader.metadata()):
                return _empty_scan("excluded")
            # Keep activity time for undated messages. A revision belongs only
            # to this database, owner and window, never to a prior JSONL export.
            activity = row["transcript_updated_at"] if row["transcript_updated_at"] is not None else row["updated_at"]
            # An in-place database restore can reuse the inode and revision counter.
            identity = [str(catalog.path), info.st_dev, info.st_ino, catalog.agent_id, reader.session_key,
                        row["session_id"], row["generation"], row["revision"], row["mutation_at"]]
            revision = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            same = previous is not None and previous.catalog_revision == revision and previous.mtime_ms == math.floor(activity)
            if validate_only:
                return _empty_scan("unchanged" if same else "unavailable", previous)
            if (not verify_content and same and previous and previous.content_hash
                    and previous.last_content_line >= previous.line_count):
                try:
                    if reader.size_bytes() == previous.size:
                        return _empty_scan("unchanged", previous)
                except sqlite3.Error:
                    pass  # An unknown stat can still have a readable export.
            events, size = reader.export()
    except (OSError, sqlite3.Error, ValueError, RecursionError):
        return _empty_scan("unavailable", previous)
    entry = _build_ingestion_entry(
        events=events, mtime_ms=activity, session_kind="interactive", session_key=key,
        redact_text=redact_text, runtime_identity=runtime_identity,
    )
    return SessionFileEntry(entry, activity, size, revision)


def scan_session_ingestion_source(
    *,
    source: SessionIngestionSource,
    previous: SessionIngestionFileState | None = None,
    seen_messages: Mapping[str, Sequence[str]],
    timezone: str | None = None,
    max_candidates: int | None = None,
    verify_content: bool = False,
    accept_provenance: Callable[[Mapping[str, Any]], bool] | None = None,
    classify_day: Callable[[str], DayDisposition],
    build_entry: Callable[[SessionIngestionSource], SessionFileEntry | None] | None = None,
    origins: MemoryEntryOriginLedger | None = None,
    admission_policy: SessionAdmissionPolicy | None = None,
    redact_text: Callable[[str], str] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
) -> SessionIngestionScan:
    """``scanSessionIngestionSource``."""
    if source.catalog is not None:
        built = _catalog_entry(
            source, previous, origins=origins, policy=admission_policy, verify_content=verify_content,
            redact_text=redact_text, runtime_identity=runtime_identity,
        )
        if isinstance(built, SessionIngestionScan):
            return built
    elif build_entry and source.build_options.get("agentId") and source.build_options.get("storePath"):
        # An explicitly supplied SQLite snapshot builder owns the logical path.
        built = build_entry(source)
    else:
        fingerprint = _stat_fingerprint(source.absolute_path)
        if fingerprint is None:
            return _empty_scan("absent")
        if (
            not verify_content
            and previous is not None
            and previous.catalog_revision is None
            and previous.mtime_ms == fingerprint[0]
            and previous.size == fingerprint[1]
            and len(previous.content_hash) > 0
            and previous.last_content_line >= previous.line_count
        ):
            return _empty_scan("unchanged", previous)
        built = build_entry(source) if build_entry else build_session_file_entry(
            source, redact_text=redact_text, runtime_identity=runtime_identity, origins=origins,
        )
    if built is None:
        # Transient failures collapse to None; the stat above owns absence, so keep the checkpoint.
        return _empty_scan("unavailable", previous)
    return _scan_session_entry(
        source=source, built=built, previous=previous, seen_messages=seen_messages, timezone=timezone,
        max_candidates=max_candidates, accept_provenance=accept_provenance, classify_day=classify_day,
    )


def _scan_session_entry(
    *,
    source: SessionIngestionSource,
    built: SessionFileEntry,
    previous: SessionIngestionFileState | None,
    seen_messages: Mapping[str, Sequence[str]],
    timezone: str | None,
    max_candidates: int | None,
    accept_provenance: Callable[[Mapping[str, Any]], bool] | None,
    classify_day: Callable[[str], DayDisposition],
) -> SessionIngestionScan:
    """Scan one verified snapshot, including host-owned transcripts without a file."""
    from memory_remains.consolidation.promotion import format_memory_dreaming_day

    entry = built.entry
    file_mtime = math.floor(max(0, built.mtime_ms))
    file_size = math.floor(max(0, built.size))
    lines = entry.content.split("\n") if entry.content else []
    terminal = SessionIngestionFileState(
        file_mtime, file_size, js_trim(entry.hash), len(lines), len(lines), catalog_revision=built.catalog_revision,
    )
    if entry.generated_by_dreaming_narrative or entry.generated_by_cron_run:
        return _empty_scan("excluded", terminal)
    if (
        previous is not None
        and previous.mtime_ms == file_mtime
        and previous.catalog_revision == built.catalog_revision
        and previous.size == file_size
        and previous.content_hash == terminal.content_hash
        and previous.line_count == len(lines)
        and previous.last_content_line >= len(lines)
    ):
        return _empty_scan("unchanged", previous)
    previous_matches = (
        previous is not None
        and len(previous.content_hash) > 0
        and (
            (previous.line_count == len(lines) and previous.content_hash == terminal.content_hash)
            or (
                previous.line_count < len(lines)
                and matches_session_entry_prefix_hash(entry, previous.line_count, previous.content_hash)
            )
        )
    )
    start_index = max(0, min(previous.last_content_line if previous else 0, len(lines))) if previous_matches else 0
    seen = set(seen_messages.get(source.scope, ()))
    legacy_seen = set(seen_messages.get(source.legacy_scope, ())) if source.legacy_scope else None
    candidates: list[SessionIngestionCandidate] = []
    progress_block_index: int | None = None
    scanned_end_index = start_index
    for index in range(start_index, len(lines)):
        if max_candidates is not None and len(candidates) >= max_candidates:
            break
        scanned_end_index = index + 1
        snippet = normalize_session_corpus_snippet(lines[index])
        if utf16_len(snippet) < SESSION_INGESTION_MIN_SNIPPET_CHARS:
            continue
        line_number = entry.line_map[index] if index < len(entry.line_map) else index + 1
        timestamp_ms = entry.message_timestamps_ms[index] if index < len(entry.message_timestamps_ms) else 0
        parsed = (
            entry.line_provenance[index]
            if index < len(entry.line_provenance)
            else {
                "originClass": "untrusted",
                "sessionKind": "interactive",
                "observedAt": timestamp_ms or built.mtime_ms,
            }
        )
        # Foreign JSONL is caller-controlled; only canonical stores authenticate provenance.
        provenance = {**parsed, "originClass": "untrusted"} if source.foreign else parsed
        if accept_provenance is not None and not accept_provenance(provenance):
            continue
        day = format_memory_dreaming_day(timestamp_ms or built.mtime_ms, timezone)
        disposition = classify_day(day)
        if disposition != "include":
            if disposition == "block" and progress_block_index is None:
                progress_block_index = index
            continue
        basis = f"ts:{math.floor(timestamp_ms)}" if timestamp_ms > 0 else f"line:{line_number}"
        message_hash = hash_session_message_id(f"{source.scope}\n{basis}\n{snippet}")
        legacy_hash = (
            hash_session_message_id(f"{source.legacy_scope}\n{basis}\n{snippet}") if source.legacy_scope else None
        )
        if message_hash in seen or (legacy_hash and legacy_seen is not None and legacy_hash in legacy_seen):
            continue
        citation = source.citation or f"{source.agent_id}/{source.session_path}"
        # The snippet is already bounded. Clipping a trusted citation can
        # change the session ID or consume the entire message.
        rendered = f"[{citation}#L{line_number}] {snippet}"
        if source.citation is None:
            rendered = truncate_utf16_safe(rendered, SESSION_INGESTION_MAX_SNIPPET_CHARS + 64)
        candidates.append(
            SessionIngestionCandidate(
                day=day,
                snippet=snippet,
                rendered=rendered,
                provenance=provenance,
                content_index=index,
                hash=message_hash,
                line_number=line_number,
                scope=source.scope,
                state_key=source.state_key,
                session_origin=source.session_origin,
            )
        )
        seen.add(message_hash)
    return SessionIngestionScan(
        "scanned",
        candidates,
        replace(terminal, last_content_line=scanned_end_index),
        progress_block_index,
        scanned_end_index,
    )


def merge_tracked_message_hashes(existing: Iterable[str], additions: Iterable[str]) -> list[str]:
    merged = list(dict.fromkeys([*existing, *additions]))
    return merged[-SESSION_INGESTION_MAX_TRACKED_MESSAGES_PER_SESSION:]


def _utf16_key(value: str) -> bytes:
    return value.encode("utf-16-be", "surrogatepass")


def trim_tracked_session_scopes(seen_messages: Mapping[str, list[str]]) -> dict[str, list[str]]:
    keep = set(sorted(seen_messages, key=_utf16_key)[-SESSION_INGESTION_MAX_TRACKED_SCOPES:])
    return {scope: hashes for scope, hashes in seen_messages.items() if scope in keep}


# --- the checkpoint -----------------------------------------------------------------------


def _js_number(value: object) -> float:
    if isinstance(value, bool):
        return float(value)
    if value is None:
        return 0.0
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        text = js_trim(value)
        if not text:
            return 0.0
        try:
            return float(text)
        except ValueError:
            return math.nan
    return math.nan


def normalize_session_ingestion_state(raw: object) -> SessionIngestionState:
    """``normalizeSessionIngestionState``."""
    record = raw if isinstance(raw, Mapping) else {}
    state = SessionIngestionState()
    files_raw = record.get("files")
    if isinstance(files_raw, Mapping):
        for key, value in files_raw.items():
            if not isinstance(value, Mapping) or not js_trim(str(key)):
                continue
            mtime_ms, size = _js_number(value.get("mtimeMs")), _js_number(value.get("size"))
            if not math.isfinite(mtime_ms) or mtime_ms < 0 or not math.isfinite(size) or size < 0:
                continue
            line_count_raw = _js_number(value.get("lineCount"))
            last_raw = _js_number(value.get("lastContentLine"))
            line_count = math.floor(line_count_raw) if math.isfinite(line_count_raw) and line_count_raw >= 0 else 0
            last_content_line = math.floor(last_raw) if math.isfinite(last_raw) and last_raw >= 0 else 0
            reason = value.get("excludedReason")
            state.files[key] = SessionIngestionFileState(
                math.floor(mtime_ms),
                math.floor(size),
                js_trim(value["contentHash"]) if isinstance(value.get("contentHash"), str) else "",
                line_count,
                min(line_count, last_content_line),
                js_trim(reason) if isinstance(reason, str) and js_trim(reason) else None,
                value.get("catalogRevision") if isinstance(value.get("catalogRevision"), str) else None,
            )
    seen_raw = record.get("seenMessages")
    if isinstance(seen_raw, Mapping):
        for scope, value in seen_raw.items():
            if not js_trim(str(scope)) or not isinstance(value, list):
                continue
            unique = dict.fromkeys(entry for entry in value if isinstance(entry, str))
            normalized = [text for text in (js_trim(entry) for entry in unique) if text]
            normalized = normalized[-SESSION_INGESTION_MAX_TRACKED_MESSAGES_PER_SESSION:]
            if normalized:
                state.seen_messages[scope] = normalized
    return state


def read_session_ingestion_state(workspace_dir: str | Path) -> SessionIngestionState:
    path = Path(workspace_dir) / SESSION_INGESTION_STATE_RELATIVE_PATH
    try:
        return normalize_session_ingestion_state(json.loads(path.read_text("utf-8")))
    except (OSError, ValueError):
        return SessionIngestionState()


def write_session_ingestion_state(workspace_dir: str | Path, state: SessionIngestionState) -> None:
    write_json_atomic(Path(workspace_dir) / SESSION_INGESTION_STATE_RELATIVE_PATH, state.to_json())


# --- the session corpus -------------------------------------------------------------------


def append_session_corpus_text(file_path: str | Path, content: str, *, workspace_dir: str | Path | None = None) -> int:
    """Append to a single-owner corpus file and return its previous line count."""
    path = Path(file_path)
    if workspace_dir is not None and ".." in path.relative_to(workspace_dir).parts:
        raise ValueError("Session corpus must stay in its workspace")
    try:
        return append_owned_corpus_lines(path, content.encode("utf-8", "surrogatepass"))
    except MemoryPublicationPathError as error:
        raise OSError(f"Cannot append to session corpus ({error.code}): {error}") from error


def append_session_corpus_lines(
    *, workspace_dir: str | Path, day: str, lines: Sequence[SessionIngestionCandidate]
) -> list[dict[str, Any]]:
    """``appendSessionCorpusLines``: add the day's rendered lines, return their search-result rows."""
    batches = _append_session_corpus_batches(Path(workspace_dir), {day: lines})
    return batches[0].results if batches else []


def _append_session_corpus_batches(
    root: Path, by_day: Mapping[str, Sequence[SessionIngestionCandidate]]
) -> list[SessionIngestionBatch]:
    ready = {}
    for day in sorted(by_day):
        lines = [
            line for line in by_day[day]
            if not _contains_nested_turn(line.snippet) and not _contains_nested_turn(line.rendered, rendered=True)
        ]
        if lines:
            ready[day] = lines

    # Forget may unlink a day but cannot delete an independently owned claim.
    # Check every date before appending any. An archive receipt retires only
    # the exact observations that belonged to the previous corpus generation.
    missing = set()
    for day in ready:
        path = Path(SESSION_CORPUS_RELATIVE_DIR) / f"{day}.txt"
        try:
            if (root / path).lstat().st_size:
                continue
        except FileNotFoundError:
            pass
        missing.add(path)
    if missing:
        document, archive = read_archive_snapshot(
            recall_store_path(root), lambda path: read_store_entries(path, "recall")
        )
        entries = document["entries"]
        archived = archive.matching_keys(entries) if archive else set()
        for key, row in entries.items():
            path = row.get("path") if isinstance(row, dict) else None
            if key not in archived and isinstance(path, str) and Path(normalize_memory_path(path)) in missing:
                from memory_remains.atomic_publication import MemoryWriteConflictError

                raise MemoryWriteConflictError("An existing claim still cites the missing session corpus")

    batches = []
    for day, lines in ready.items():
        relative = f"{SESSION_CORPUS_RELATIVE_DIR}/{day}.txt"
        content = "".join(f"{entry.rendered}\n" for entry in lines)
        first = append_session_corpus_text(root / relative, content, workspace_dir=root)
        batches.append(SessionIngestionBatch(day, _session_corpus_results(relative, first, lines)))
    return batches


def _session_corpus_results(
    relative: str, existing_lines: int, lines: Sequence[SessionIngestionCandidate]
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for index, entry in enumerate(lines):
        row: dict[str, Any] = {
            "path": relative,
            "startLine": existing_lines + index + 1,
            "endLine": existing_lines + index + 1,
            "score": SESSION_INGESTION_SCORE,
            "snippet": entry.snippet,
            "source": "memory",
            "provenance": dict(entry.provenance),
        }
        if entry.session_origin:
            row["sessionOrigin"] = dict(entry.session_origin)
        results.append(row)
    return results


# --- the sweep ----------------------------------------------------------------------------


@dataclass
class SessionIngestionBatch:
    day: str
    results: list[dict[str, Any]]


@dataclass
class SessionIngestionCollection:
    batches: list[SessionIngestionBatch]
    next_state: SessionIngestionState
    changed: bool


def _session_file_cap(source_count: int) -> int:
    return min(
        SESSION_INGESTION_MAX_MESSAGES_PER_FILE,
        max(SESSION_INGESTION_MIN_MESSAGES_PER_FILE, -(-SESSION_INGESTION_MAX_MESSAGES_PER_SWEEP // max(1, source_count))),
    )


def live_citation_owner(agent_id: str, origins: MemoryEntryOriginLedger | None) -> str:
    """Use a stable spelling only where the host confirms the same ledger."""
    normalized = normalize_ledger_agent_id(agent_id)
    return normalized if same_ledger_owner(agent_id, normalized, origins) else agent_id


def _matches_live_owner(
    entry: SessionCorpusEntry, agent_id: str, origins: MemoryEntryOriginLedger | None,
) -> bool:
    return bool(_CITABLE_SESSION_ID.fullmatch(entry.session_id)) and _matches_corpus_owner(entry, agent_id, origins)


def _matches_corpus_owner(
    entry: SessionCorpusEntry, agent_id: str, origins: MemoryEntryOriginLedger | None,
) -> bool:
    """A host export may have an opaque name, but explicit owners must agree."""
    if not normalize_ledger_agent_id(agent_id) or not same_ledger_owner(agent_id, entry.agent_id, origins):
        return False
    key = js_trim(entry.session_key or "")
    if key[:6].lower() == "agent:":
        keyed, _, tail = key[6:].partition(":")
        if not same_ledger_owner(agent_id, keyed, origins) or not js_trim(tail) or tail.startswith(":"):
            return False
    return all(_matches_live_path(path, agent_id, origins) for path in (entry.session_file, entry.store_path) if path)


def _matches_live_path(
    path: str, owner: str, origins: MemoryEntryOriginLedger | None, *, opened: os.stat_result | None = None,
) -> bool:
    # Check both a host alias and the directory containing its destination.
    try:
        resolved = Path(path).resolve()
        for name in (path, str(resolved)):
            agent = extract_agent_id_from_session_path(name)
            if agent is not None and not same_ledger_owner(owner, agent, origins):
                return False
        return opened is None or os.path.samestat(opened, resolved.stat())
    except (OSError, RuntimeError):
        return False


def _matches_live_source(
    source: SessionIngestionSource, origins: MemoryEntryOriginLedger | None, *, opened: os.stat_result | None = None,
) -> bool:
    store_path = source.build_options.get("storePath")
    if store_path and not _matches_live_path(store_path, source.agent_id, origins):
        return False
    if source.catalog is not None:
        catalog = source.catalog
        if not same_ledger_owner(source.agent_id, catalog.agent_id, origins):
            return False
        try:
            if not store_path or Path(store_path).resolve() != catalog.store_path:
                return False
        except (OSError, RuntimeError):
            return False
        if not _matches_live_path(str(catalog.path), source.agent_id, origins):
            return False
    return _matches_live_path(source.absolute_path, source.agent_id, origins, opened=opened)


def _live_session_key(source: SessionIngestionSource | SessionIngestionCandidate) -> tuple[str, str] | None:
    # Forget follows the session across host exports and file names.
    origin = source.session_origin
    return (origin["agentId"], origin["sessionId"]) if origin else None


def _mark_forgotten_sources(
    sources: Sequence[SessionIngestionSource],
    origins: MemoryEntryOriginLedger,
    files: dict[str, SessionIngestionFileState],
) -> set[tuple[str, str]]:
    """Check exact session IDs again after host callbacks, once per owner."""
    blocked = {
        (agent, row.session_id)
        for agent in {source.agent_id for source in sources}
        for row in origins.list_session_tombstones(agent)
    }
    if not blocked:
        return set()
    retained = {source.state_key for source in sources if _live_session_key(source) not in blocked}
    for source in sources:
        if source.state_key not in retained:
            updated = math.floor(source.build_options.get("updatedAtMs") or 0)
            files[source.state_key] = SessionIngestionFileState(updated, 0, "", 0, 0, "forgotten")
    return blocked


def _reserve_catalog_sources(
    reservations: ExitStack,
    pending: Sequence[tuple[SessionIngestionSource, SessionIngestionFileState]],
    origins: MemoryEntryOriginLedger,
    policy: SessionAdmissionPolicy | None,
) -> set[tuple[str, str]]:
    """Defer affected sessions if a callback changed their source before publication."""
    catalogs = {s.catalog.path: s.catalog for s, _ in pending if s.catalog is not None}
    unavailable = set()
    # Reserve each shared database once, in path order, after host callbacks.
    for path, catalog in sorted(catalogs.items()):
        try:
            reservations.enter_context(catalog._reserve_live_transcripts())
        except (OSError, sqlite3.Error):
            unavailable.add(path)
    deferred = set()
    for source, checkpoint in pending:
        identity = _live_session_key(source)
        if source.catalog is None or identity is None:
            continue
        if source.catalog.path not in unavailable:
            check = _catalog_entry(source, checkpoint, origins=origins, policy=policy, validate_only=True)
            if isinstance(check, SessionIngestionScan) and check.status == "unchanged":
                continue
        deferred.add(identity)
    return deferred


def collect_session_ingestion_batches(
    *,
    workspace_dir: str | Path,
    agent_ids: Sequence[str] | None,
    corpus_entries: Callable[[str], Iterable[SessionCorpusEntry]],
    lookback_days: float,
    now_ms: float,
    timezone: str | None = None,
    state: SessionIngestionState,
    admission_policy: SessionAdmissionPolicy | None = None,
    origins: MemoryEntryOriginLedger | None = None,
    load_session_metadata: MetadataLoader | None = None,
    redact_text: Callable[[str], str] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
) -> SessionIngestionCollection:
    """``collectSessionIngestionBatches``: scan the sources of ``agent_ids`` (``None``: no workspace agents)."""
    if origins is None:
        # Every live transcript has a session owner. Defer before scanning or
        # appending so a later bound retry can still process every message.
        return SessionIngestionCollection([], state, False)
    if agent_ids is None:
        next_state = SessionIngestionState()
        return SessionIngestionCollection(
            [], next_state, json.dumps(next_state.to_json()) != json.dumps(state.to_json())
        )
    cutoff = calculate_lookback_cutoff_ms(now_ms, lookback_days)
    batch_by_day: dict[str, list[SessionIngestionCandidate]] = {}
    # A bounded sweep keeps the checkpoints of sources it never reaches; only a source that was
    # discovered and then proved absent is removed.
    next_files = dict(state.files)
    next_seen: dict[str, list[str]] = {scope: list(hashes) for scope, hashes in state.seen_messages.items()}
    sources: list[SessionIngestionSource] = []
    for agent_id in agent_ids:
        owner = live_citation_owner(agent_id, origins)
        if not SAFE_AGENT_ID_RE.fullmatch(owner):
            continue
        known_state_keys: set[str] = set()
        forgotten = {tombstone.session_id for tombstone in origins.list_session_tombstones(agent_id)}
        consistent = True
        for entry in corpus_entries(agent_id):
            if not _matches_live_owner(entry, agent_id, origins):
                consistent = False
                continue
            # Cite the requesting workspace owner, retaining the host spelling
            # for callbacks and ledger rows after verifying the shared mapping.
            ledger_owner = entry.agent_id
            if ledger_owner != owner:
                entry = replace(entry, agent_id=owner)
            known_state_keys.add(session_ingestion_state_key_from_corpus(entry))
            source = session_ingestion_source_from_corpus(entry)
            if source is None:
                continue
            if ledger_owner != owner:
                origin = {**(source.session_origin or {}), "agentId": ledger_owner}
                source = replace(source, agent_id=ledger_owner, session_origin=origin)
            # Dreaming learns only from the live corpus; retained archives stay for memory_search.
            if entry.artifact_kind != "active-session" or _CHECKPOINT_TRANSCRIPT_RE.search(
                os.path.basename(entry.session_file)
            ):
                continue
            loader = load_session_metadata
            if source.catalog is not None:
                if not _matches_live_source(source, origins):
                    continue
                # The bound reader checks both policy snapshots in its read-only
                # transaction. Preserve any additional host admission restrictions.
                if loader == source.catalog.load_session_metadata:
                    loader = None
            excluded = session_exclusion_reason(
                source,
                admission_policy,
                forgotten,
                load_session_metadata=loader,
            )
            if excluded:
                # Record the exclusion before any content is read; the empty fingerprint makes
                # removing the policy re-admit the session.
                next_files[source.state_key] = SessionIngestionFileState(
                    math.floor(entry.updated_at_ms or 0), 0, "", 0, 0, excluded
                )
                continue
            sources.append(source)
        # A complete enumeration proves which owned checkpoints are stale; foreign backfill
        # checkpoints belong to a separate lifecycle.
        if not consistent:
            continue
        for state_key in list(next_files):
            if state_key.startswith(f"{owner}:") and state_key not in known_state_keys:
                del next_files[state_key]
    from functools import cmp_to_key

    from memory_remains.bootstrap._js import locale_compare

    def compare(left: SessionIngestionSource, right: SessionIngestionSource) -> int:
        if left.agent_id != right.agent_id:
            return locale_compare(left.agent_id, right.agent_id)
        return locale_compare(left.session_path, right.session_path)

    # A provider or metadata callback can record a deletion during enumeration.
    blocked = _mark_forgotten_sources(sources, origins, next_files)
    sorted_sources = sorted((s for s in sources if _live_session_key(s) not in blocked), key=cmp_to_key(compare))
    contributors = []
    pending_catalog: list[tuple[SessionIngestionSource, SessionIngestionFileState]] = []
    total_cap = SESSION_INGESTION_MAX_MESSAGES_PER_SWEEP
    remaining = total_cap
    per_file_cap = _session_file_cap(len(sorted_sources))
    for source in sorted_sources:
        if remaining <= 0:
            break
        if not _matches_live_source(source, origins):
            continue
        file_cap = max(1, min(per_file_cap, remaining))
        scan = scan_session_ingestion_source(
            source=source,
            previous=state.files.get(source.state_key),
            seen_messages=next_seen,
            timezone=timezone,
            max_candidates=file_cap,
            classify_day=lambda day: "include" if is_day_within_lookback(day, cutoff) else "skip",
            redact_text=redact_text, runtime_identity=runtime_identity, origins=origins,
            admission_policy=admission_policy,
        )
        if scan.status == "absent":
            next_files.pop(source.state_key, None)
            continue
        if scan.file_state is not None:
            next_files[source.state_key] = scan.file_state
        if scan.status != "scanned":
            continue
        for candidate in scan.candidates:
            batch_by_day.setdefault(candidate.day, []).append(candidate)
        if scan.candidates:
            contributors.append(source)
            if source.catalog is not None:
                assert scan.file_state is not None
                pending_catalog.append((source, scan.file_state))
            next_seen[source.scope] = merge_tracked_message_hashes(
                next_seen.get(source.scope, []), [candidate.hash for candidate in scan.candidates]
            )
            remaining -= len(scan.candidates)
    # The recorder rechecks tombstones after this step. Protect the earlier
    # corpus append too, without holding ledger locks across host callbacks.
    guard = (
        origins.guard_session_publication(s.agent_id for s in contributors)
        if contributors else nullcontext()
    )
    with guard, ExitStack() as reservations:
        blocked = _mark_forgotten_sources(contributors, origins, next_files)
        deferred = _reserve_catalog_sources(reservations, pending_catalog, origins, admission_policy) - blocked
        blocked.update(deferred)
        for source in contributors:
            if _live_session_key(source) in deferred:
                if source.state_key in state.files:
                    next_files[source.state_key] = state.files[source.state_key]
                else:
                    next_files.pop(source.state_key, None)
            if _live_session_key(source) in blocked:
                if source.scope in state.seen_messages:
                    next_seen[source.scope] = state.seen_messages[source.scope]
                else:
                    next_seen.pop(source.scope, None)
        batches = _append_session_corpus_batches(
            Path(workspace_dir),
            {day: [line for line in lines if _live_session_key(line) not in blocked]
             for day, lines in batch_by_day.items()},
        )
    next_state = SessionIngestionState(next_files, trim_tracked_session_scopes(next_seen))
    return SessionIngestionCollection(
        batches, next_state, json.dumps(next_state.to_json()) != json.dumps(state.to_json())
    )


def ingest_session_transcript_signals(
    *,
    config: MemoryConfig,
    agent_ids: Sequence[str] | None,
    corpus_entries: Callable[[str], Iterable[SessionCorpusEntry]],
    lookback_days: float,
    now_ms: int,
    timezone: str | None = None,
    admission_policy: SessionAdmissionPolicy | None = None,
    origins: MemoryEntryOriginLedger | None = None,
    load_session_metadata: MetadataLoader | None = None,
    redact_text: Callable[[str], str] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> SessionIngestionCollection:
    """Record new transcript messages as daily signals when the host supplies a ledger.

    With no ledger, return an empty batch and preserve the current checkpoint for retry.
    """
    from memory_remains.consolidation.promotion import format_memory_dreaming_day

    workspace = Path(config.workspace_dir)
    with memory_workspace_lock(workspace):
        state = read_session_ingestion_state(workspace)
        collected = collect_session_ingestion_batches(
            workspace_dir=workspace,
            agent_ids=agent_ids,
            corpus_entries=corpus_entries,
            lookback_days=lookback_days,
            now_ms=now_ms,
            timezone=timezone,
            state=state,
            admission_policy=admission_policy,
            origins=origins,
            load_session_metadata=load_session_metadata,
            redact_text=redact_text,
            runtime_identity=runtime_identity,
        )
        ingestion_day = format_memory_dreaming_day(now_ms, timezone)
        for batch in collected.batches:
            record_short_term_recalls(
                config=config,
                query=f"__dreaming_sessions__:{batch.day}",
                results=batch.results,
                now_ms=now_ms,
                signal_type="daily",
                dedupe_by_query_per_day=True,
                day_bucket=ingestion_day,
                timezone=timezone,
                origins=origins,
                on_event=on_event,
            )
        if collected.changed:
            write_session_ingestion_state(workspace, collected.next_state)
    return collected


__all__ = [
    "SessionAdmissionPolicy",
    "SessionCorpusEntry",
    "SessionIngestionSource",
    "append_session_corpus_lines",
    "collect_session_ingestion_batches",
    "ingest_session_transcript_signals",
    "normalize_memory_day",
    "read_session_ingestion_state",
    "resolve_admission_policy",
    "scan_session_ingestion_source",
    "session_exclusion_reason",
    "write_session_ingestion_state",
]
