"""Active Memory configuration and session policy from OpenClaw v2026.12.4.

See LICENSE.openclaw. Session metadata must come from the host, never from text
in a message. Agent selection and chat filters do not grant access to storage.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import InitVar, dataclass, field, fields
from typing import Any, Literal, Self

from memory_remains.bootstrap._js import js_trim

_CHAT_TYPES = ("direct", "group", "channel", "explicit")
_PROMPT_STYLES = (
    "balanced",
    "strict",
    "contextual",
    "recall-heavy",
    "precision-heavy",
    "preference-only",
)
_DEFAULT_TOOLS = ("memory_search", "memory_get")
_RESERVED_TOOLS = frozenset(
    """
    * agents_list apply_patch browser canvas cron edit exec gateway
    heartbeat_respond heartbeat_response image image_generate message music_generate
    nodes pdf process read session_status sessions_history sessions_list sessions_send
    sessions_spawn sessions_yield subagents tts progress_card video_generate web_fetch
    web_search write
    """.split()
)


def _text(value: object) -> str:
    return js_trim(value) if isinstance(value, str) else ""


def _array(value: object) -> Sequence[Any]:
    return value if isinstance(value, (list, tuple)) else ()


def _agent_name(value: object) -> str:
    # normalizeStringEntries coerces each agent entry before trimming.
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Mapping):
        return "[object Object]"
    if isinstance(value, (list, tuple)):
        return ",".join(_agent_name(v) if v is not None else "" for v in value)
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    return str(value)


def _identifiers(value: object) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name.lower() for v in _array(value) if (name := _text(v))))


def _tools(value: object, provider: Sequence[str], slot: str | None) -> tuple[str, ...]:
    explicit = tuple(
        name
        for name in _identifiers(value)
        if not name.startswith("group:") and name not in _RESERVED_TOOLS
    )
    fallback = ("memory_recall",) if slot == "memory-lancedb" else _DEFAULT_TOOLS
    return explicit[:32] or _identifiers(provider) or fallback


def _bounded(default: int, low: int, high: int) -> int:
    return field(default=default, metadata={"bounds": (low, high)})


def _integer(value: Any, default: int, bounds: tuple[int, int], *, timeout: bool) -> int:
    # Only timeoutMs accepts a strict positive integer string.
    if timeout and isinstance(value, str):
        token = js_trim(value)
        if re.fullmatch(r"[+]?[0-9]+", token):
            value = float(token)
            if value > 2**53 - 1:
                return default
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return default
    if (isinstance(value, float) and not math.isfinite(value)) or (timeout and value <= 0):
        return default
    low, high = bounds
    return max(low, min(high, math.floor(value)))


@dataclass(frozen=True, slots=True)
class ActiveMemoryConfig:
    """Resolved recall options. The plugin enables model recall only for listed agents."""

    enabled: bool = True
    mode: str = "escalate"
    agents: tuple[str, ...] = ()
    model: str | None = None
    model_fallback: str | None = None
    allowed_chat_types: tuple[str, ...] = ("direct",)
    allowed_chat_ids: tuple[str, ...] = ()
    denied_chat_ids: tuple[str, ...] = ()
    thinking: str = "off"
    fast_mode: bool | Literal["auto"] | None = None
    prompt_style: str = ""
    tools_allow: tuple[str, ...] = ()
    prompt_override: str | None = None
    prompt_append: str | None = None
    timeout_ms: int = _bounded(15_000, 250, 120_000)
    setup_grace_timeout_ms: int = _bounded(0, 0, 30_000)
    query_mode: str = "recent"
    max_summary_chars: int = _bounded(220, 40, 1000)
    recent_user_turns: int = _bounded(2, 0, 4)
    recent_assistant_turns: int = _bounded(1, 0, 3)
    recent_user_chars: int = _bounded(220, 40, 1000)
    recent_assistant_chars: int = _bounded(180, 40, 1000)
    cache_ttl_ms: int = _bounded(15_000, 1000, 120_000)
    circuit_breaker_max_timeouts: int = _bounded(3, 1, 20)
    circuit_breaker_cooldown_ms: int = _bounded(60_000, 5000, 600_000)
    memory_slot: InitVar[str | None] = None
    recall_tool_names: InitVar[Sequence[str]] = ()

    @classmethod
    def from_mapping(
        cls,
        raw: Mapping[str, Any],
        *,
        memory_slot: str | None = None,
        recall_tool_names: Sequence[str] = (),
    ) -> Self:
        """Adapt the plugin's camelCase config. Provider defaults come from the host."""
        options: dict[str, Any] = {}
        for option in fields(cls):
            first, *rest = option.name.split("_")
            key = first + "".join(part.capitalize() for part in rest)
            if key in raw:
                options[option.name] = raw[key]
        return cls(memory_slot=memory_slot, recall_tool_names=recall_tool_names, **options)

    def __post_init__(self, memory_slot: str | None, recall_tool_names: Sequence[str]) -> None:
        def put(name: str, value: object) -> None:
            object.__setattr__(self, name, value)

        put("enabled", self.enabled is not False)
        if self.mode not in ("always", "off", "escalate"):
            put("mode", "escalate")
        agents = (js_trim(_agent_name(v)) for v in _array(self.agents))
        put("agents", tuple(name for name in agents if name))
        for name in ("model", "model_fallback", "prompt_override", "prompt_append"):
            put(name, _text(getattr(self, name)) or None)
        types = tuple(t for t in _array(self.allowed_chat_types) if t in _CHAT_TYPES)
        put("allowed_chat_types", types or ("direct",))
        put("allowed_chat_ids", _identifiers(self.allowed_chat_ids))
        put("denied_chat_ids", _identifiers(self.denied_chat_ids))
        if self.thinking not in (
            "off",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "adaptive",
            "max",
        ):
            put("thinking", "off")
        if not isinstance(self.fast_mode, bool) and self.fast_mode != "auto":
            put("fast_mode", None)
        if self.query_mode not in ("message", "recent", "full"):
            put("query_mode", "recent")
        if self.prompt_style not in _PROMPT_STYLES:
            put(
                "prompt_style",
                {"message": "strict", "full": "contextual"}.get(self.query_mode, "balanced"),
            )
        put("tools_allow", _tools(self.tools_allow, recall_tool_names, memory_slot))
        for option in fields(self):
            if bounds := option.metadata.get("bounds"):
                assert isinstance(option.default, int)
                value = getattr(self, option.name)
                put(
                    option.name,
                    _integer(value, option.default, bounds, timeout=option.name == "timeout_ms"),
                )


