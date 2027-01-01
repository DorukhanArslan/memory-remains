"""Admission policy shared by application, live and core memory operations."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from memory_remains.live import SubjectMemory

_private: ContextVar[bool] = ContextVar("memory_private_session", default=False)


def in_private_session() -> bool:
    """An explicit private application scope overrides any per-call session key."""
    return _private.get()


def enter_session(private: bool) -> Token[bool]:
    return _private.set(in_private_session() or private)


def leave_session(token: Token[bool]) -> None:
    _private.reset(token)


def private_key(key: str | None) -> bool:
    """Recognize short aliases as well as fully qualified OpenClaw keys."""
    from memory_remains.session_catalog import _canonical_session_key
    from memory_remains.session_visibility import is_incognito_session_key

    return in_private_session() or (
        isinstance(key, str) and is_incognito_session_key(_canonical_session_key("main", key))
    )


def _validate_session_id(session_id: str) -> None:
    if not isinstance(session_id, str) or not session_id.strip() or not session_id.isprintable():
        raise ValueError("session_id must be a nonempty printable string")


def private_sessions(subject: SubjectMemory, sessions: set[str]) -> set[str]:
    """Check both host keys and the transcript IDs of known private or retired sessions."""
    from memory_remains.session_catalog import _canonical_session_key, _is_private_session
    from memory_remains.session_visibility import (
        is_incognito_session_key,
        normalize_session_agent_id,
    )

    for session_id in sessions:
        _validate_session_id(session_id)
    if in_private_session():
        return sessions.copy()
    memory = subject.memory
    agent = normalize_session_agent_id(memory.config.agent_id)
    catalog = memory.workspace.session_catalog
    visibility = memory.session_visibility
    blocked = {s for s in sessions if is_incognito_session_key(_canonical_session_key(agent, s))}
    if blocked == sessions or (catalog is None and visibility is None):
        return blocked
    entries: list[tuple[str, Mapping[str, object]]] = []
    if catalog is not None:
        snapshot = catalog.snapshot()
        blocked.update(snapshot.forgotten_session_ids)
        blocked.update(row.session_id for row in snapshot.instances if row.entry.get("incognito"))
        entries.extend(snapshot.entries.items())
    if visibility is not None:
        entries.extend(visibility.load_catalog().items())
    # Catalog and external visibility readers may list the same identity under
    # multiple aliases. Resolve the whole group independently of iteration order.
    aliases: dict[str, set[str]] = defaultdict(set)
    for key, item in entries:
        identity = item.get("sessionId")
        canonical = _canonical_session_key(agent, key)
        if isinstance(identity, str) and identity:
            aliases[canonical].add(identity)
            aliases[identity].add(canonical)
        if item.get("incognito") or is_incognito_session_key(canonical):
            blocked.add(canonical)
    pending = list(blocked)
    while pending:
        for alias in aliases.get(pending.pop(), ()):
            if alias not in blocked:
                blocked.add(alias)
                pending.append(alias)
    return {
        sid
        for sid in sessions
        if sid in blocked
        or _canonical_session_key(agent, sid) in blocked
        or _is_private_session(agent, sid, catalog, visibility)
    }


def is_private(subject: SubjectMemory, session_id: str, *, incognito: bool = False) -> bool:
    if type(incognito) is not bool:
        raise TypeError("incognito must be a boolean")
    if incognito:
        _validate_session_id(session_id)
        return True
    if not isinstance(session_id, str):
        raise ValueError("session_id must be a string")
    return bool(private_sessions(subject, {session_id}))
