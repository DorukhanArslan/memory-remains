"""Checked session backfill publication and explicit single-batch recovery.

Every inverse operation is planned before mutation. A receipt carries only
ownership proofs and cursor metadata. It never backs up a workspace document.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from memory_remains.atomic_publication import commit_memory_content
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation import store
from memory_remains.consolidation._session_rem import render_session_rem
from memory_remains.consolidation._util import iso_ms
from memory_remains.consolidation.artifacts import DREAMS_FILENAMES, preimage_path, resolve_dreams_path
from memory_remains.consolidation.markers import contains_promotion_marker, extract_promotion_markers
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    read_owned_session_tombstones,
)
from memory_remains.consolidation.recall import _merge_short_term_recalls, normalize_memory_path
from memory_remains.consolidation.session_backfill import (
    SESSION_BACKFILL_QUERY_PREFIX,
    SessionBackfillCandidate,
    _plan_diary_entries,
    coalesce_backfill_claims,
)
from memory_remains.workspace import list_memory_files

_JOURNAL = Path("memory/.dreams/session-backfill")
_PENDING = _JOURNAL / "pending.json"
_START = b"<!-- openclaw:dreaming:diary:start -->"
_END = b"<!-- openclaw:dreaming:diary:end -->"
_MONTHS = "January February March April May June July August September October November December".split()


class SessionBackfillConflict(RuntimeError):
    """The operation cannot be proven safe against current shared state."""

    def __init__(self, message: str, *, batch_id: str | None = None):
        super().__init__(message)
        self.batch_id = batch_id


def _require(condition: bool, message: str = "Backfill ownership conflict") -> None:
    if not condition:
        raise SessionBackfillConflict(message)


def _encode(value: Any) -> bytes:
    # Preserve insertion order in the shared stores. Claim selection can depend
    # on which of two earlier entries was encountered first.
    return (json.dumps(value, indent=2, ensure_ascii=True, allow_nan=False) + "\n").encode()


def _digest(value: Any) -> str:
    payload = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, allow_nan=False).encode()
    return sha256(payload).hexdigest()


def _load(data: bytes) -> dict:
    def checked(pairs):
        values = dict(pairs)
        _require(len(values) == len(pairs), "Ambiguous JSON in shared state")
        return values

    def integer(token: str) -> int:
        _require(token != "-0", "Unsupported number in shared state")
        return int(token)

    def floating(token: str) -> float:
        # The standard encoder rewrites arbitrary host metadata too. Reject
        # non-finite values, lost precision and underflow before a shared write.
        value = float(token)
        _require(
            math.isfinite(value) and Decimal(str(value)).as_tuple() == Decimal(token).as_tuple(),
            "Unsupported number in shared state",
        )
        return value

    raw = json.loads(
        data.decode("utf-8"),
        object_pairs_hook=checked,
        parse_int=integer,
        parse_float=floating,
        parse_constant=floating,
    )
    _require(isinstance(raw, dict), "Unreadable shared state")
    return raw


def _read(root: Path, path: Path) -> bytes | None:
    # Check every component, including absent targets below a symlink.
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        _require(part != ".." and not current.is_symlink(), "Unsafe backfill path")
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    _require(path.is_file() and info.st_nlink == 1, "Expected a private regular file")
    return path.read_bytes()


@dataclass(frozen=True)
class _Change:
    path: Path
    before: bytes | None
    after: bytes | None

    def publish(self, root: Path) -> None:
        def verify() -> None:
            _require(_read(root, self.path) == self.before, "Shared file changed during publication")

        if self.before == self.after:
            return
        verify()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        commit_memory_content(
            self.path,
            content=self.after,
            expected_content=self.before,
            before_publish=verify,
            conflict_message="Shared file changed during backfill",
        )


def load_checkpoint(root: Path) -> tuple[bytes | None, ingestion.SessionIngestionState]:
    data = _read(root, root / ingestion.SESSION_INGESTION_STATE_RELATIVE_PATH)
    if data is None:
        return None, ingestion.SessionIngestionState()
    raw = _load(data)
    state = ingestion.normalize_session_ingestion_state(raw)
    # The tolerant sweep reader can omit malformed rows or trim long histories.
    # A bounded repair must never cause that normalization to reach disk.
    _require(_digest(raw) == _digest(state.to_json()), "Unsupported or ambiguous session checkpoint")
    return data, state


def _store(root: Path, path: Path) -> tuple[bytes | None, dict]:
    data = _read(root, path)
    obj = _load(data) if data is not None else {"version": 1, "entries": {}}
    _require(obj.get("version") == 1 and isinstance(obj.get("entries"), dict), "Unreadable dreaming store")
    _require(all(isinstance(e, dict) for e in obj["entries"].values()), "Unreadable dreaming row")
    return data, obj


def _receipt_path(root: Path, batch_id: str) -> Path:
    if not isinstance(batch_id, str) or not re.fullmatch("[a-f0-9]{32}", batch_id):
        raise ValueError("Invalid session backfill batch ID")
    return root / _JOURNAL / f"{batch_id}.json"


def _receipt(data: bytes) -> dict:
    raw = _load(data)
    checksum = raw.pop("checksum", None)
    _require(raw.get("version") == 1 and checksum == _digest(raw), "Invalid session backfill receipt")
    return raw


class PendingSessionBackfill(SessionBackfillConflict):
    """The workspace journal identifies an interrupted publication."""

    def __init__(self, root: Path, batch_id: str):
        super().__init__(
            f"Interrupted session backfill requires rollback of batch {batch_id}",
            batch_id=batch_id,
        )
        self.root = root


def check_pending(root: Path) -> None:
    data = _read(root, root / _PENDING)
    if data is not None:
        raise PendingSessionBackfill(root, _receipt(data)["id"])


def _diary_insert(existing: bytes, entries: list[dict]) -> tuple[int, bytes, int]:
    blocks = []
    for item in entries:
        day = date.fromisoformat(item["isoDay"])
        label = f"{_MONTHS[day.month - 1]} {day.day}, {day.year}"
        marker = f"<!-- openclaw:dreaming:backfill-entry day={day} source={item['sourcePath']} -->"
        body = "\n".join(item["bodyLines"])
        block = f"---\n\n*{label}*\n\n{marker}\n\n{body}\n".encode()
        if block not in existing:
            blocks.append(block)
    if not blocks:
        return 0, b"", 0
    addition = b"\n".join(blocks)
    _require(_START not in addition and _END not in addition, "Ambiguous diary content")
    if _START not in existing and _END not in existing:
        prefix = b"\n\n" if existing else b""
        return len(existing), prefix + b"# Dream Diary\n\n" + _START + b"\n" + addition + _END + b"\n", len(blocks)
    _require(
        existing.count(_START) == existing.count(_END) == 1 and existing.index(_START) < existing.index(_END),
        "Ambiguous dream diary",
    )
    return existing.index(_END), b"\n" + addition, len(blocks)


def _insert(
    changes: list[_Change],
    proofs: dict,
    path: Path,
    before: bytes | None,
    name: str,
    offset: int,
    body: bytes,
) -> None:
    old = before or b""
    proofs[name] = {
        "offset": offset,
        "length": len(body),
        "hash": _digest(body),
        "before": _digest(before),
        "created": before is None,
    }
    changes.append(_Change(path, before, old[:offset] + body + old[offset:]))


def _lineage(rows: list[MemoryEntryOrigin]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for row in rows:
        grouped.setdefault(row.entry_key, []).append(_digest(asdict(row)))
    return {key: sorted(values) for key, values in grouped.items()}


def _checkpoint_change(
    root: Path,
    before: bytes | None,
    next_state: ingestion.SessionIngestionState,
    receipt: dict,
) -> _Change:
    live, previous = load_checkpoint(root)
    _require(live == before, "Session checkpoint changed during scan")
    old, new = previous.to_json(), next_state.to_json()
    _require(
        len(new["seenMessages"]) <= ingestion.SESSION_INGESTION_MAX_TRACKED_SCOPES
        and all(
            len(group) <= ingestion.SESSION_INGESTION_MAX_TRACKED_MESSAGES_PER_SESSION
            for group in new["seenMessages"].values()
        ),
        "Backfill would evict ingestion history",
    )
    proof = {"created": before is None, "files": {}, "seenMessages": {}}
    for group in ("files", "seenMessages"):
        for key, value in new[group].items():
            prior = old[group].get(key)
            if value == prior:
                continue
            if group == "files" and prior:
                _require(
                    "excludedReason" not in prior and bool(re.fullmatch("[a-f0-9]{40,64}", prior["contentHash"])),
                    "Cannot safely rewind a noncanonical checkpoint",
                )
            proof[group][_digest(key)] = {
                "hash": _digest(value),
                "before": _digest(prior),
                "restore": prior if group == "files" else len(prior or []),
            }
    # A date boundary can pin the line cursor. New message hashes are the
    # durable progress in that case, and are required for every applied batch.
    _require(bool(proof["seenMessages"]), "Backfill did not advance ingestion history")
    receipt["checkpoint"] = proof
    return _Change(root / ingestion.SESSION_INGESTION_STATE_RELATIVE_PATH, before, _encode(new))


def _check_citations(entries: dict, insertions: dict) -> None:
    """Keep a new corpus range independent of other short-term recall entries."""
    limits = {
        f"{ingestion.SESSION_CORPUS_RELATIVE_DIR}/{day}.txt": proof["priorLines"]
        for day, proof in insertions.items()
        if day not in DREAMS_FILENAMES
    }
    for row in entries.values():
        path = row.get("path")
        if not isinstance(path, str):
            continue
        path = Path(normalize_memory_path(path)).as_posix()
        if path in limits:
            start, end = row.get("startLine"), row.get("endLine")
            _require(
                type(start) is type(end) is int and 1 <= start <= end <= limits[path],
                "Another claim refers to this corpus range",
            )


def _diary_lineage(
    ledger: MemoryEntryOriginLedger,
    agent: str,
    existing: bytes,
    rows: list[MemoryEntryOrigin],
) -> list[MemoryEntryOrigin]:
    # Repeated text can carry the same day marker across consecutive batches.
    # Reuse it only if the complete set of owning sessions is identical.
    keys = {row.entry_key for row in rows}
    seen = set(extract_promotion_markers(existing.decode("utf-8", errors="replace"))) & keys
    owners = {(row.entry_key, row.session_id) for row in ledger.list(agent, entry_keys=sorted(keys))}
    checks = {(row.entry_key, row.session_id) for row in rows if row.entry_key in seen}
    _require(owners == checks, "Ambiguous existing diary lineage")
    return [row for row in rows if row.entry_key not in seen]


def _check_retained_markers(root: Path, keys: list[str], *, remaining: dict[Path, bytes | None]) -> None:
    """Protect links from live notes, other diary blocks and consolidation backups."""
    owned = set(keys)
    if not owned:
        return

    def check(text: str) -> None:
        _require(
            not owned.intersection(extract_promotion_markers(text)),
            "A retained promotion marker depends on backfill lineage",
        )

    paths = set(list_memory_files(root)) | {root / name for name in DREAMS_FILENAMES}
    for path in paths:
        data = remaining[path] if path in remaining else _read(root, path)
        if data is not None:
            check(data.decode("utf-8", errors="replace"))
    raw = _read(root, preimage_path(root))
    if raw is None:
        return
    entries = _load(raw).get("entries")
    _require(isinstance(entries, list), "Unreadable consolidation preimages")
    for entry in entries:
        _require(
            isinstance(entry, dict) and isinstance(entry.get("content"), str), "Unreadable consolidation preimage"
        )
        check(entry["content"])


def apply_batch(
    config: MemoryConfig,
    ledger: MemoryEntryOriginLedger,
    root: Path,
    days: list[tuple[str, list[ingestion.SessionIngestionCandidate]]],
    now_ms: int,
    checkpoint: bytes | None,
    state: ingestion.SessionIngestionState,
    *,
    rem: bool = False,
) -> tuple[str | None, int, int]:
    """Preflight the entire batch under the workspace lock and ledger guard."""
    batch_id = uuid4().hex
    agent = config.agent_id
    receipt = {
        "version": 1,
        "id": batch_id,
        "agent": agent,
        "database": _digest(str(ledger.database_path(agent).resolve())),
        "insertions": {},
        "sessions": sorted(
            {_digest(c.session_origin["sessionId"]) for _, rows in days for c in rows if c.session_origin}
        ),
    }
    changes: list[_Change] = []
    _require(
        not any(contains_promotion_marker(c.snippet) for _, group in days for c in group),
        "Transcript contains a reserved promotion marker",
    )
    diary, origins = _plan_diary_entries(
        [
            (
                day,
                [
                    SessionBackfillCandidate(c.day, c.snippet, c.rendered, c.provenance, c.session_origin)
                    for c in group
                ],
            )
            for day, group in days
        ],
        rem_preview=render_session_rem if rem else None,
    )
    path = resolve_dreams_path(root)
    old = _read(root, path)
    origins = _diary_lineage(ledger, agent, old or b"", origins)
    offset, body, written = _diary_insert(old or b"", diary)
    if written:
        _insert(changes, receipt["insertions"], path, old, path.name, offset, body)

    if rem:
        _require(load_checkpoint(root)[0] == checkpoint, "Session checkpoint changed during scan")
        if not written:
            return None, 0, 0
        receipt["mode"] = "rem"
        _publish(root, ledger, receipt, changes, origins)
        return batch_id, 0, written

    cursor = _checkpoint_change(root, checkpoint, state, receipt)
    recall = store.recall_store_path(root)
    before, document = _store(root, recall)
    entries = document["entries"]
    original = set(entries)
    now_iso = iso_ms(now_ms)
    staged = 0
    for day, candidates in days:
        relative = f"{ingestion.SESSION_CORPUS_RELATIVE_DIR}/{day}.txt"
        path = root / relative
        data = _read(root, path)
        prefix = data or b""
        newline = b"\n" if prefix and not prefix.endswith(b"\n") else b""
        text = "".join(f"{candidate.rendered}\n" for candidate in candidates)
        _insert(changes, receipt["insertions"], path, data, day, len(prefix), newline + text.encode())
        first = prefix.count(b"\n") + int(bool(newline))
        receipt["insertions"][day]["priorLines"] = first
        results = ingestion._session_corpus_results(relative, first, candidates)
        hits = coalesce_backfill_claims(results)
        count, rows = _merge_short_term_recalls(
            config=config,
            entries=entries,
            relevant=hits,
            query=f"{SESSION_BACKFILL_QUERY_PREFIX}:{day}",
            now_ms=now_ms,
            now_iso=now_iso,
            today_bucket=day,
            day_bucket=day,
            signal_type="grounded",
            dedupe_by_query_per_day=True,
            track_origins=True,
        )
        _require(all(row.entry_key not in original for row in rows), "Backfill would modify an existing claim")
        staged += count
        origins.extend(rows)
    _require(len(entries) <= store.SHORT_TERM_RECALL_MAX_ENTRIES, "Backfill would evict unrelated recall")
    _check_citations({key: entries[key] for key in original}, receipt["insertions"])
    owned = {key: _digest(entries[key]) for key in entries.keys() - original}
    _, phases = _store(root, store.phase_signal_store_path(root))
    _require(not owned.keys() & phases["entries"].keys(), "Existing phase signals refer to a new claim")
    previous_time = document.get("updatedAt")
    _require(
        previous_time is None
        or (isinstance(previous_time, str) and bool(re.fullmatch(r"[0-9TZ:.+-]{1,40}", previous_time))),
        "Unsupported recall timestamp",
    )
    had_timestamp = "updatedAt" in document
    if owned:
        document["updatedAt"] = now_iso
        changes.append(_Change(recall, before, _encode(document)))
    receipt["recall"] = {
        "entries": owned,
        "hadTimestamp": had_timestamp,
        "created": before is None,
        "before": previous_time,
        "after": _digest(document),
    }
    changes.append(cursor)
    _publish(root, ledger, receipt, changes, origins)
    return batch_id, staged, written


def _publish(
    root: Path,
    ledger: MemoryEntryOriginLedger,
    receipt: dict,
    changes: list[_Change],
    origins: list[MemoryEntryOrigin],
) -> None:
    agent, batch_id = receipt["agent"], receipt["id"]
    unique = {}
    for row in origins:
        unique.setdefault((row.entry_key, row.session_id), row)
    rows = list(unique.values())
    receipt["origins"] = _lineage(rows)
    keys = list(receipt["origins"])
    _require(not ledger.list(agent, entry_keys=keys), "Backfill would share existing lineage")
    _check_retained_markers(root, keys, remaining={})
    complete = _receipt_path(root, batch_id)
    _require(_read(root, complete) is None)
    encoded = _encode({**receipt, "checksum": _digest(receipt)})
    # Reserve recovery instructions before any persistent lineage or user data.
    try:
        _Change(root / _PENDING, None, encoded).publish(root)
        _require(_lineage(ledger.record(agent, rows)) == receipt["origins"])
        for change in changes:
            change.publish(root)
        _Change(complete, None, encoded).publish(root)
        _Change(root / _PENDING, encoded, None).publish(root)
    except Exception:
        # Check the journal while we still hold the lease. A failed write can
        # have reached disk even if publication did not return to the caller.
        check_pending(root)
        if _read(root, complete) == encoded:
            # The final unlink completed. Return this batch's rollback ID even
            # when its acknowledgement was lost.
            return
        raise


def _undo_checkpoint(root: Path, proof: dict, interrupted: bool) -> _Change:
    data, state = load_checkpoint(root)
    doc = state.to_json()
    changed = False
    for group in ("files", "seenMessages"):
        lookup = {_digest(key): key for key in doc[group]}
        for target, evidence in proof[group].items():
            key = lookup.get(target)
            current = doc[group].get(key)
            if interrupted and _digest(current) == evidence["before"]:
                continue
            _require(current is not None and _digest(current) == evidence["hash"], "Session cursor changed")
            if group == "files":
                previous = evidence["restore"]
            else:
                previous = current[: evidence["restore"]] or None
            _require(_digest(previous) == evidence["before"])
            if previous is None:
                del doc[group][key]
            else:
                doc[group][key] = previous
            changed = True
    after = _encode(doc) if changed else data
    if proof["created"] and not doc["files"] and not doc["seenMessages"] and changed:
        after = None
    return _Change(root / ingestion.SESSION_INGESTION_STATE_RELATIVE_PATH, data, after)


def _undo_recall(root: Path, proof: dict, insertions: dict, interrupted: bool) -> _Change:
    path = store.recall_store_path(root)
    data, doc = _store(root, path)
    _, phase = _store(root, store.phase_signal_store_path(root))
    _require(not proof["entries"].keys() & phase["entries"].keys(), "Backfill has acquired phase signals")
    unchanged = _digest(doc) == proof["after"]
    changed = False
    for key, digest in proof["entries"].items():
        if interrupted and key not in doc["entries"]:
            continue
        _require(_digest(doc["entries"].get(key)) == digest, "Backfill claim changed")
        del doc["entries"][key]
        changed = True
    _check_citations(doc["entries"], insertions)
    if not changed:
        return _Change(path, data, data)
    if unchanged and proof["created"]:
        return _Change(path, data, None)
    if unchanged:
        if not proof["hadTimestamp"]:
            doc.pop("updatedAt", None)
        else:
            doc["updatedAt"] = proof["before"]
    return _Change(path, data, _encode(doc))


def _undo_insert(root: Path, name: str, proof: dict, expected: str | None) -> _Change:
    diary = name in DREAMS_FILENAMES
    if diary:
        path = root / name
    else:
        _require(date.fromisoformat(name).isoformat() == name)
        path = root / ingestion.SESSION_CORPUS_RELATIVE_DIR / f"{name}.txt"
    data = _read(root, path)
    if expected is not None and _digest(data) == expected:
        return _Change(path, data, data)
    start, length = proof["offset"], proof["length"]
    end = start + length
    _require(
        data is not None and 0 <= start < end <= len(data) and _digest(data[start:end]) == proof["hash"],
        "Backfill text was edited",
    )
    # Removing lines from the middle of a corpus would renumber later citations.
    _require(diary or end == len(data), "Newer session corpus lines depend on this range")
    remaining = data[:start] + data[end:]
    return _Change(path, data, None if not remaining and proof["created"] else remaining)


def rollback_session_backfill_batch(
    *,
    config: MemoryConfig,
    ledger: MemoryEntryOriginLedger,
    batch_id: str,
) -> bool:
    """Rewind one owned batch. Repeating a completed rollback returns False.

    A pending receipt survives process exit at any publication boundary. Check
    every current target before starting recovery and retain the receipt on any
    conflict. No transcript access or broad cleanup is involved.
    """
    root = Path(config.workspace_dir).resolve()
    agent = config.agent_id
    complete = _receipt_path(root, batch_id)
    if _read(root, root / _PENDING) is None and _read(root, complete) is None:
        return False
    # The optional host-provided index reader may itself access the ledger.
    indexed = ledger.indexed_promotion_keys(agent) or set()
    with store.memory_workspace_lock(root), ledger.guard_session_publication([agent]):
        pending = _read(root, root / _PENDING)
        committed = _read(root, complete)
        if pending is None and committed is None:
            return False
        receipt = _receipt(pending if pending is not None else committed)
        rewind = receipt.pop("rewind", {})
        _require(committed is None or _digest(_receipt(committed)) == _digest(receipt))
        _require(
            receipt["id"] == batch_id
            and receipt["agent"] == agent
            and receipt["database"] == _digest(str(ledger.database_path(agent).resolve())),
            "Batch does not belong to this recovery request",
        )
        _require(not indexed.intersection(receipt["origins"]), "Backfill lineage is indexed")
        forgotten = {_digest(row.session_id) for row in ledger.list_session_tombstones(agent)}
        _require(not forgotten.intersection(receipt["sessions"]), "Session forgotten since backfill")
        interrupted = pending is not None
        insertions = {
            name: _undo_insert(root, name, proof, rewind.get(name, proof["before"]) if interrupted else None)
            for name, proof in receipt["insertions"].items()
        }
        changes = list(insertions.values())
        if receipt.get("mode") == "rem":
            _require(
                len(insertions) == 1 and next(iter(insertions)) in DREAMS_FILENAMES
                and "checkpoint" not in receipt and "recall" not in receipt,
                "Invalid REM receipt",
            )
        else:
            _require("mode" not in receipt, "Unknown backfill receipt mode")
            changes[:0] = [
                _undo_checkpoint(root, receipt["checkpoint"], interrupted),
                _undo_recall(root, receipt["recall"], receipt["insertions"], interrupted),
            ]
        keys = list(receipt["origins"])
        _check_retained_markers(
            root, keys, remaining={change.path: change.after for change in insertions.values()}
        )
        rows = ledger.list(agent, entry_keys=keys)
        session_ids = sorted({row.session_id for row in rows})
        _require(
            not any(read_owned_session_tombstones(ledger.database_path(agent), agent, session_ids)),
            "Session forgotten since backfill",
        )
        _require((interrupted and not rows) or _lineage(rows) == receipt["origins"], "Backfill lineage changed")
        # A user can add unrelated diary text or edit a corpus prefix after
        # apply. Persist the planned surviving bytes' digests before undoing
        # anything so a retry recognizes those edits after an interrupted undo.
        receipt["rewind"] = {name: _digest(change.after) for name, change in insertions.items()}
        encoded = _encode({**receipt, "checksum": _digest(receipt)})
        _Change(root / _PENDING, pending, encoded).publish(root)
        for change in changes:
            change.publish(root)
        if rows:
            _require(ledger.delete(agent, keys) == len(rows))
        _Change(complete, committed, None).publish(root)
        _Change(root / _PENDING, encoded, None).publish(root)
        return True