def is_enabled_for_agent(config: ActiveMemoryConfig, agent_id: str | None) -> bool:
    return bool(config.enabled and agent_id and agent_id in config.agents)


def _agent_rest(key: str) -> str | None:
    prefix, _, scope = key.partition(":")
    agent, _, rest = scope.partition(":")
    if prefix == "agent" and js_trim(agent) and rest and not rest.startswith(":"):
        return rest
    return None


def should_skip_active_memory_for_harness_session(ctx: Mapping[str, Any]) -> bool:
    """A missing reserved row is guarded. Existing unlocked rows may be legacy chats."""
    key = _text(ctx.get("sessionKey")).lower()
    if not key:
        return False
    entry = ctx.get("entry")
    return bool(
        ctx.get("readFailed")
        or (isinstance(entry, Mapping) and entry.get("modelSelectionLocked") is True)
        or (entry is None and (_agent_rest(key) or key).startswith("harness:"))
    )


def is_eligible_interactive_session(ctx: Mapping[str, Any]) -> bool:
    if ctx.get("trigger") != "user":
        return False
    provenance = ctx.get("inputProvenance")
    if isinstance(provenance, Mapping) and provenance.get("kind") == "inter_session":
        return False
    key = _text(ctx.get("sessionKey")).lower()
    if re.match(r"agent:[^:]+:internal-session-effects:", key) or re.match(
        r"(?:agent:[^:]+:)?dreaming-narrative-(light|rem|deep)-", key
    ):
        return False
    if not ctx.get("sessionKey") and not ctx.get("sessionId"):
        return False
    return _text(ctx.get("messageProvider")).lower() == "webchat" or bool(
        _text(ctx.get("channelId"))
    )


def _base_key(ctx: Mapping[str, Any]) -> str:
    # A generic thread is not part of the peer ID. Provider-specific topics are.
    key = _text(ctx.get("sessionKey")).lower()
    return js_trim(key.rsplit(":thread:", 1)[0])


def resolve_chat_type(ctx: Mapping[str, Any]) -> str | None:
    key = _base_key(ctx)
    parts = key.split(":")
    if len(parts) >= 3 and parts[0] == "agent" and parts[2] == "explicit":
        return "explicit"
    if ":group:" in key:
        return "group"
    if ":channel:" in key:
        return "channel"
    if ":direct:" in key or ":dm:" in key:
        return "direct"
    provider = _text(ctx.get("messageProvider")).lower()
    if provider == "webchat":
        return "direct"
    main = _text(ctx.get("mainKey")).lower() or "main"
    if (
        len(parts) == 3
        and parts[0] == "agent"
        and parts[2] in (main, "main")
        and provider
        and _text(ctx.get("channelId"))
    ):
        return "direct"
    return None


def _conversation_id(ctx: Mapping[str, Any]) -> str | None:
    rest = _agent_rest(_base_key(ctx))
    if rest:
        parts = [token for token in rest.split(":") if token]
        for i, token in enumerate(parts[:-1]):
            if token in ("direct", "dm", "group", "channel"):
                return js_trim(":".join(parts[i + 1 :])) or None
    return None


def is_allowed_chat_id(config: ActiveMemoryConfig, ctx: Mapping[str, Any]) -> bool:
    if not config.allowed_chat_ids and not config.denied_chat_ids:
        return True
    peer = _conversation_id(ctx) or _text(ctx.get("channelId")).lower()
    if config.allowed_chat_ids and peer not in config.allowed_chat_ids:
        return False
    return peer not in config.denied_chat_ids
