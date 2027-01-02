"""Bounded per-host state from OpenClaw v2026.12.4 active-memory/recall-state.ts."""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from threading import Lock

from memory_remains.bootstrap._js import js_json_stringify
from memory_remains.privacy import in_private_session

from .result import RecallResult


def build_memory_audience_cache_identity(audience: Mapping[str, str] | None) -> str:
    if audience is None:
        return "none"
    kind = audience["kind"]
    fields = [kind, audience.get("agentId", audience.get("agent_id"))]
    if kind != "owner-private":
        fields.extend(
            (
                audience.get("sessionKey", audience.get("session_key")),
                audience.get("sessionId", audience.get("session_id")),
            )
        )
    return js_json_stringify(fields)


def _sort_key(text: str) -> bytes:
    return text.encode("utf-16-be", "surrogatepass")


def build_cache_key(
    *,
    agent_id: str,
    query: str,
    authority_fingerprint: str,
    recall_tool_names: Sequence[str],
    session_key: str | None = None,
    session_id: str | None = None,
    memory_audience: Mapping[str, str] | None = None,
    memory_slot: str | None = None,
    active_project_keys: Sequence[str] = (),
    model_provider_id: str | None = None,
    model_id: str | None = None,
    resource_scope: str | None = None,
) -> str:
    """Follow the pinned JSON field order, omitted optional keys and UTF-16 sort order."""
    fields = {
        "query": query,
        "authorityFingerprint": authority_fingerprint,
        "memoryAudience": build_memory_audience_cache_identity(memory_audience),
        "memorySlot": memory_slot,
        "activeProjectKeys": sorted(active_project_keys, key=_sort_key),
        "modelProviderId": model_provider_id,
        "modelId": model_id,
        "recallToolNames": sorted(recall_tool_names, key=_sort_key),
        "resourceScope": resource_scope,
    }
    packed = js_json_stringify({k: v for k, v in fields.items() if v is not None})
    digest = hashlib.sha256(packed.encode()).hexdigest()
    session = session_key if session_key is not None else session_id
    return f"{agent_id}:{session if session is not None else 'none'}:{digest}"


def build_circuit_breaker_key(
    agent_id: str, provider: str | None = None, model: str | None = None
) -> str:
    provider = provider if provider is not None else "unknown"
    model = model if model is not None else "unknown"
    return f"{agent_id}:{provider}/{model}"


def should_cache_result(result: RecallResult) -> bool:
    return result.status == "ok" and bool(result.summary)


def _elapsed_ms() -> float:
    return time.monotonic() * 1000


class RecallState:
    """Session-aware cache and per-agent/model timeout streaks for one host.

    Writes refresh insertion order. Reads do not extend a result's lifetime or
    affect capacity eviction. Private conversation recall bypasses this cache.
    """

    def __init__(
        self, clock_ms: Callable[[], float] = _elapsed_ms, max_entries: int = 1000
    ) -> None:
        if type(max_entries) is not int or max_entries < 1:
            raise ValueError("max_entries must be a positive integer")
        self._clock_ms = clock_ms
        self._capacity = max_entries
        self._lock = Lock()
        self._last_sweep = 0.0
        self._cache: OrderedDict[str, tuple[float, RecallResult]] = OrderedDict()
        self._timeouts: OrderedDict[str, tuple[int, float]] = OrderedDict()

    def get_cached_result(self, key: str) -> RecallResult | None:
        if in_private_session():
            return None
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            if entry[0] <= self._clock_ms():
                del self._cache[key]
                return None
            return entry[1]

    def discard_cached_result(self, key: str) -> None:
        with self._lock:
            self._cache.pop(key, None)

    def set_cached_result(self, key: str, result: RecallResult, ttl_ms: int = 15_000) -> None:
        if in_private_session() or not should_cache_result(result):
            return
        with self._lock:
            now = self._clock_ms()
            if len(self._cache) >= self._capacity or now - self._last_sweep >= 1000:
                for old in [k for k, (expires, _) in self._cache.items() if expires <= now]:
                    del self._cache[old]
                self._last_sweep = now
            self._cache[key] = (now + ttl_ms, result)
            self._cache.move_to_end(key)
            if len(self._cache) > self._capacity:
                self._cache.popitem(last=False)

    def is_circuit_breaker_open(
        self, key: str, max_timeouts: int = 3, cooldown_ms: int = 60_000
    ) -> bool:
        with self._lock:
            entry = self._timeouts.get(key)
            return (
                entry is not None
                and entry[0] >= max_timeouts
                and self._clock_ms() - entry[1] < cooldown_ms
            )

    def record_circuit_breaker_timeout(self, key: str) -> None:
        with self._lock:
            # A probe after cooldown still counts toward the existing streak.
            count, _ = self._timeouts.get(key, (0, 0))
            self._timeouts[key] = (count + 1, self._clock_ms())
            self._timeouts.move_to_end(key)
            if len(self._timeouts) > self._capacity:
                self._timeouts.popitem(last=False)

    def reset_circuit_breaker(self, key: str) -> None:
        with self._lock:
            self._timeouts.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._timeouts.clear()
            self._last_sweep = 0.0
