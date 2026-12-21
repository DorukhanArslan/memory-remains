"""Preview or commit removal of memory derived from selected sessions.

Session tombstones prevent stale writers from restoring removed evidence.

Forget records the tombstone before purging. Retry completes an interrupted purge.
Only a completed purge with no remaining work can keep unattributed cache rows.
Hosts supply session and archive identities."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass, field
from functools import cmp_to_key
from itertools import chain
from pathlib import Path
from typing import Any

from memory_remains.atomic_publication import (
    MemoryWriteConflictError as MemoryWriteConflictError,
    commit_memory_content as _publish_memory_content,
    hash_memory_content as _hash_memory_content,
)
from memory_remains.bootstrap._js import (
    JS_IU_WORD_CLASS,
    JS_SPACE_CLASS,
    js_iu_keyword_pattern,
    js_json_stringify,
    js_trim,
    js_trim_end,
    js_utf8_encode,
    locale_compare,
    utf16_len,
)
from memory_remains.config import SAFE_AGENT_ID_RE, MemoryConfig
from memory_remains.consolidation._phase_signals import PhaseSignalDocument
from memory_remains.consolidation._preimage_json import read_preimage_document
from memory_remains.consolidation._util import iso_ms, write_json_atomic
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.artifacts import DREAMS_FILENAMES, preimage_path
from memory_remains.consolidation.markers import LINEAGE_MARKER_PREFIXES, PROMOTION_MARKER_PREFIXES
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    normalize_ledger_agent_id,
    read_owned_session_tombstones,
)
from memory_remains.consolidation.recall import (
    build_claim_hash,
    build_daily_claim_entry_key,
    normalize_memory_path,
)
from memory_remains.consolidation.session_ingestion import (
    SESSION_CORPUS_RELATIVE_DIR,
    SessionCorpusEntry,
    SessionIngestionState,
    _matches_corpus_owner,
    live_citation_owner,
    read_session_ingestion_state,
    write_session_ingestion_state,
)
from memory_remains.consolidation.store import (
    memory_workspace_lock,
    phase_signal_store_path,
    read_recall_store,
    read_store_entries,
    recall_store_path,
)
from memory_remains.index import publication as index_publication
from memory_remains.index.source_schema import check_source_schema
from memory_remains.index.identity import (
    INDEX_ARCHIVE_OWNERS_TABLE,
    INDEX_FORGET_PURGES_TABLE,
    INDEX_FORGET_REWRITES_TABLE,
    INDEX_SOURCES_TABLE,
    INDEX_SYNC_TABLE,
)
from memory_remains.session_archive_codec import _read_session_transcript_source
from memory_remains.session_artifacts import (
    is_session_archive_artifact_name,
    parse_usage_counted_session_id_from_file_name,
)
from memory_remains.session_catalog import normalize_session_agent_id
from memory_remains.session_entry import (
    SessionEntry,
    build_session_entry,
    is_cron_run_session_key,
    is_dreaming_narrative_session_store_key,
    js_date_parse,
    parse_jsonl_records,
)
from memory_remains.workspace import list_memory_files

FORGET_MAX_ATTEMPTS = 16

_S = JS_SPACE_CLASS
_NOT_LINE_END = "[^\\n\\r\\u2028\\u2029]"
_PREFIXES = "|".join(re.escape(prefix) for prefix in PROMOTION_MARKER_PREFIXES)
PROMOTION_MARKER = re.compile(rf"^[{_S}]*<!--[{_S}]*(?:{_PREFIXES})([^\n]*?)[{_S}]*-->[{_S}]*\Z")
_LINEAGE_PREFIXES = "|".join(re.escape(prefix) for prefix in LINEAGE_MARKER_PREFIXES)
LINEAGE_MARKER = re.compile(rf"^[{_S}]*<!--[{_S}]*(?:{_LINEAGE_PREFIXES})[^\n]*?-->[{_S}]*\Z")
_CONTINUATION_LINE = re.compile(rf"^[{_S}]+[^{_S}]")
_HEADING = re.compile(r"^ {0,3}(#{1,6})" + rf"(?:[{_S}]|\Z)")
_ROW_INDENT = re.compile(rf"^([{_S}]*)[-*+][{_S}]")
# An empty label still separates sections, but cannot identify a session to forget.
_SESSION_ID_LABEL_RE = re.compile(rf"(?<![{JS_IU_WORD_CLASS}]){js_iu_keyword_pattern('Session ID')}:")
_SESSION_ID_ROW_RE = re.compile(rf"{_SESSION_ID_LABEL_RE.pattern}[{_S}]*([^;{_S}]+)")
_SESSION_REFERENCE = rf"[^{_S}\]#;:/]+"
_SESSION_PATH_RE = re.compile(rf"(?:\[([^/{_S}\]]+)/)?\bsessions/([^{_S}\]#);:]+)", re.ASCII)
# Accept blockquote and emphasis markers at the start of a citation, but keep
# the left boundary outside the markup so URL paths and queries stay excluded.
_BRACKETED_SCOPE_RE = re.compile(
    rf"(?<![^{_S}(\]])>*[*_~]{{0,3}}\[([^:{_S}\[\]]+):([^{_S}\[\]#;:/@]+(?:#L[0-9]+)?)\]"
)
_CLOCK_RE = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9](?:am|pm|z)?", re.ASCII | re.I)
# Skip URL authorities and paths, including protocol-relative links. Leave adjacent
# Markdown citations and relative sessions/<agent>/<id> destinations visible.
_URL_PATH_RE = re.compile(rf"(?<![\w/])//(?:\[[0-9a-fA-F:.]+\])?[^{_S}\[\]<>]+")
_THEMATIC_BREAK = re.compile(r" {0,3}(?:(?:-[ \t]*){3,}|(?:_[ \t]*){3,}|(?:\*[ \t]*){3,})\r?")
_LIST_ITEM = re.compile(r"^([ \t]*)(?:[-*+]|[0-9]{1,9}[.)])(?:[ \t]|\r?\Z)")
_CORPUS_SNIPPET_RE = re.compile(rf"^\[[^\]]+#L[0-9]+\][{_S}]*({_NOT_LINE_END}+)\Z")
_CORPUS_FILE_RE = re.compile(r"\.(?:txt|md)\Z", re.IGNORECASE | re.ASCII)
_CORPUS_REFERENCE = re.compile(
    rf"(?P<path>{re.escape(SESSION_CORPUS_RELATIVE_DIR)}/[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}\.(?:txt|md))"
    r"(?::[0-9]{1,15}-|#L[0-9]{1,15}-L)(?P<end>[0-9]{1,15})(?![0-9])"
)
_CONSOLIDATION_HISTORY_RE = re.compile(
    r"^## Memory Consolidation History\r?$[\s\S]*^ {2}- `[+-] ", re.MULTILINE
)
_SPLIT_LINES = re.compile(r"\r?\n")


# --- selectors and targets -----------------------------------------------------------------


@dataclass(frozen=True)
class SessionInstance:
    """A session the host knows (upstream: a ``SessionTranscriptInstance`` of the SQLite session store)."""

    agent_id: str
    session_id: str
    session_key: str
    created_at: float
    hook_external_content_source: str | None = None
    channel: str | None = None
    account_id: str | None = None
    chat_type: str | None = None
    participants: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class SessionArchive:
    """A retained transcript. Supply its logical agent to resolve an unscoped key."""

    session_id: str
    session_key: str
    created_at: float
    agent_id: str | None = field(default=None, kw_only=True)


def _selected_archive(archive: SessionArchive, owner: str, selectors: set[str]) -> bool:
    """Match the host's archive inventory before expanding keys to opaque session IDs."""
    by_id = archive.session_id in selectors
    if not by_id and archive.session_key not in selectors:
        return False
    if not owner or not js_trim(archive.session_id):
        return False
    if archive.agent_id is not None and normalize_ledger_agent_id(archive.agent_id) != owner:
        return False

    key = js_trim(archive.session_key)
    if not key.lower().startswith("agent:"):
        # A legacy host may supply an already scoped archive inventory with only
        # local keys. Keep direct ID lookup, but never guess a shared store's default.
        return by_id or (archive.agent_id is not None and bool(key))

    # The catalog's path normalizer would collapse distinct ledger owners such
    # as team.ops and team-ops. Compare the raw owner under ledger rules instead.
    agent, _, suffix = key[6:].partition(":")
    return bool(
        key == archive.session_key
        and SAFE_AGENT_ID_RE.fullmatch(agent)
        and normalize_ledger_agent_id(agent) == owner
        and suffix
        and not suffix.startswith(":")
    )


@dataclass(frozen=True)
class MemorySessionTarget:
    """``MemorySessionTarget``: a session selected for forgetting."""

    agent_id: str
    session_id: str
    resolution: str  # "live" | "archived" | "unresolved"
    session_key: str | None = None
    hook_external_content_source: str | None = None
    channel: str | None = None
    account_id: str | None = None
    chat_type: str | None = None
    created_at: float | None = None
    participants: tuple[Mapping[str, Any], ...] = ()


