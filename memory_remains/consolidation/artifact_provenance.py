"""Record the writer and trust level for each workspace memory file."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

ArtifactOriginClass = Literal["agent", "untrusted"]

MEMORY_ARTIFACT_PROVENANCE_MAX_ENTRIES = 50_000

_USER_FILE_RE = re.compile(r"users/[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}/USER\.md")
_HASH_RE = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class MemoryArtifactProvenance:
    """``MemoryArtifactProvenance``: the trust record of one file."""

    file_hash: str
    origin_class: ArtifactOriginClass
    observed_at: int
    session_id: str | None = None
    session_key: str | None = None


class MemoryArtifactProvenanceFullError(Exception):
    """The store is at its entry limit and refuses a new file (``overflowPolicy: "reject-new"``)."""


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def normalize_workspace_key(workspace_dir: str | Path) -> str:
    """``normalizeWorkspaceKey``: the physical workspace path, so symlink aliases share records."""
    resolved = os.path.abspath(workspace_dir)
    try:
        canonical = os.path.realpath(resolved, strict=True)
    except FileNotFoundError:
        canonical = resolved
    normalized = canonical.replace("\\", "/")
    return normalized.lower() if sys.platform == "win32" else normalized


def _provenance_relative_path(relative_path: str) -> str | None:
    """Keep the SDK's existing write quarantine and Forget reporting scope."""
    artifact = normalize_memory_artifact_relative_path(relative_path)
    if artifact is None and relative_path.endswith("\n"):
        # Python's old $ anchor also tracked a single terminal LF. Preserve
        # that distinct ledger key, including the LF, across writes and reads.
        normalized = relative_path.replace("\\", "/")
        if _USER_FILE_RE.fullmatch(normalized[:-1]):
            return normalized
    return artifact


def normalize_memory_artifact_relative_path(relative_path: str) -> str | None:
    """Return the canonical artifact name for an exact path accepted by OpenClaw."""
    normalized = relative_path.replace("\\", "/")
    if not normalized or normalized.startswith("/") or ".." in normalized.split("/"):
        return None
    if normalized in ("MEMORY.md", "memory.md", "USER.md") or _USER_FILE_RE.fullmatch(normalized):
        return normalized
    if not normalized.startswith("memory/") or not normalized.endswith(".md"):
        return None
    if normalized.startswith(("memory/dreaming/", "memory/.dreams/")):
        return None
    return normalized


def _reject_non_json_number(token: str) -> None:
    raise ValueError("Non-JSON numeric constant.")


def _decode_text(raw: bytes) -> str:
    # SQLite can contain invalid UTF-8 in a TEXT value. Keep the bytes out of
    # diagnostics, including callers that log a bootstrap failure.
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Invalid memory artifact provenance.") from None


def _observation_time(value: object) -> int | None:
    # JSON.parse treats integral decimals as numbers including -0.0.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if type(value) is int and abs(value) <= 2**53 - 1 else None


def _valid_session(session_id: object, session_key: object) -> bool:
    return all(part is None or isinstance(part, str) for part in (session_id, session_key))


def _has_provenance_table(db: sqlite3.Connection) -> bool:
    row = db.execute(
        "SELECT type FROM sqlite_schema WHERE type IN ('table','view') "
        "AND name='memory_artifact_provenance' COLLATE NOCASE"
    ).fetchone()
    if row is None:
        return False
    if row[0] != "table":
        raise ValueError("Invalid memory artifact provenance.")
    return True


