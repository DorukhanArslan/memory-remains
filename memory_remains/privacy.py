"""Admission policy shared by application, live and core memory operations."""

from __future__ import annotations

from collections import defaultdict
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from memory_remains.live import SubjectMemory
    from memory_remains.session_catalog import MemorySessionCatalog
    from memory_remains.session_visibility import SessionVisibilityContext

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


def blocked_sessions(
    agent_id: str,
    sessions: set[str],
    catalog: MemorySessionCatalog | None,
    visibility: SessionVisibilityContext | None,
) -> set[str]:
    """Resolve keys and IDs together across all trusted authorities."""
    from memory_remains.bootstrap._js import js_trim
    from memory_remains.session_catalog import MemorySessionCatalog, _canonical_session_key
    from memory_remains.session_visibility import (
        is_incognito_session_key,
        normalize_session_agent_id,
    )

    if in_private_session():
        return sessions.copy()
    agent = normalize_session_agent_id(agent_id)
    keys = {sid: _canonical_session_key(agent, sid) for sid in sessions}
    private = {sid for sid, key in keys.items() if is_incognito_session_key(key)}
    if private == sessions or (catalog is None and visibility is None):
        return private

    catalogs = [] if catalog is None else [catalog]
    external = visibility.load_catalog if visibility else None
    if visibility and visibility._privacy_source:
        original, source = visibility._privacy_source()
        if isinstance(source, MemorySessionCatalog):
            if source is not catalog:
                catalogs.append(source)
            if original is external:
                external = None

    blocked: set[str] = set()
    aliases: dict[str, set[str]] = defaultdict(set)

    def register(key: str, identity: object, incognito: object) -> None:
        canonical = _canonical_session_key(agent, key)
        if isinstance(identity, str) and (sid := js_trim(identity)):
            aliases[canonical].add(sid)
            aliases[sid].add(canonical)
        if incognito or is_incognito_session_key(canonical):
            blocked.add(canonical)

    for authority in catalogs:
        entries, retired = authority._privacy_rows()
        blocked.update(retired)
        for key, identity, flag in entries:
            register(key, identity, flag)
    if external is not None:
        for key, item in external().items():
            register(key, item.get("sessionId"), item.get("incognito"))

    # Resolve aliases independently of map order. A retained private ID does
    # not transfer its veto to a different generation of a reused session key.
    pending = list(blocked)
    while pending:
        for alias in aliases.get(pending.pop(), ()):
            if alias not in blocked:
                blocked.add(alias)
                pending.append(alias)
    return private | {sid for sid, key in keys.items() if js_trim(sid) in blocked or key in blocked}


def private_sessions(subject: SubjectMemory, sessions: set[str]) -> set[str]:
    """Check both host keys and the transcript IDs of known private or retired sessions."""
    for session_id in sessions:
        _validate_session_id(session_id)
    memory = subject.memory
    return blocked_sessions(
        memory.config.agent_id,
        sessions,
        memory.workspace.session_catalog,
        memory.session_visibility,
    )


def is_private(subject: SubjectMemory, session_id: str, *, incognito: bool = False) -> bool:
    if type(incognito) is not bool:
        raise TypeError("incognito must be a boolean")
    if incognito:
        _validate_session_id(session_id)
        return True
    if not isinstance(session_id, str):
        raise ValueError("session_id must be a string")
    return bool(private_sessions(subject, {session_id}))