def resolve_memory_session_targets(
    agent_id: str,
    *,
    session_ids: Sequence[str] = (),
    hook_sources: Sequence[str] = (),
    participants: Sequence[str] = (),
    since: str | float | None = None,
    instances: Sequence[SessionInstance] = (),
    archives: Sequence[SessionArchive] = (),
) -> list[MemorySessionTarget]:
    """``resolveMemorySessionTargets``: the selectors resolved against the host's sessions.

    IDs and keys select all matching live and retained sessions for the requested agent.
    A live match wins for the same ID. Only live sessions match hooks or participants.
    An unknown selector becomes an ``unresolved`` target so its tombstone protects the future.
    ``since`` excludes older matches without treating known selectors as unknown.
    """
    wanted_ids = list(dict.fromkeys(session_ids))
    wanted_sources = list(dict.fromkeys(hook_sources))
    wanted_participants = list(dict.fromkeys(participants))
    if not wanted_ids and not wanted_sources and not wanted_participants:
        return []
    since_ms: float | None
    if isinstance(since, str):
        since_ms = js_date_parse(since)
    else:
        since_ms = since
    if since_ms is not None and not math.isfinite(since_ms):
        raise ValueError(f"Invalid memory session date: {since}")
    resolved_selectors: set[str] = set()
    targets: dict[str, MemorySessionTarget] = {}

    def matches_date(created_at: float) -> bool:
        if since_ms is None:
            return True
        # Both comparison directions are false for NaN. Refuse the request
        # before building a deletion plan if a selected date is unknowable.
        if not math.isfinite(created_at):
            raise ValueError("Invalid memory session creation time")
        return created_at >= since_ms

    def compare(left: SessionInstance, right: SessionInstance) -> int:
        if left.created_at != right.created_at:
            return -1 if left.created_at < right.created_at else 1
        return locale_compare(left.session_id, right.session_id)

    owner = normalize_ledger_agent_id(agent_id)
    mine = [i for i in instances if normalize_ledger_agent_id(i.agent_id) == owner]
    for instance in sorted(mine, key=cmp_to_key(compare)):
        identities = list(instance.participants)
        source = instance.hook_external_content_source
        if (
            instance.session_id not in wanted_ids
            and instance.session_key not in wanted_ids
            and not (source and source in wanted_sources)
            and not any(identity.get("id") in wanted_participants for identity in identities)
        ):
            continue
        resolved_selectors.update((instance.session_id, instance.session_key))
        if matches_date(instance.created_at):
            targets[instance.session_id] = MemorySessionTarget(
                agent_id=instance.agent_id,
                session_id=instance.session_id,
                session_key=instance.session_key,
                resolution="live",
                hook_external_content_source=instance.hook_external_content_source,
                channel=instance.channel,
                account_id=instance.account_id,
                chat_type=instance.chat_type,
                created_at=instance.created_at,
                participants=tuple(identities),
            )
    selectors = set(wanted_ids)
    selected = (a for a in archives if _selected_archive(a, owner, selectors))
    for archive in sorted(selected, key=lambda a: (a.created_at, a.session_id)):
        resolved_selectors.update((archive.session_id, archive.session_key))
        if not matches_date(archive.created_at) or archive.session_id in targets:
            continue
        targets[archive.session_id] = MemorySessionTarget(
            agent_id=agent_id,
            session_id=archive.session_id,
            session_key=archive.session_key,
            resolution="archived",
            created_at=archive.created_at,
        )
    for session_id in wanted_ids:
        if session_id not in resolved_selectors:
            targets[session_id] = MemorySessionTarget(
                agent_id=agent_id, session_id=session_id, resolution="unresolved"
            )
    return list(targets.values())


# --- the report ----------------------------------------------------------------------------


@dataclass
class MemoryForgetReport:
    """``MemoryForgetReport`` (``to_json`` uses upstream's field names)."""

    agent_id: str
    dry_run: bool
    session_ids: list[str]
    participant_matches: list[dict[str, Any]]
    session_resolutions: list[dict[str, Any]]
    entry_keys: list[str]
    mixed_lineage_entry_keys: list[str]
    untargetable_entry_keys: list[str]
    curated_writes: list[dict[str, Any]]
    artifacts: dict[str, int]
    refusals: list[str]
    byte_ranges: list[dict[str, Any]] = field(default_factory=list, repr=False)

    def to_json(self, *, include_byte_ranges: bool = False) -> dict[str, Any]:
        """Keep the upstream format unless the caller requests workspace edit locations."""
        report: dict[str, Any] = {
            "agentId": self.agent_id,
            "dryRun": self.dry_run,
            "sessionIds": self.session_ids,
            "participantMatches": self.participant_matches,
            "sessionResolutions": self.session_resolutions,
            "entryKeys": self.entry_keys,
            "mixedLineageEntryKeys": self.mixed_lineage_entry_keys,
            "untargetableEntryKeys": self.untargetable_entry_keys,
            "curatedWrites": self.curated_writes,
            "artifacts": self.artifacts,
            "refusals": self.refusals,
        }
        if include_byte_ranges:
            report["byteRanges"] = self.byte_ranges
        return report


@dataclass
class _RangeRecorder:
    """Project gaps between retained rows onto the bytes of the original document."""

    ranges: list[dict[str, Any]]
    relative_path: str
    backup_index: int | None = None
    line_edits: list[tuple[int, int, str]] = field(default_factory=list)

    def record(
        self,
        lines: list[str],
        retained: list[int],
        replacements: dict[int, str],
        *,
        remove_file: bool = False,
    ) -> None:
        def size(index: int) -> int:
            line = lines[index]
            # Files round-trip malformed bytes. Decoded backups use the same
            # UTF-8 projection as their content hash, including lone surrogates.
            if line.isascii():
                length = len(line)
            elif self.backup_index is None:
                length = len(line.encode("utf-8", errors="surrogateescape"))
            else:
                length = len(js_utf8_encode(line))
            return length + int(index + 1 < len(lines))

        # A whitespace-only corpus remainder is unlinked in its entirety.
        previous = -1
        offset = 0
        for index in chain(() if remove_file else retained, (len(lines),)):
            if index > previous + 1:
                start = offset
                offset += sum(size(i) for i in range(previous + 1, index))
                if offset > start:
                    edit = {
                        "relativePath": self.relative_path,
                        "startByte": start,
                        "endByte": offset,
                        "replacementBytes": len(replacements.get(index, "")),
                    }
                    if self.backup_index is not None:
                        edit["backupIndex"] = self.backup_index
                        self.line_edits.append((previous + 1, index, replacements.get(index, "")))
                    if remove_file:
                        edit["removeFile"] = True
                    self.ranges.append(edit)
            if index < len(lines):
                offset += size(index)
            previous = index


def _utf16_key(value: str) -> bytes:
    return value.encode("utf-16-be", "surrogatepass")


def summarize_participant_matches(
    targets: Sequence[MemorySessionTarget], participants: Sequence[str] | None
) -> list[dict[str, Any]]:
    """``summarizeParticipantMatches``."""
    out = []
    for actor_id in sorted(dict.fromkeys(participants or ()), key=_utf16_key):
        identities: dict[str, Mapping[str, Any]] = {}
        for target in targets:
            for identity in target.participants:
                if identity.get("id") == actor_id:
                    identities.setdefault(js_json_stringify(dict(identity)), identity)
        out.append({"actorId": actor_id, "identities": [dict(i) for i in identities.values()]})
    return out


# --- text helpers --------------------------------------------------------------------------


def _session_reference_id(reference: str) -> str:
    # SQLite citations use the ID, while JSONL ingestion writes the transcript file name.
    return parse_usage_counted_session_id_from_file_name(reference) or reference


def _without_url_paths(value: str) -> str:
    return _URL_PATH_RE.sub(" ", value) if "//" in value else value


def references_session(value: str, agent_id: str, session_ids: Iterable[str]) -> bool:
    """``referencesSession``: does ``value`` name one of the sessions of ``agent_id``?

    A path or scope such as ``sessions/<agent>/<id>[.jsonl[.reset.<stamp>]]`` or ``<agent>:<id>``, or a
    ``Session ID: <id>`` row; archive file names decode with the owner's grammar.
    """
    wanted = session_ids if isinstance(session_ids, (set, frozenset)) else set(session_ids)
    if not wanted:
        return False
    agent = re.escape(agent_id)
    references = re.compile(
        rf"(?:^|[{_S}\[/:])(?:sessions/{agent}/|{agent}:(?!sessions/))({_SESSION_REFERENCE})"
    )
    for match in references.finditer(_without_url_paths(value)):
        if _session_reference_id(match.group(1)) in wanted:
            return True
    return any(match.group(1) in wanted for match in _SESSION_ID_ROW_RE.finditer(value))


def _citation_ids(line: str, agent_id: str) -> Iterator[str | None]:
    """Yield local session IDs and use None for citations outside this agent."""
    for match in _SESSION_ID_ROW_RE.finditer(line):
        yield match.group(1)
    # Foreign scopes need explicit brackets. Bare key:value text and [12:30] are ambiguous.
    if "[" in line and ":" in line:
        for match in _BRACKETED_SCOPE_RE.finditer(line):
            owner, reference = match.groups()
            if owner == agent_id or not SAFE_AGENT_ID_RE.fullmatch(owner):
                continue
            if not _CLOCK_RE.fullmatch(f"{owner}:{reference}"):
                yield None
    if f"{agent_id}:" in line:
        # Match standalone agent:id scopes. A session key (agent:main:dm:alice) or
        # ingestion path (main:sessions/main/id) must not yield a partial scope.
        scope = rf"(?:^|[{_S}\[]){re.escape(agent_id)}:({_SESSION_REFERENCE})(?=[{_S}\]#;]|\Z)"
        for match in re.finditer(scope, line):
            yield _session_reference_id(match.group(1))
    if "sessions/" in line:
        for match in _SESSION_PATH_RE.finditer(_without_url_paths(line)):
            owner, source = match.groups()
            agent, separator, reference = source.partition("/")
            if not owner and not separator and ".jsonl" not in source:
                # An ordinary URL such as /sessions/new has no session namespace.
                continue
            if (owner is not None and owner != agent_id) or agent != agent_id:
                yield None
            else:
                yield _session_reference_id(reference)


def _cites_unselected_session(line: str, agent_id: str, session_ids: set[str]) -> bool:
    """A shared quotation or a link to a target cannot establish exclusive ownership."""
    if any(sid not in session_ids for sid in _citation_ids(line, agent_id)):
        return True
    if "`" not in line or "//" not in line or "sessions/" not in line:
        return False

    # URL masking can swallow a separate code span in `https://example.org`,`sessions/a/b`.
    # Check for another owner across real span boundaries. A raw backtick in a URL
    # must never expose a path that could authorize deleting a session section.
    from markdown_it import MarkdownIt

    after_url = False
    for token in MarkdownIt("commonmark").parseInline(line)[0].children or ():
        if after_url and token.type == "code_inline" and "sessions/" in token.content:
            if any(sid not in session_ids for sid in _citation_ids(token.content, agent_id)):
                return True
        if _URL_PATH_RE.search(token.content):
            after_url = token.type == "code_inline"
    return False