class MemoryArtifactProvenanceStore:
    """The trust records of every workspace of a host, in one SQLite file."""

    def __init__(
        self, path: str | Path, *, max_entries: int = MEMORY_ARTIFACT_PROVENANCE_MAX_ENTRIES
    ) -> None:
        self.path = Path(path)
        self.max_entries = max_entries

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        db.text_factory = _decode_text
        try:
            if not _has_provenance_table(db):
                db.execute(
                    "CREATE TABLE IF NOT EXISTS memory_artifact_provenance "
                    "(store_key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL) STRICT"
                )
            return db
        except BaseException:
            db.close()
            raise

    @contextmanager
    def _existing(self, *, write: bool = False) -> Iterator[sqlite3.Connection | None]:
        """Validation and cleanup never create a missing database or table."""
        try:
            self.path.stat()
        except FileNotFoundError:
            yield None
            return
        uri = self.path.absolute().as_uri() + ("?mode=rw" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=30)) as db:
            db.text_factory = _decode_text
            yield db if _has_provenance_table(db) else None

    @staticmethod
    def _address(workspace_dir: str | Path, relative_path: str) -> tuple[str, str, str] | None:
        relative = _provenance_relative_path(relative_path)
        if relative is None:
            return None
        workspace_key = _sha256(normalize_workspace_key(workspace_dir))
        return workspace_key, relative, f"{workspace_key}:{_sha256(relative)}"

    @staticmethod
    def _stored(
        raw: str,
        workspace_key: str,
        relative: str | None = None,
        *,
        store_key: str | None = None,
        require_valid: bool = True,
    ) -> dict[str, Any] | None:
        """Read a selected value. Only a missing row is absent for trust decisions."""
        try:
            if not isinstance(raw, str):
                raise ValueError("Invalid memory artifact provenance.")
            value = json.loads(raw, parse_constant=_reject_non_json_number)
        except (ValueError, RecursionError):
            # Legacy point reads are permissive. Listing corrupt JSON must
            # surface the storage failure even outside a trust decision.
            if require_valid or store_key is not None:
                raise ValueError("Invalid memory artifact provenance.") from None
            return None
        if isinstance(value, dict):
            if store_key is not None:
                # A list obtains the address from the record itself. Check
                # its physical key and preserve legacy profile spellings.
                path = value.get("relativePath")
                if (isinstance(path, str) and _provenance_relative_path(path) == path
                        and store_key == f"{workspace_key}:{_sha256(path)}"):
                    relative = path
            time = _observation_time(value.get("observedAt"))
            if (
                relative is not None
                and value.get("version") == 1 and not isinstance(value.get("version"), bool)
                and value.get("workspaceKey") == workspace_key
                and value.get("relativePath") == relative
                and isinstance(value.get("fileHash"), str) and _HASH_RE.fullmatch(value["fileHash"])
                and value.get("originClass") in ("agent", "untrusted")
                and time is not None
                and isinstance(value.get("reservationId"), str) and value["reservationId"]
                and _valid_session(value.get("sessionId"), value.get("sessionKey"))
            ):
                value["observedAt"] = time
                return value
        if require_valid:
            raise ValueError("Invalid memory artifact provenance.")
        return None

    @staticmethod
    def _public(stored: dict[str, Any]) -> MemoryArtifactProvenance:
        return MemoryArtifactProvenance(
            file_hash=stored["fileHash"],
            origin_class=stored["originClass"],
            observed_at=stored["observedAt"],
            session_id=stored.get("sessionId") or None,
            session_key=stored.get("sessionKey") or None,
        )

    def record_write(
        self,
        *,
        workspace_dir: str | Path,
        relative_path: str,
        content_before: str,
        content_after: str,
        origin_class: ArtifactOriginClass,
        observed_at: int,
        session_id: str | None = None,
        session_key: str | None = None,
    ) -> Callable[[], None] | None:
        """``recordMemoryArtifactWriteProvenance``: record a write, return its rollback.

        The record stays ``agent`` only when the writer is trusted and the file had no record or
        its previous ``agent`` record still matches ``content_before``. ``None`` for an untracked
        path. The rollback restores the previous record (or removes the new one) unless a later
        write replaced it.
        """
        address = self._address(workspace_dir, relative_path)
        if address is None:
            return None
        workspace_key, relative, store_key = address
        stamp = _observation_time(observed_at)
        if stamp is None or not _valid_session(session_id, session_key):
            raise ValueError("Invalid memory artifact provenance.")
        reservation_id = str(uuid.uuid4())
        with closing(self._connect()) as db:
            identity = self.path.stat()
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT value FROM memory_artifact_provenance WHERE store_key = ?", (store_key,)
                ).fetchone()
                raw_previous = row[0] if row else None
                previous = self._stored(row[0], workspace_key, relative) if row else None
                trusted = origin_class == "agent" and (
                    previous is None
                    or (previous["originClass"] == "agent" and previous["fileHash"] == _sha256(content_before))
                )
                record = {
                    "version": 1,
                    "workspaceKey": workspace_key,
                    "relativePath": relative,
                    "fileHash": _sha256(content_after),
                    "originClass": "agent" if trusted else "untrusted",
                    "observedAt": stamp,
                    **({"sessionId": session_id} if session_id else {}),
                    **({"sessionKey": session_key} if session_key else {}),
                    "reservationId": reservation_id,
                }
                if row is None:
                    (count,) = db.execute("SELECT count(*) FROM memory_artifact_provenance").fetchone()
                    if count >= self.max_entries:
                        raise MemoryArtifactProvenanceFullError(
                            "memory artifact provenance store is full"
                        )
                reserved = json.dumps(record)
                db.execute(
                    "INSERT INTO memory_artifact_provenance (store_key, value) VALUES (?, ?) "
                    "ON CONFLICT (store_key) DO UPDATE SET value = excluded.value",
                    (store_key, reserved),
                )
                if not os.path.samestat(identity, self.path.stat()):
                    raise RuntimeError("Memory artifact provenance database changed during publication.")
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

        def rollback() -> None:
            # A database copied to the same pathname contains the same UUID.
            # Do not compensate a different file or an edited reservation.
            try:
                if not os.path.samestat(identity, self.path.stat()):
                    return
            except FileNotFoundError:
                return
            with self._existing(write=True) as rollback_db:
                if rollback_db is None or not os.path.samestat(identity, self.path.stat()):
                    return
                rollback_db.execute("BEGIN IMMEDIATE")
                try:
                    current = rollback_db.execute(
                        "SELECT value FROM memory_artifact_provenance WHERE store_key = ?",
                        (store_key,),
                    ).fetchone()
                    if current is not None:
                        self._stored(current[0], workspace_key, relative)
                    owned = current is not None and current[0] == reserved
                    if owned and previous is not None:
                        rollback_db.execute(
                            "UPDATE memory_artifact_provenance SET value = ? WHERE store_key = ?",
                            (raw_previous, store_key),
                        )
                    elif owned:
                        rollback_db.execute(
                            "DELETE FROM memory_artifact_provenance WHERE store_key = ?", (store_key,)
                        )
                    if not os.path.samestat(identity, self.path.stat()):
                        raise RuntimeError("Memory artifact provenance database changed during rollback.")
                    rollback_db.execute("COMMIT")
                except BaseException:
                    rollback_db.execute("ROLLBACK")
                    raise

        return rollback

    def clear(self, *, workspace_dir: str | Path, relative_path: str, content_before: str) -> None:
        """``clearMemoryArtifactProvenance``: forget the record while it still matches ``content_before``."""
        address = self._address(workspace_dir, relative_path)
        if address is None:
            return
        workspace_key, relative, store_key = address
        expected = _sha256(content_before)
        with self._existing(write=True) as db:
            if db is None:
                return
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT value FROM memory_artifact_provenance WHERE store_key = ?", (store_key,)
                ).fetchone()
                value = self._stored(row[0], workspace_key, relative) if row else None
                if value is not None and value["fileHash"] == expected:
                    db.execute("DELETE FROM memory_artifact_provenance WHERE store_key = ?", (store_key,))
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def read(
        self, *, workspace_dir: str | Path, relative_path: str, require_valid: bool = False,
    ) -> MemoryArtifactProvenance | None:
        """Read one record. Turn recall must distinguish missing from damaged records."""
        address = self._address(workspace_dir, relative_path)
        if address is None:
            return None
        workspace_key, relative, store_key = address
        # Ordinary index publication retains its lazy table initialization.
        with (self._existing() if require_valid else closing(self._connect())) as db:
            if db is None:
                return None
            row = db.execute(
                "SELECT value FROM memory_artifact_provenance WHERE store_key = ?", (store_key,)
            ).fetchone()
        if row is None:
            return None
        stored = self._stored(row[0], workspace_key, relative, require_valid=require_valid)
        return self._public(stored) if stored else None

    def list(
        self, workspace_dir: str | Path, *, require_valid: bool = False,
    ) -> list[tuple[str, MemoryArtifactProvenance]]:
        """List the physical workspace in key order. Reject malformed JSON in this range only.

        Trust decisions also require a valid record for every selected key.
        Ordinary listings still skip unsupported record formats.
        """
        workspace_key = _sha256(normalize_workspace_key(workspace_dir))
        records: list[tuple[str, MemoryArtifactProvenance]] = []
        with self._existing() as db:
            if db is None:
                return []
            # Adjacent ASCII separators bound the prefix before SQLite decodes
            # any values, including unreadable text in other workspaces.
            rows = db.execute(
                "SELECT store_key, value FROM memory_artifact_provenance "
                "WHERE store_key >= ? AND store_key < ? ORDER BY store_key",
                (f"{workspace_key}:", f"{workspace_key};"),
            )
            for store_key, raw in rows:
                stored = self._stored(raw, workspace_key, store_key=store_key, require_valid=require_valid)
                if stored is not None:
                    records.append((stored["relativePath"], self._public(stored)))
        return records


def daily_file_quarantine_by_path(
    records: list[tuple[str, MemoryArtifactProvenance]],
) -> dict[str, MemoryArtifactProvenance]:
    """The ``dailyProvenanceByPath`` map of the apply stage (later records win, like ``new Map``)."""
    return {relative.replace("\\", "/"): record for relative, record in records}


def with_daily_file_quarantine(candidate: Any, provenance_by_path: dict[str, MemoryArtifactProvenance]) -> Any:
    """``withDailyFileQuarantine``: every candidate of an ``untrusted`` daily file turns ``untrusted``.

    Sticky at the file boundary: a trusted line of a quarantined file cannot promote either. The
    candidate's session kind is kept and ``observedAt`` becomes the record's.
    """
    record = provenance_by_path.get(candidate.path.replace("\\", "/"))
    if record is None or record.origin_class != "untrusted":
        return candidate
    provenance = candidate.provenance or {}
    session_kind = provenance.get("sessionKind")
    return replace(
        candidate,
        provenance={
            "originClass": "untrusted",
            "sessionKind": session_kind if session_kind is not None else "unknown",
            "observedAt": record.observed_at,
        },
    )