@dataclass
class _MarkdownBoundaries:
    opaque: set[int] = field(default_factory=set)
    indented_code: dict[int, int] = field(default_factory=dict)
    needs_blank_after: set[int] = field(default_factory=set)
    item_ends: dict[int, int] = field(default_factory=dict)
    outer_item_ends: dict[int, int] = field(default_factory=dict)
    setext_levels: dict[int, int] = field(default_factory=dict)


def _markdown_boundaries(content: str) -> _MarkdownBoundaries:
    """Map Markdown blocks to the original lines without rendering or rewriting them."""
    blocks = _MarkdownBoundaries()
    receipt = "<!-- openclaw:session-import:"
    if not any(marker in content for marker in ("~~~", "```", "    ", "\t", receipt)) and not (
        (":" in content or "sessions/" in content)
        and re.search(r"(?m)^[ \t]*(?:[-+*=]|[0-9]{1,9}[.)][ \t])", content)
    ):
        return blocks

    from markdown_it import MarkdownIt

    # Align CommonMark source offsets with split("\n") even in files with a stray CR.
    markdown = content.replace("\r\n", "\n").replace("\r", " ")
    for token in MarkdownIt("commonmark").disable("inline").parse(markdown):
        if not token.map:
            continue
        start, end = token.map
        if token.type in ("fence", "code_block") or receipt in token.content:
            blocks.opaque.update(range(start, end))
            if token.type == "code_block":
                blocks.indented_code[start] = end
        elif token.type == "paragraph_open":
            blocks.needs_blank_after.add(end - 1)
        elif token.type == "html_block":
            # A selected section can lie inside a blank-terminated HTML block.
            # Cutting it short must not let the HTML consume the following code.
            blocks.needs_blank_after.update(range(start, end - 1))
        elif token.type == "list_item_open":
            # For "- 1. ..." the outer item opens first and can absorb later
            # code. Only the innermost item bounds deletion at this line.
            blocks.outer_item_ends.setdefault(start, end)
            blocks.item_ends[start] = end
        elif token.type == "heading_open" and token.markup in ("-", "="):
            blocks.setext_levels[start] = 1 if token.markup == "=" else 2
    return blocks


def _list_item_column(line: str) -> int | None:
    """Measure the marker's column using CommonMark's four-column tab stops."""
    item = _LIST_ITEM.match(line)
    return len(item.group(1).expandtabs(4)) if item else None


def _retain_lines(
    lines: list[str], indices: list[int], replacements: dict[int, str] | None = None
) -> str:
    # split("\n") leaves CR on its line. Keep its LF even when removing an unterminated last row.
    inserted = replacements or {}
    return "".join(
        inserted.get(i, "") + lines[i] + ("\n" if i + 1 < len(lines) else "") for i in indices
    ) + inserted.get(len(lines), "")


_DailyClaims = dict[str, tuple[dict[str, Any], set[str]]]


def _index_corpus_claims(
    entries: list[tuple[str, dict[str, Any]]],
    origins: Iterable[MemoryEntryOrigin],
    cited_through: dict[str, int],
) -> dict[str, _DailyClaims]:
    """Group daily claims by file and snippet, keeping all other positions fixed."""
    owner_ids: dict[str, set[str]] = {}
    for origin in origins:
        if origin.entry_key.startswith("memory:claim:"):
            owner_ids.setdefault(origin.entry_key, set()).add(origin.session_id)
    daily: dict[str, _DailyClaims] = {}
    for key, row in entries:
        path = row.get("path")
        start, end = row.get("startLine"), row.get("endLine")
        if not (isinstance(path, str) and type(start) is type(end) is int and 0 < start <= end):
            continue
        relative = Path(normalize_memory_path(path)).as_posix()
        snippet = row.get("snippet")
        if (
            start == end and key == row.get("key")
            and type(row.get("dailyCount")) is int and row["dailyCount"] > 0
            and isinstance(snippet, str) and len(owner_ids.get(key, ())) == 1
            and key == build_daily_claim_entry_key(build_claim_hash(snippet))
        ):
            daily.setdefault(relative, {})[snippet] = row, owner_ids[key]
        else:
            cited_through[relative] = max(cited_through.get(relative, 0), end)
    return daily


def _plan_corpus_lines(
    lines: list[str],
    retained: list[int],
    through: int,
    daily: _DailyClaims,
    owners: set[str],
) -> tuple[dict[int, str], bool]:
    """Keep fixed source positions while compacting unambiguous live daily records."""
    # Live ingestion uses a content key independent of physical line numbers.
    # Locate it by the exact surviving text and source session. On retry the
    # recall store may already have moved while the corpus still has its old rows.
    if not daily and not through:
        return {}, False
    positions: dict[str, int | None] = {}
    if daily:
        for index in retained:
            match = _CORPUS_SNIPPET_RE.match(js_trim_end(lines[index]))
            if not match:
                continue
            snippet = js_trim(match[1])
            if snippet in daily and any(
                references_session(lines[index][:match.start(1)], owner, daily[snippet][1])
                for owner in owners
            ):
                positions[snippet] = index if snippet not in positions else None
    movable = {}
    for snippet, (row, _) in daily.items():
        index = positions.get(snippet)
        if index is None:
            through = max(through, row["endLine"])
        else:
            movable[index] = row

    replacements = {}
    previous = -1
    inserted = 0
    shifted = False
    for ordinal, index in enumerate(chain(retained, (len(lines),)), 1):
        # Preserve the inclusive end of a retained range even when it was
        # an unterminated tail. The next append must not inherit that range.
        stop = min(index, through)
        if previous + 1 < stop:
            replacements[index] = "".join(
                "\r\n" if lines[i].endswith("\r") else "\n" for i in range(previous + 1, stop)
            )
            inserted += stop - previous - 1
        if index in movable:
            row = movable[index]
            if row["startLine"] != ordinal + inserted:
                row["startLine"] = row["endLine"] = ordinal + inserted
                shifted = True
        previous = index
    return replacements, shifted


def _retain_markdown(
    lines: list[str], retained: list[int], blocks: _MarkdownBoundaries, replacements: dict[int, str]
) -> str:
    """Keep indented code inert when a deletion joins previously separate blocks."""
    if not blocks.indented_code or len(retained) == len(lines):
        return _retain_lines(lines, retained)

    rows: list[str] = []
    candidates: dict[int, tuple[int, int, str, int]] = {}
    for offset, index in enumerate(retained):
        if index in blocks.indented_code:
            # Locate the deletion immediately before this code and its blank lines.
            gap = offset
            while (
                gap
                and retained[gap - 1] == retained[gap] - 1
                and not lines[retained[gap - 1]].strip(" \t\r")
            ):
                gap -= 1
            if gap and retained[gap - 1] < retained[gap] - 1:
                last = retained[gap] - 1
                while last > retained[gap - 1] + 1 and not lines[last].strip(" \t\r"):
                    last -= 1
                blanks = [line + "\n" for line in lines[last + 1 : retained[gap]]]
                ending = "\r\n" if lines[last].endswith("\r") else "\n"
                before = len(rows) - (offset - gap)
                separator = "<!-- -->" + ending + "".join(blanks)
                # Keep the original separator or the removed heading's line ending.
                if gap == offset and retained[gap - 1] in blocks.needs_blank_after:
                    restored = blanks or [ending]
                    rows.extend(restored)
                    # All separators are ASCII. Attribute them to the deletion
                    # immediately before the first retained line after the gap.
                    replacements[retained[gap]] = "".join(restored)
                    separator = "<!-- -->" + (ending if blanks else "")
                if blocks.item_ends:
                    length = blocks.indented_code[index] - index
                    candidates[len(rows)] = (length, before, separator, retained[gap])
        rows.append(lines[index] + ("\n" if index + 1 < len(lines) else ""))

    text = "".join(rows)
    if not candidates:
        return text
    # A list can absorb code even across a blank line. Close it at the deleted
    # section only if the surviving code would actually lose its protection.
    after = _markdown_boundaries(text)
    row = list_end = 0
    while row < len(rows):
        if row in candidates and row < list_end:
            length, before, separator, following = candidates[row]
            if any(i not in after.opaque for i in range(row, row + length)):
                rows[before] = separator + rows[before]
                replacements[following] = separator + replacements.get(following, "")
                # A marker inside the restored example cannot open another list.
                list_end = 0
                row += length
                continue
        list_end = max(list_end, after.outer_item_ends.get(row, 0))
        row += 1
    return "".join(rows)


def _session_block_end(
    lines: list[str],
    index: int,
    blocks: _MarkdownBoundaries,
    *,
    deletion_barriers: set[int] | None = None,
) -> int:
    """Bound both selected sections and the attribution of retained quotations."""
    line = lines[index]
    heading = _HEADING.match(line) if line.startswith("#") else None
    # Only a selected heading owns subsections. Reassess quotation ownership
    # at every new heading, including a nested one.
    attributing = deletion_barriers is None
    section_level = len(heading[1]) if heading and not attributing else None
    row_indent_match = _ROW_INDENT.match(line)
    row_indent = len(row_indent_match.group(1).expandtabs(4)) if row_indent_match else None
    # CommonMark can parse a session label, its body and a horizontal rule
    # as one multiline Setext heading. Keep the plain label's boundaries.
    setext_owner = (
        attributing
        and index in blocks.setext_levels
        and not _SESSION_ID_LABEL_RE.match(line.lstrip())
    )
    plain_block = heading is None and row_indent is None and not setext_owner
    # Siblings can have different indentation. Never cross the item's source range.
    limit = blocks.item_ends.get(index, len(lines))
    # Only an ordered list starting at 1 can interrupt a paragraph in CommonMark.
    # For unparsed numbering, still stop at a peer or an outer list item.
    boundary_column = 0 if index in blocks.item_ends else (_list_item_column(line) or 0)
    end = index + 1
    while end < limit:
        # Deletion stops before code or a separate citation. Inside a retained
        # section, code is inert and inline references do not end attribution.
        if deletion_barriers is not None and end in deletion_barriers:
            break
        if end in blocks.opaque:
            end += 1
            continue
        next_line = lines[end]
        next_heading = _HEADING.match(next_line)
        next_level = len(next_heading[1]) if next_heading else blocks.setext_levels.get(end)
        if next_level is not None and (section_level is None or next_level <= section_level):
            break
        first_non_space = re.search(rf"[^{_S}]", next_line)
        if attributing and index in blocks.item_ends and first_non_space is None:
            # An item can own more than one paragraph inside its source range.
            end += 1
            continue
        if row_indent is not None and (
            not first_non_space
            or len(next_line[: first_non_space.start()].expandtabs(4)) <= row_indent
        ):
            break
        # A label inside a quote or a nested list cannot end the outer owner.
        label = (
            _SESSION_ID_LABEL_RE.match(next_line.lstrip())
            if attributing
            else _SESSION_ID_LABEL_RE.search(next_line)
        )
        if label or LINEAGE_MARKER.match(next_line) or PROMOTION_MARKER.match(next_line):
            break
        # Only unheaded prose ends at an independent Markdown block.
        if plain_block:
            if first_non_space is None or _THEMATIC_BREAK.fullmatch(next_line):
                break
            next_column = _list_item_column(next_line)
            if next_column is not None and next_column <= boundary_column:
                break
        end += 1
    return end


def has_session_context(content: str, index: int) -> bool:
    """Could replacing this top-level row change what a session deletion owns?

    A profile writer has no selected agent. Treat possible agent scopes as
    citations and check enclosing sections even across nested headings.
    """
    def cites_session(line: str) -> bool:
        if _SESSION_ID_LABEL_RE.search(line) or _SESSION_PATH_RE.search(line):
            return True
        return any(
            not _CLOCK_RE.fullmatch(match[1].rstrip(".,!?"))
            for match in re.finditer(rf"(?:^|[{_S}\[/:])([A-Za-z0-9_.-]+:{_SESSION_REFERENCE})", line)
        )

    lines = content.split("\n")
    if cites_session(lines[index]):
        return True
    blocks = _markdown_boundaries(content)
    for start in range(index):
        line = lines[start]
        if start in blocks.opaque or not line.startswith("#") or not _HEADING.match(line):
            continue
        if cites_session(line) and index < _session_block_end(lines, start, blocks, deletion_barriers=set()):
            return True
    return False


def _outside_quotes(line: str, snippets: set[str]) -> str:
    """Keep only text outside the union of all matching quotation spans."""
    # A shorter match can expose a reference inside a longer one. Find spans
    # in the original text so the result is independent of iteration order.
    ends: dict[int, int] = {}
    for snippet in snippets:
        start = line.find(snippet)
        while start >= 0:
            ends[start] = max(ends.get(start, 0), start + len(snippet))
            start = line.find(snippet, start + 1)
    parts: list[str] = []
    cursor = 0
    for start in sorted(ends):
        if cursor < start:
            parts.append(line[cursor:start])
        cursor = max(cursor, ends[start])
    parts.append(line[cursor:])
    return " ".join(parts)


@dataclass
class _QuoteOwner:
    end: int
    selected: bool


@dataclass
class _Scrubbed:
    content: str
    removed_entries: int
    removed_lines: int


def scrub_memory_content(
    *,
    content: str,
    entry_keys: set[str],
    session_ids: set[str],
    corpus_snippets: set[str],
    agent_id: str,
    _ranges: _RangeRecorder | None = None,
) -> _Scrubbed:
    """``scrubMemoryContent``: remove the promoted entries, corpus quotes and session sections."""
    lines = content.split("\n")
    blocks = _markdown_boundaries(content)
    protected = blocks.opaque.union(
        index
        for index, line in enumerate(lines)
        if _cites_unselected_session(line, agent_id, session_ids)
    )
    retained: list[int] = []
    removed_entries = 0
    removed_lines = 0
    owners: list[_QuoteOwner] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        # The nearest explicit owner wins until its block ends. Popping a
        # selected item restores the outer heading for the following sibling.
        while owners and index >= owners[-1].end:
            owners.pop()
        inherited = bool(owners and not owners[-1].selected)
        if index in protected:
            # A session heading, label or list parent can attribute a quotation
            # on a later line. An incidental reference only protects its own line.
            if (
                not inherited
                and index not in blocks.opaque
                and (
                    _HEADING.match(line)
                    or index in blocks.setext_levels
                    or _SESSION_ID_ROW_RE.match(line.lstrip())
                    or _LIST_ITEM.match(line)
                )
            ):
                owners.append(_QuoteOwner(_session_block_end(lines, index, blocks), selected=False))
            retained.append(index)
            index += 1
            continue
        marker_index = index
        if LINEAGE_MARKER.match(line) and index + 1 < len(lines) and index + 1 not in protected:
            marker_index += 1
        marker = PROMOTION_MARKER.match(lines[marker_index])
        marker_key = js_trim(marker.group(1)) if marker else None
        if marker_key and marker_key in entry_keys:
            marker_indent = len(lines[marker_index]) - len(lines[marker_index].lstrip())
            end = marker_index + 1
            while end < len(lines) and end not in protected:
                body = lines[end]
                if PROMOTION_MARKER.match(body) or LINEAGE_MARKER.match(body) or _HEADING.match(body):
                    break
                if len(body) - len(body.lstrip()) < marker_indent:
                    break
                if end > marker_index + 1 and not _CONTINUATION_LINE.match(body):
                    break
                end += 1
            removed_entries += 1
            index = end
            continue
        quoted = any(snippet in line for snippet in corpus_snippets)
        if inherited:
            # A retry may no longer have the corpus row. Keep the owner's
            # prose even when the quoted text mentions a session label.
            item = _LIST_ITEM.match(line)
            context = _outside_quotes(line, corpus_snippets) if quoted else line
            if not (quoted or item) or not any(
                sid in session_ids for sid in _citation_ids(context, agent_id)
            ):
                retained.append(index)
                index += 1
                continue
            # Record the parent before removing a quote on the parent itself.
            if item:
                end = _session_block_end(lines, index, blocks)
                owners.append(_QuoteOwner(end, selected=True))
        if quoted:
            removed_lines += 1
            index += 1
            continue
        # Indented headings end deletion ranges, but can belong to a list item.
        # Only a top-level heading can start a whole section deletion.
        heading = _HEADING.match(line) if line.startswith("#") else None
        if not (heading or _SESSION_ID_LABEL_RE.search(line)) or not references_session(
            line, agent_id, session_ids
        ):
            retained.append(index)
            index += 1
            continue
        index = _session_block_end(lines, index, blocks, deletion_barriers=protected)
        removed_entries += 1
    replacements: dict[int, str] = {}
    rewritten = _retain_markdown(lines, retained, blocks, replacements)
    if _ranges is not None and rewritten != content:
        _ranges.record(lines, retained, replacements)
    return _Scrubbed(rewritten, removed_entries, removed_lines)


def collect_transcript_writes(
    *,
    message: object,
    observed_at: int,
    workspace_dir: str | Path,
    writes: dict[str, dict[str, Any]],
) -> None:
    """``collectTranscriptWrites``: memory files the session's ``write``/``edit``/``apply_patch`` calls touched."""
    if not isinstance(message, Mapping) or message.get("role") != "assistant":
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    workspace = os.path.abspath(workspace_dir)
    for item in content:
        if not isinstance(item, Mapping):
            continue
        if item.get("type") not in ("toolCall", "tool_call", "tool_use") or item.get("name") not in (
            "apply_patch",
            "write",
            "edit",
        ):
            continue
        raw_arguments = item.get("arguments")
        if raw_arguments is None:
            raw_arguments = item.get("input")
        if isinstance(raw_arguments, str):
            try:
                raw_arguments = json.loads(raw_arguments)
            except ValueError:
                raw_arguments = {"input": raw_arguments} if item.get("name") == "apply_patch" else None
        args = raw_arguments if isinstance(raw_arguments, Mapping) else None
        if args is None:
            continue
        candidates: list[Any] = [args.get("path"), args.get("file_path"), args.get("filePath")]
        if item.get("name") == "apply_patch":
            patch = args.get("input") if isinstance(args.get("input"), str) else args.get("patch")
            if isinstance(patch, str):
                for match in re.finditer(
                    r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", patch, re.MULTILINE
                ):
                    candidates.append(match.group(1))
            changes = args.get("changes")
            if isinstance(changes, list):
                for change in changes:
                    if isinstance(change, Mapping):
                        kind = change.get("kind")
                        candidates.append(change.get("path"))
                        candidates.append(kind.get("move_path") if isinstance(kind, Mapping) else None)
            elif isinstance(changes, Mapping):
                candidates.extend(changes.keys())
        cwd = args.get("cwd") if isinstance(args.get("cwd"), str) else workspace
        for candidate in candidates:
            if not isinstance(candidate, str) or not js_trim(candidate):
                continue
            absolute = os.path.normpath(os.path.join(workspace, cwd, candidate))
            relative = os.path.relpath(absolute, workspace)
            if relative == ".." or relative.startswith(".." + os.sep) or os.path.isabs(relative):
                continue
            relative = relative.replace("\\", "/")
            if (
                relative in ("MEMORY.md", "USER.md") or relative.startswith("memory/")
            ) and relative not in writes:
                writes[relative] = {"relativePath": relative, "observedAt": observed_at}


# --- the index -----------------------------------------------------------------------------


@dataclass
class IndexPlan:
    """``ForgetIndexPlan`` over index rows and unattributed embedding-cache state."""

    chunks: list[tuple[str, str, str]] = field(default_factory=list)  # (id, path, source)
    sources: list[tuple[str, str]] = field(default_factory=list)  # (path, source)
    fts_rows: int = 0
    embedding_cache_rows: int = 0
    purge_cache: bool = False


def _index_table_exists(db: Any, table: str) -> bool:
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? COLLATE NOCASE", (table,)
    ).fetchone() is not None


def _purge_receipts(
    ledger: MemoryEntryOriginLedger, agent_id: str, session_ids: set[str], workspace: Path
) -> list[bytes]:
    """Bind each index cleanup to its exact durable marker without copying IDs into a split index."""
    path = ledger.database_path(agent_id).resolve()
    scope = (str(workspace.resolve()), str(path))
    return [
        hashlib.sha256(
            json.dumps([*scope, marker.agent_id, marker.session_id, marker.created_at]).encode()
        ).digest()
        for marker in read_owned_session_tombstones(path, agent_id, list(session_ids))
    ]


def _read_purges(db: Any, receipts: Sequence[bytes]) -> tuple[int, dict[str, str | None], set[str]]:
    """Recover paths even when the only source citation disappeared before a crash."""
    expected: dict[str, str | None] = {}
    removed: set[str] = set()
    if not receipts or not _index_table_exists(db, INDEX_FORGET_PURGES_TABLE):
        return 0, expected, removed
    pending = set()
    completed = 0
    for start in range(0, len(receipts), 500):
        batch = receipts[start : start + 500]
        marks = ",".join("?" * len(batch))
        for (group,) in db.execute(
            f"SELECT pending FROM {INDEX_FORGET_PURGES_TABLE} WHERE receipt IN ({marks})", batch
        ):
            if group is None:
                completed += 1
            else:
                pending.add(group)
    for group in pending:
        (paths,) = db.execute(f"SELECT paths FROM {INDEX_FORGET_REWRITES_TABLE} WHERE id=?", (group,)).fetchone()
        rewrites, deletions = json.loads(paths)
        for path in rewrites:
            # Older receipts recorded only paths. Conflicting groups also
            # lack a single known clean version and require a conservative purge.
            digest = rewrites[path] if isinstance(rewrites, dict) else None
            if expected.setdefault(path, digest) != digest:
                expected[path] = None
        for path in deletions:
            expected[path] = None
        removed.update(deletions)
    return completed, expected, removed


def _record_purges(
    db: Any, receipts: Sequence[bytes], pending_rewrites: tuple[dict[str, str], set[str]] | None,
) -> None:
    # One temporary set of source fingerprints per operation, shared by all selected sessions.
    # The final purge replaces these references with completed receipts atomically.
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {INDEX_FORGET_REWRITES_TABLE} (id INTEGER PRIMARY KEY, paths TEXT NOT NULL)"
    )
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {INDEX_FORGET_PURGES_TABLE} "
        f"(receipt BLOB PRIMARY KEY, pending INTEGER REFERENCES {INDEX_FORGET_REWRITES_TABLE}(id)) WITHOUT ROWID"
    )
    group = None
    if pending_rewrites:
        hashes, removed = pending_rewrites
        paths = json.dumps([hashes, sorted(removed)], sort_keys=True)
        group = db.execute(f"INSERT INTO {INDEX_FORGET_REWRITES_TABLE} (paths) VALUES (?)", (paths,)).lastrowid
    db.executemany(
        f"INSERT INTO {INDEX_FORGET_PURGES_TABLE} (receipt, pending) VALUES (?, ?) "
        "ON CONFLICT(receipt) DO UPDATE SET pending=excluded.pending",
        ((key, group) for key in receipts),
    )
    db.execute(
        f"DELETE FROM {INDEX_FORGET_REWRITES_TABLE} WHERE NOT EXISTS "
        f"(SELECT 1 FROM {INDEX_FORGET_PURGES_TABLE} WHERE pending={INDEX_FORGET_REWRITES_TABLE}.id)"
    )


@contextmanager
def _index_snapshot(store: Any, db: Any | None) -> Iterator[Any]:
    # SQLite does not implicitly start a transaction for successive SELECTs.
    # The final plan already runs inside the purge writer's transaction.
    with (closing(store.connect()) if db is None else nullcontext(db)) as connection:
        if connection.in_transaction:
            yield connection
            return
        connection.execute("BEGIN")
        try:
            yield connection
        finally:
            # Connection.rollback() is a no-op in Python's autocommit mode.
            if connection.in_transaction:
                connection.execute("ROLLBACK")


def _chunk_id_batches(chunks: list[tuple[str, str, str]]) -> Iterator[list[str]]:
    for start in range(0, len(chunks), 500):
        yield [chunk_id for chunk_id, _, _ in chunks[start : start + 500]]


def plan_memory_index(
    store: Any,
    *,
    agent_id: str,
    changed_paths: set[str],
    removed_paths: set[str],
    session_ids: set[str],
    excluded_session_ids: set[str],
    matches_memory: Callable[[str], bool],
    archive_sessions: Mapping[str, str] | None = None,
    exclude_archive: Callable[[str, str], bool] | None = None,
    prior_receipts: Sequence[bytes] = (),
    force_purge: bool = False,
    db: Any | None = None,
) -> IndexPlan:
    """``planMemoryIndex``: indexed sources and cache rows selected for a purge.

    A supplied connection retains its caller-owned transaction and handle, so
    the committed forget can select and remove rows under one writer admission.
    """
    if store is None:
        return IndexPlan()
    catalog_agent = normalize_session_agent_id(agent_id)
    index_agent = getattr(getattr(store, "config", None), "agent_id", None)
    owns_catalog = (
        isinstance(index_agent, str) and normalize_ledger_agent_id(index_agent) == normalize_ledger_agent_id(agent_id)
    )
    # Distinct owners can share a catalog path. Even a literal match for
    # sessions/team-ops/ may belong to a store configured for team.ops.
    catalog_collision = (
        isinstance(index_agent, str) and not owns_catalog and normalize_session_agent_id(index_agent) == catalog_agent
    )

    def matches_archive(path: str, owner: str | None) -> bool:
        if owner in session_ids or owner in excluded_session_ids:
            return True
        return bool(owner and owns_catalog and exclude_archive and exclude_archive(path, owner))

    def matches_index_path(path: str, source: str, archive_owner: str | None) -> bool:
        if source != "sessions" or not session_ids:
            return references_session(path, agent_id, session_ids)
        if catalog_collision:
            return False
        if archive_owner is not None:
            # The committed source owns its archive identity. The live catalog
            # may have changed since publication or since the preview.
            return owns_catalog and matches_archive(path, archive_owner)
        if path.startswith("sessions/"):
            owner, separator, name = path.removeprefix("sessions/").partition("/")
            if not separator:
                # Archives beside the catalog have no agent directory.
                if not owns_catalog:
                    return False
                name = owner
            elif owner != agent_id and not (owns_catalog and owner == catalog_agent):
                return False
            if separator and name.endswith(".jsonl"):
                # Live SQLite IDs are opaque, including slashes and citation delimiters.
                session_id = name.removesuffix(".jsonl")
                return session_id in session_ids or session_id in excluded_session_ids
            if is_session_archive_artifact_name(name):
                session_id = archive_sessions.get(name) if archive_sessions else None
                if session_id is None:
                    session_id = parse_usage_counted_session_id_from_file_name(name)
                return matches_archive(path, session_id)
        return references_session(path, agent_id, session_ids) or references_session(
            path, agent_id, excluded_session_ids
        )

    with _index_snapshot(store, db) as db:
        index_publication.check_fts_ownership(db)
        # A late match selects earlier chunks of the same path, even when another
        # agent already scrubbed the file. Discover those paths before streaming
        # metadata so we never buffer a whole note or fetch session chunk text.
        completed, pending, removed = _read_purges(db, prior_receipts)
        changed = set(changed_paths)
        removed.update(removed_paths)
        has_sources = check_source_schema(db, allow_missing=True)
        # A reader may have already published the cleaned files on reopen.
        # Check each source separately. A matching hash only overrides the
        # pending path, never a new change or a direct match for the target.
        clean: set[tuple[str, str]] = set()
        if pending and has_sources:
            lookup = (
                f"SELECT source FROM {INDEX_SOURCES_TABLE} "
                "WHERE source IN ('memory', 'sessions') AND path=? AND hash=?"
            )
            for path, digest in pending.items():
                if digest:
                    clean.update((source, path) for (source,) in db.execute(lookup, (path, digest)))
        changed.update(
            path
            for path, text in db.execute("SELECT path, text FROM chunks WHERE source = 'memory'")
            if path not in changed and matches_memory(text)
        )
        # Read ownership in the same snapshot as the rows being purged.
        # Legacy and external indexes can still have only path metadata.
        has_owners = _index_table_exists(db, INDEX_ARCHIVE_OWNERS_TABLE)
        chunk_query = (
            f"SELECT c.id, c.path, c.source, a.session_id FROM chunks c "
            f"LEFT JOIN {INDEX_ARCHIVE_OWNERS_TABLE} a USING (source, path) ORDER BY c.rowid"
            if has_owners else "SELECT id, path, source, NULL FROM chunks ORDER BY rowid"
        )
        chunks = [
            (chunk_id, path, source)
            for chunk_id, path, source, archive_owner in db.execute(chunk_query)
            if (
                path in changed
                or (path in pending and (source, path) not in clean)
                or matches_index_path(path, source, archive_owner)
            )
        ]
        removed_session_paths = {path for _id, path, source in chunks if source == "sessions"}
        if has_owners and owns_catalog and session_ids:
            # An empty projection has a published path but no chunks.
            removed_session_paths.update(
                path for path, owner in db.execute(f"SELECT path, session_id FROM {INDEX_ARCHIVE_OWNERS_TABLE}")
                if matches_archive(path, owner)
            )
        sources = [
            (path, source)
            for path, source in db.execute("SELECT path, source FROM paths_fts")
            if path in removed or (source == "sessions" and path in removed_session_paths)
        ]
        fts_rows = 0
        for batch in _chunk_id_batches(chunks):
            fts_rows += db.execute(
                f"SELECT COUNT(*) FROM chunks_fts WHERE id IN ({','.join('?' * len(batch))})", batch
            ).fetchone()[0]
        cache_rows = 0
        # A marker survives an interrupted purge. Only this index's own committed
        # receipts can distinguish a completed repeat from a cache-only retry.
        purge_cache = bool(session_ids) and (
            force_purge or completed != len(session_ids) or bool(chunks or sources or changed_paths or removed_paths)
        )
        if purge_cache and _index_table_exists(db, "memory_embedding_cache"):
            cache_rows = db.execute("SELECT COUNT(*) FROM memory_embedding_cache").fetchone()[0]
    return IndexPlan(chunks, sources, fts_rows, cache_rows, purge_cache)


def purge_memory_index(
    store: Any,
    plan: IndexPlan,
    *,
    replan: Callable[[Any], IndexPlan] | None = None,
    receipts: Sequence[bytes] = (),
    pending_rewrites: tuple[dict[str, str], set[str]] | None = None,
) -> bool:
    """Purge index rows and unattributed cache vectors in one transaction.

    A pending session forget clears the live cache even when its planned count
    is zero: an in-flight provider may have populated it after the plan. Advancing
    the private index generation prevents an older refresh from restoring those
    vectors or publishing chunks prepared before this purge. The forget flow
    replans against this writer's actual rows after admission, because a prior
    publisher may have committed while the forget marker waited for its lock.
    Reported counts then describe that committed purge, not its earlier plan.
    """
    if store is None or (replan is None and not plan.chunks and not plan.sources and not plan.purge_cache):
        return False
    requested_plan = plan
    with closing(store.connect()) as db, db:
        # Own the write lock before clearing derived state and fencing its
        # next publisher. Older external stores need neither private table.
        db.execute("BEGIN IMMEDIATE")
        has_sources = check_source_schema(db, allow_missing=True)
        if replan is not None:
            plan = replan(db)
            has_sources = check_source_schema(db, allow_missing=not has_sources)
        purged = bool(plan.chunks or plan.sources or plan.purge_cache)
        if purged:
            index_publication.check_fts_ownership(db)
            for batch in _chunk_id_batches(plan.chunks):
                marks = ",".join("?" * len(batch))
                db.execute(f"DELETE FROM chunks WHERE id IN ({marks})", batch)
                db.execute(f"DELETE FROM chunks_fts WHERE id IN ({marks})", batch)
            for path, source in plan.sources:
                db.execute("DELETE FROM paths_fts WHERE path = ? AND source = ?", (path, source))
            if has_sources:
                affected = {*plan.sources, *((path, source) for _id, path, source in plan.chunks)}
                for path, source in affected:
                    db.execute(
                        f"DELETE FROM {INDEX_SOURCES_TABLE} WHERE source = ? AND path = ?",
                        (source, path),
                    )
            if plan.purge_cache and _index_table_exists(db, "memory_embedding_cache"):
                db.execute("DELETE FROM memory_embedding_cache")
            if _index_table_exists(db, INDEX_SYNC_TABLE):
                db.execute(
                    f"UPDATE {INDEX_SYNC_TABLE} SET revision = revision + 1, "
                    "needs_rebuild = 1 WHERE id = 1"
                )
            if receipts:
                _record_purges(db, receipts, pending_rewrites)
    if replan is not None:
        requested_plan.chunks = plan.chunks
        requested_plan.sources = plan.sources
        requested_plan.fts_rows = plan.fts_rows
        requested_plan.embedding_cache_rows = plan.embedding_cache_rows
        requested_plan.purge_cache = plan.purge_cache
    return purged


# --- files ---------------------------------------------------------------------------------


def hash_memory_content(content: str) -> str:
    return hashlib.sha256(js_utf8_encode(content)).hexdigest()


def commit_memory_content(path: Path, *, expected_content: str, content: str | None, label: str) -> None:
    """``commitMemoryContent``: replace (or, with ``None``, remove) a file only if it still holds ``expected_content``."""
    expected = expected_content.encode("utf-8", errors="surrogateescape")
    _publish_memory_content(
        path,
        expected_content=expected,
        expected_hash=_hash_memory_content(expected),
        content=content.encode("utf-8", errors="surrogateescape") if content is not None else None,
        temp_prefix=f".{path.name}.forget",
        conflict_message=f"{label} changed before the memory forget rewrite could commit",
    )


def _read_text(path: Path) -> str:
    # Keep invalid bytes distinct during selection and restore them when publishing retained lines.
    return path.read_bytes().decode("utf-8", errors="surrogateescape")


def _indexed_text(text: str) -> str:
    # Ingestion and SQLite count a truncated sequence as one replacement character.
    if not re.search(r"[\udc80-\udcff]", text):
        return text
    return text.encode("utf-8", errors="surrogateescape").decode("utf-8", errors="replace")


@dataclass
class _Rewrite:
    absolute_path: Path
    relative_path: str
    content: str
    remove: bool
    expected_content: str


# --- the flow ------------------------------------------------------------------------------


def _is_memory_session_indexable(
    *, generated_by_dreaming_narrative: bool, generated_by_cron_run: bool, session_kind: str | None,
    session_key: str | None = None, line_provenance: Sequence[Mapping[str, Any]] | None = None
) -> bool:
    """``isMemorySessionIndexable``."""
    if generated_by_dreaming_narrative or generated_by_cron_run or session_kind in ("cron", "heartbeat"):
        return False
    if session_key is not None and (
        is_dreaming_narrative_session_store_key(session_key)
        or is_cron_run_session_key(session_key)
        or session_key.endswith(":heartbeat")
    ):
        return False
    return not (
        line_provenance is not None
        and len(line_provenance) > 0
        and all(line.get("originClass") == "system" for line in line_provenance)
    )


def _selected_lineage_identity(
    origins: Sequence[MemoryEntryOrigin], session_ids: set[str], entry_keys: set[str]
) -> str:
    return json.dumps(
        [[o.entry_key, o.session_id] for o in origins if o.session_id in session_ids or o.entry_key in entry_keys]
    )


def _build_corpus_entry(
    entry: SessionCorpusEntry, on_message: Callable[[object, int], None] | None
) -> SessionEntry | None:
    path = Path(entry.session_file)
    classify_archive = on_message is None and entry.artifact_kind == "archive-artifact"
    if path.name.endswith(".zst") or classify_archive:
        # Only a complete regular file can establish that an unselected
        # archive should leave the index. Never publish a damaged prefix.
        try:
            source = _read_session_transcript_source(path)
            if source is None:
                return None
            raw, mtime_ms, _ = source
            text = raw.decode("utf-8")
        except Exception:
            # As in the corpus reader, unreadable inputs supply no transcript facts.
            return None
    else:
        try:
            info = path.stat()
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            return None
        seconds, nanos = divmod(info.st_mtime_ns, 1_000_000_000)
        mtime_ms = seconds * 1000 + nanos / 1e6
    sqlite = entry.transcript_source == "sqlite"
    return build_session_entry(
        records=parse_jsonl_records(text),
        mtime_ms=mtime_ms,
        session_kind=entry.session_kind or "unknown",
        generated_by_dreaming_narrative=bool(entry.generated_by_dreaming_narrative),
        generated_by_cron_run=bool(entry.generated_by_cron_run),
        reset_recall_cutoff=None if sqlite else {"state": "absent"},
        allow_record_cron_classification=classify_archive,
        on_transcript_message=on_message,
    )


@dataclass
class _Context:
    targets: list[MemorySessionTarget]
    origins: list[MemoryEntryOrigin] | None = None
    selected_entry_keys: set[str] = field(default_factory=set)
    tombstoned: bool = False


def forget_memory_entries(
    *,
    config: MemoryConfig,
    agent_id: str,
    origins: MemoryEntryOriginLedger,
    session_ids: Sequence[str] | None = None,
    hook_sources: Sequence[str] | None = None,
    participants: Sequence[str] | None = None,
    since: str | float | None = None,
    instances: Sequence[SessionInstance] = (),
    archives: Sequence[SessionArchive] = (),
    corpus_entries: Callable[[str], Iterable[SessionCorpusEntry]] | None = None,
    artifact_provenance: MemoryArtifactProvenanceStore | None = None,
    store: Any = None,
    dry_run: bool = False,
    now_ms: int | None = None,
) -> MemoryForgetReport:
    """``forgetMemoryEntries``: purge the selected sessions' memory, tombstone them, report what changed.

    Needs at least one of ``session_ids`` (ids or session keys), ``hook_sources`` and ``participants``
    (``ValueError`` otherwise). ``store`` is the package's index: its chunks and path rows of the
    rewritten files are purged (and, with a ``revision_fence``, the revision moves so a rebuild prepared
    before the forget fails at publication); the caller reindexes afterwards to bring the rewritten files
    back. A completed request preserves the rebuilt index on repeat. A marker alone
    cannot certify cleanup of an index. ``dry_run`` plans and reports without touching anything.

    ``report.byte_ranges`` describes edits to notes, corpus files and decoded backup
    contents. Offsets are zero-based, half-open byte intervals in each original.
    Applying a request builds a new plan from the then-current workspace.
    """
    if not session_ids and not hook_sources and not participants:
        raise ValueError("memory forget requires a session, hook source, or participant selector")
    workspace = Path(config.workspace_dir)
    participants = tuple(participants or ())
    targets = resolve_memory_session_targets(
        agent_id,
        session_ids=session_ids or (),
        hook_sources=hook_sources or (),
        participants=participants or (),
        since=since,
        instances=instances,
        archives=archives,
    )
    context = _Context(targets)

    def run() -> MemoryForgetReport:
        for _attempt in range(FORGET_MAX_ATTEMPTS):
            report = _forget_workspace_memory(
                config=config,
                workspace=workspace,
                agent_id=agent_id,
                ledger=origins,
                participants=participants,
                corpus_entries=corpus_entries,
                artifact_provenance=artifact_provenance,
                store=store,
                dry_run=dry_run,
                now_ms=now_ms if now_ms is not None else int(time.time() * 1000),
                context=context,
            )
            if report is not None:
                return report
        raise RuntimeError("memory forget could not settle: the origin lineage kept changing")

    # Planning, retries, tombstoning and deletion must use the same ledger.
    with origins._dispatch([agent_id]):
        if dry_run:
            return run()
        # Hold the same workspace lock as recall writers through publication.
        with memory_workspace_lock(workspace):
            return run()


def _forget_workspace_memory(
    *,
    config: MemoryConfig,
    workspace: Path,
    agent_id: str,
    ledger: MemoryEntryOriginLedger,
    participants: Sequence[str] | None,
    corpus_entries: Callable[[str], Iterable[SessionCorpusEntry]] | None,
    artifact_provenance: MemoryArtifactProvenanceStore | None,
    store: Any,
    dry_run: bool,
    now_ms: int,
    context: _Context,
) -> MemoryForgetReport | None:
    targets = context.targets
    session_ids = {target.session_id for target in targets}
    all_origins = context.origins if context.origins is not None else ledger.list(agent_id, include_owner_aliases=True)
    for origin in all_origins:
        if origin.session_id in session_ids:
            context.selected_entry_keys.add(origin.entry_key)
    entry_keys = set(context.selected_entry_keys)
    lineage_identity = _selected_lineage_identity(all_origins, session_ids, entry_keys)
    all_origin_keys = {*entry_keys, *(o.entry_key for o in all_origins)}
    mixed_lineage = {
        o.entry_key for o in all_origins if o.entry_key in entry_keys and o.session_id not in session_ids
    }
    untargetable: set[str] = set()
    refusals: list[str] = []
    corpus_dir = workspace / SESSION_CORPUS_RELATIVE_DIR

    byte_ranges: list[dict[str, Any]] = []
    corpus_plans: list[tuple[Path, str, list[int]]] = []
    cited_through: dict[str, int] = {}
    corpus_snippets: set[str] = set()
    indexed_snippets: set[str] = set()
    removed_corpus_lines = 0
    # Retain the original spelling for older citations. New live rows use
    # a normalized alias only when the same database owns both spellings.
    live_owners = {agent_id, live_citation_owner(agent_id, ledger)}
    try:
        corpus_files = sorted(
            entry.name for entry in os.scandir(corpus_dir) if entry.is_file(follow_symlinks=False)
        )
    except (FileNotFoundError, NotADirectoryError):
        corpus_files = []
    for name in corpus_files:
        if not _CORPUS_FILE_RE.search(name):
            continue
        absolute = corpus_dir / name
        content = _read_text(absolute)
        lines = content.split("\n")
        retained: list[int] = []
        for index, line in enumerate(lines):
            if not any(
                references_session(line, owner, session_ids) and not _cites_unselected_session(line, owner, session_ids)
                for owner in live_owners
            ):
                retained.append(index)
                continue
            snippet_match = _CORPUS_SNIPPET_RE.match(js_trim_end(line))
            snippet = js_trim(snippet_match.group(1)) if snippet_match else ""
            indexed = _indexed_text(snippet)
            # Ingestion only admits snippets of at least 12 characters; shorter malformed corpus rows
            # must never trigger broad substring deletion.
            if utf16_len(indexed) >= 12:
                corpus_snippets.add(snippet)
                indexed_snippets.add(indexed)
        if len(retained) != len(lines):
            removed_corpus_lines += len(lines) - len(retained)
            corpus_plans.append((absolute, content, retained))

    def scrub(
        content: str, *, indexed: bool = False, ranges: _RangeRecorder | None = None
    ) -> _Scrubbed:
        result = scrub_memory_content(
            content=content,
            entry_keys=entry_keys,
            session_ids=session_ids,
            corpus_snippets=indexed_snippets if indexed else corpus_snippets,
            agent_id=agent_id,
            _ranges=ranges,
        )
        # Published reports and backups can outlive the bounded recall store.
        if corpus_plans and not indexed:
            for match in _CORPUS_REFERENCE.finditer(result.content):
                path = match["path"]
                cited_through[path] = max(cited_through.get(path, 0), int(match["end"]))
        return result

    memory_rewrites: list[_Rewrite] = []
    removed_memory_entries = 0
    removed_memory_lines = 0
    memory_files = list(list_memory_files(workspace))
    seen_paths = {os.path.realpath(p) for p in memory_files}
    for name in DREAMS_FILENAMES:
        candidate = workspace / name
        if candidate.is_file() and not candidate.is_symlink() and os.path.realpath(candidate) not in seen_paths:
            seen_paths.add(os.path.realpath(candidate))
            memory_files.append(candidate)
    for absolute in memory_files:
        # Corpus evidence must survive until every dependent artifact is clean.
        if absolute.parent == corpus_dir:
            continue
        content = _read_text(absolute)
        for line in _SPLIT_LINES.split(content):
            marker = PROMOTION_MARKER.match(line)
            key = js_trim(marker.group(1)) if marker else None
            if key and key not in all_origin_keys:
                untargetable.add(key)
        relative = absolute.relative_to(workspace).as_posix()
        scrubbed = scrub(content, ranges=_RangeRecorder(byte_ranges, relative))
        if _CONSOLIDATION_HISTORY_RE.search(scrubbed.content):
            refusals.append(
                f"Cannot trace historical consolidation highlights in {relative}; "
                "review them manually."
            )
        if scrubbed.content != content:
            memory_rewrites.append(_Rewrite(absolute, relative, scrubbed.content, False, content))
            removed_memory_entries += scrubbed.removed_entries
            removed_memory_lines += scrubbed.removed_lines

    now_iso = iso_ms(now_ms)
    recall_path = recall_store_path(workspace)
    # On an interrupted corpus rewrite a retry can update just the coordinates.
    # Keep the original document metadata when making that in-place adjustment.
    recall_store = (
        read_store_entries(recall_path, "recall")
        if corpus_plans
        else read_recall_store(recall_path, now_ms, for_update=True)
    )
    short_term_entries = [(key, value) for key, value in recall_store["entries"].items() if isinstance(value, dict)]
    phase_signals = PhaseSignalDocument.read(phase_signal_store_path(workspace))
    ingestion_state = read_session_ingestion_state(workspace)
    provenance_records = (
        artifact_provenance.list(workspace, require_valid=True) if artifact_provenance is not None else []
    )
    session_keys = {target.session_key for target in targets}
    curated_writes: dict[str, dict[str, Any]] = {}
    for relative_path, record in provenance_records:
        if (
            record.session_id in session_ids
            if record.session_id
            else bool(record.session_key and record.session_key in session_keys)
        ):
            curated_writes[relative_path] = {"relativePath": relative_path, "observedAt": record.observed_at}

    def reference_text(value: dict[str, Any]) -> str:
        return f"{value.get('path')}\n{value.get('snippet')}"

    retained_short_term = []
    removed_short_term_keys: set[str] = set()
    for key, value in short_term_entries:
        if (
            key not in entry_keys
            and value.get("key") not in entry_keys
            and not references_session(reference_text(value), agent_id, session_ids)
        ):
            retained_short_term.append((key, value))
        else:
            removed_short_term_keys.add(key)
            if isinstance(value.get("key"), str):
                removed_short_term_keys.add(value["key"])
    # Aged and aliased rows still contribute to canonical ranking. Forget targets
    # the logical key without applying the standalone writer's expiry policy.
    removed_phase_signal_slots = phase_signals.matching_slots(entry_keys | removed_short_term_keys)
    # Seen-message scopes store exact IDs, including literal ".jsonl" or
    # archive-like endings. Only rendered paths use the filename grammar.
    selected_scopes = {f"{owner}:{session}" for owner in live_owners for session in session_ids}
    selected_scopes.update(f"{owner}:sessions/{owner}/{session}" for owner in live_owners for session in session_ids)
    scope_prefixes = tuple(f"{owner}:" for owner in live_owners)

    def selected_scope(scope: str) -> bool:
        if scope.startswith(scope_prefixes):
            return scope in selected_scopes
        return references_session(scope, agent_id, session_ids)

    retained_seen = {
        scope: hashes for scope, hashes in ingestion_state.seen_messages.items() if not selected_scope(scope)
    }
    removed_seen_scopes = len(ingestion_state.seen_messages) - len(retained_seen)
    retained_file_states = {
        key: value
        for key, value in ingestion_state.files.items()
        if not any(references_session(key, owner, session_ids) for owner in live_owners)
    }
    rewritten_backups = 0
    backup_document = read_preimage_document(preimage_path(workspace))
    backups = backup_document.entries if backup_document else []
    backup_edits: dict[int, list[tuple[int, int, str]]] = {}
    next_backups = list(backups)
    backup_path = preimage_path(workspace).relative_to(workspace).as_posix()
    # read_memory_preimages exposes only object rows. Keep its public indices
    # stable while replacing selected strings in their original array slots.
    backup_index = -1
    for slot, backup in enumerate(backups):
        if not isinstance(backup, dict):
            continue
        backup_index += 1
        content = backup.get("content")
        if not isinstance(content, str):
            continue
        recorder = _RangeRecorder(byte_ranges, backup_path, backup_index)
        scrubbed = scrub(content, ranges=recorder)
        if scrubbed.content == content:
            continue
        rewritten_backups += 1
        next_backups[slot] = {
            **backup, "content": scrubbed.content, "contentHash": hash_memory_content(scrubbed.content)
        }
        backup_edits[slot] = recorder.line_edits

    corpus_rewrites: list[_Rewrite] = []
    moved_claims = False
    if corpus_plans:
        daily = _index_corpus_claims(retained_short_term, all_origins, cited_through)
        corpus_ranges = []
        for absolute, content, retained in corpus_plans:
            relative = absolute.relative_to(workspace).as_posix()
            lines = content.split("\n")
            separators, shifted = _plan_corpus_lines(
                lines, retained, cited_through.get(relative, 0), daily.get(relative, {}), live_owners,
            )
            moved_claims |= shifted
            rewritten = _retain_lines(lines, retained, separators)
            remove = not js_trim(rewritten)
            _RangeRecorder(corpus_ranges, relative).record(
                lines, retained, {} if remove else separators, remove_file=remove
            )
            corpus_rewrites.append(_Rewrite(absolute, relative, rewritten, remove, content))
        byte_ranges[:0] = corpus_ranges

    excluded_session_ids: set[str] = set()
    unknown_archives: dict[tuple[str, str], SessionCorpusEntry | None] = {}
    for entry in corpus_entries(agent_id) if corpus_entries is not None else ():
        selected = entry.session_id in session_ids
        indexable = _is_memory_session_indexable(
            generated_by_dreaming_narrative=entry.generated_by_dreaming_narrative,
            generated_by_cron_run=entry.generated_by_cron_run,
            session_kind=entry.session_kind,
        )
        # A host may return exports from several agents. A matching session
        # ID alone cannot authorize a session-wide exclusion or a write observation.
        if (selected or not indexable) and not _matches_corpus_owner(entry, agent_id, ledger):
            continue
        if not indexable:
            excluded_session_ids.add(entry.session_id)
            if not selected:
                continue
        name = Path(entry.session_file).name
        if not selected:
            # The host can supply many unrelated archives. Defer classification
            # until an indexed session source actually names this file and owner.
            if (
                store is not None and session_ids and entry.artifact_kind == "archive-artifact"
                and entry.transcript_source == "file" and entry.session_kind in (None, "", "unknown")
                and is_session_archive_artifact_name(name) and parse_usage_counted_session_id_from_file_name(name)
            ):
                key = name, entry.session_id
                if unknown_archives.setdefault(key, entry) != entry:
                    unknown_archives[key] = None  # A basename alone cannot disambiguate two exports.
            continue
        if name.endswith(".zst") and (
            entry.artifact_kind != "archive-artifact"
            or entry.transcript_source != "file"
            or not parse_usage_counted_session_id_from_file_name(name)
        ):
            continue
        _build_corpus_entry(
            entry,
            lambda message, observed_at: collect_transcript_writes(
                message=message, observed_at=observed_at, workspace_dir=workspace, writes=curated_writes,
            ),
        )

    changed_paths = {rewrite.relative_path for rewrite in [*memory_rewrites, *corpus_rewrites]}
    catalog = getattr(store, "session_catalog", None)
    archive_sessions = (
        catalog.archive_session_ids()
        if catalog is not None and catalog.agent_id == normalize_session_agent_id(agent_id) and session_ids
        else None
    )
    ingestion_changed = removed_seen_scopes > 0 or len(retained_file_states) != len(ingestion_state.files)
    pending_cleanup = bool(
        changed_paths or entry_keys or removed_phase_signal_slots or removed_short_term_keys
        or ingestion_changed or rewritten_backups
    )
    removed_paths = {rewrite.relative_path for rewrite in corpus_rewrites if rewrite.remove}
    receipts = _purge_receipts(ledger, agent_id, session_ids, workspace) if store is not None and session_ids else []

    def current_index_plan(db: Any | None = None, *, after_rewrite: bool = False) -> IndexPlan:
        # Scope the result to this plan. The actual purge can see a different
        # published owner, a replaced archive or a newly published source.
        classified: dict[tuple[str, str], bool] = {}

        def exclude_archive(path: str, owner: str) -> bool:
            name = path.rsplit("/", 1)[-1]
            key = name, owner
            entry = unknown_archives.get(key)
            if entry is None or path not in (
                f"sessions/{name}", f"sessions/{agent_id}/{name}",
                f"sessions/{normalize_session_agent_id(agent_id)}/{name}",
            ):
                return False
            if key not in classified:
                parsed = _build_corpus_entry(entry, None) if _matches_corpus_owner(entry, agent_id, ledger) else None
                classified[key] = parsed is not None and not _is_memory_session_indexable(
                    generated_by_dreaming_narrative=parsed.generated_by_dreaming_narrative,
                    generated_by_cron_run=parsed.generated_by_cron_run,
                    session_kind=parsed.session_kind,
                    line_provenance=parsed.line_provenance,
                )
            return classified[key]

        return plan_memory_index(
            store,
            agent_id=agent_id,
            changed_paths=set() if after_rewrite and receipts else changed_paths,
            removed_paths=removed_paths,
            session_ids=session_ids,
            excluded_session_ids=excluded_session_ids,
            archive_sessions=archive_sessions,
            exclude_archive=exclude_archive if unknown_archives else None,
            prior_receipts=receipts,
            force_purge=pending_cleanup,
            matches_memory=lambda content: scrub(content, indexed=True).content != content,
            db=db,
        )

    index_plan = current_index_plan()
    report = MemoryForgetReport(
        agent_id=agent_id,
        dry_run=dry_run,
        session_ids=sorted(session_ids, key=_utf16_key),
        participant_matches=summarize_participant_matches(targets, participants),
        session_resolutions=sorted(
            (
                {"sessionId": t.session_id, "sessionKey": t.session_key, "source": t.resolution}
                if t.session_key
                else {"sessionId": t.session_id, "source": t.resolution}
                for t in targets
            ),
            key=cmp_to_key(lambda a, b: locale_compare(a["sessionId"], b["sessionId"])),
        ),
        entry_keys=sorted(entry_keys, key=_utf16_key),
        mixed_lineage_entry_keys=sorted(mixed_lineage, key=_utf16_key),
        untargetable_entry_keys=sorted(untargetable, key=_utf16_key),
        curated_writes=sorted(
            curated_writes.values(), key=cmp_to_key(lambda a, b: locale_compare(a["relativePath"], b["relativePath"]))
        ),
        artifacts={
            "memoryFiles": len(memory_rewrites),
            "memoryEntries": removed_memory_entries,
            "memoryLines": removed_memory_lines,
            "sessionCorpusFiles": len(corpus_rewrites),
            "sessionCorpusLines": removed_corpus_lines,
            "indexChunks": len(index_plan.chunks),
            "indexSources": len(index_plan.sources),
            "ftsRows": index_plan.fts_rows,
            "vectorRows": 0,
            "embeddingCacheRows": index_plan.embedding_cache_rows,
            "shortTermEntries": len(short_term_entries) - len(retained_short_term),
            "seenHashScopes": removed_seen_scopes,
            "backups": rewritten_backups,
            "originRows": sum(1 for o in all_origins if o.entry_key in entry_keys),
        },
        refusals=refusals,
        byte_ranges=byte_ranges,
    )
    if dry_run or not session_ids:
        return report

    fence_existing = pending_cleanup or index_plan.purge_cache
    # Release the preview rows before rebuilding the plan under the writer lock.
    del index_plan

    def lineage_is_current(current: list[MemoryEntryOrigin]) -> bool:
        if _selected_lineage_identity(current, session_ids, entry_keys) == lineage_identity:
            return True
        # Keep observed selected keys even if another workspace later removes their rows.
        context.origins = current
        for origin in current:
            if origin.session_id in session_ids:
                context.selected_entry_keys.add(origin.entry_key)
        return False

    if not context.tombstoned:
        marked = ledger.record_session_tombstones_if_lineage_current(
            agent_id, list(session_ids), is_current=lineage_is_current, fence_existing=fence_existing
        )
        if not marked:
            return None
        context.tombstoned = True
    # The marker has committed: a purge failure leaves it durable for the retry.
    if not lineage_is_current(ledger.list(agent_id, include_owner_aliases=True)):
        return None
    # Only a marker present in both snapshots can authorize a no-op. Preserve
    # any work observed before a concurrent publication changed the rows.
    committed_receipts = _purge_receipts(ledger, agent_id, session_ids, workspace) if store is not None else []
    pending_cleanup = fence_existing or set(receipts) != set(committed_receipts)
    receipts = committed_receipts

    def purge_index(*, after_rewrite: bool = False) -> IndexPlan:
        plan = IndexPlan()
        pending = None
        if changed_paths and receipts and not after_rewrite:
            # Match the indexer's replacement decoding, including truncated UTF-8.
            hashes = {
                rewrite.relative_path: hash_memory_content(_indexed_text(rewrite.content))
                for rewrite in [*memory_rewrites, *corpus_rewrites]
                if not rewrite.remove
            }
            pending = (hashes, removed_paths)
        purge_memory_index(
            store, plan, replan=lambda db: current_index_plan(db, after_rewrite=after_rewrite),
            receipts=receipts, pending_rewrites=pending,
        )
        if plan.chunks or plan.sources:
            fence = getattr(store, "revision_fence", None)
            if fence is not None:
                # The chunk and source deletes bump the revision upstream (table triggers).
                fence.bump()
        return plan

    committed = purge_index()
    report.artifacts.update(
        indexChunks=len(committed.chunks), indexSources=len(committed.sources),
        ftsRows=committed.fts_rows, embeddingCacheRows=committed.embedding_cache_rows,
    )
    del committed
    if removed_phase_signal_slots:
        # Phase signals derive from recall rows: remove them first so a later failure leaves the
        # authoritative recall evidence for a retry.
        for slot in removed_phase_signal_slots:
            del phase_signals.entries[slot]
        phase_signals.publish(now_iso)
    if len(retained_short_term) != len(short_term_entries):
        # Keep unrelated entries in their original slots.
        retained_keys = {key for key, _ in retained_short_term}
        for key, _ in short_term_entries:
            if key not in retained_keys:
                del recall_store["entries"][key]
    if removed_short_term_keys or moved_claims:
        write_json_atomic(recall_path, recall_store)
    if ingestion_changed:
        write_session_ingestion_state(workspace, SessionIngestionState(retained_file_states, retained_seen))
    if backup_edits and backup_document is not None:
        write_json_atomic(
            preimage_path(workspace),
            backup_document.scrubbed(next_backups, backup_edits),
            expected_hash=backup_document.digest,
        )
    for rewrite in [*memory_rewrites, *corpus_rewrites]:
        commit_memory_content(
            rewrite.absolute_path,
            expected_content=rewrite.expected_content,
            content=None if rewrite.remove else rewrite.content,
            label=rewrite.absolute_path.name,
        )
    if changed_paths and store is not None:
        # A publisher can start after the first purge and still read the old
        # files. Fence those in-flight batches, but keep a publication that
        # already matches the clean source fingerprints in the pending group.
        late = purge_index(after_rewrite=True)
        report.artifacts["indexChunks"] += len(late.chunks)
        report.artifacts["indexSources"] += len(late.sources)
        report.artifacts["ftsRows"] += late.fts_rows
        report.artifacts["embeddingCacheRows"] += late.embedding_cache_rows
    ledger.delete(agent_id, list(entry_keys), include_owner_aliases=True)
    return report
