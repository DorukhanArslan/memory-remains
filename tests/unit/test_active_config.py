"""Offline checks for OpenClaw's active-memory config and session selection."""

from dataclasses import FrozenInstanceError

import pytest

from memory_remains.active_memory.config import (
    ActiveMemoryConfig,
    is_allowed_chat_id,
    is_eligible_interactive_session,
    is_enabled_for_agent,
    resolve_chat_type,
    should_skip_active_memory_for_harness_session,
)


def test_defaults_are_inert_for_all_agents():
    config = ActiveMemoryConfig()
    assert config == ActiveMemoryConfig.from_mapping({})
    assert config.enabled and config.mode == "escalate" and config.agents == ()
    assert config.allowed_chat_types == ("direct",)
    assert (config.query_mode, config.prompt_style) == ("recent", "balanced")
    assert config.tools_allow == ("memory_search", "memory_get")
    assert (config.timeout_ms, config.setup_grace_timeout_ms) == (15_000, 0)
    assert (config.cache_ttl_ms, config.max_summary_chars) == (15_000, 220)
    assert (config.circuit_breaker_max_timeouts, config.circuit_breaker_cooldown_ms) == (3, 60_000)
    assert (config.recent_user_turns, config.recent_assistant_turns) == (2, 1)
    assert (config.recent_user_chars, config.recent_assistant_chars) == (220, 180)
    assert not is_enabled_for_agent(config, "main")
    with pytest.raises(FrozenInstanceError):
        setattr(config, "enabled", False)


def test_mapping_matches_constructor_and_preserves_agent_case():
    agents = [" Main ", " ", "Main"]
    config = ActiveMemoryConfig.from_mapping(
        {
            "agents": agents,
            "mode": "always",
            "model": " agent-model ",
            "modelFallback": " fallback ",
            "fastMode": False,
            "queryMode": "full",
            "promptOverride": " ",
            "promptAppend": " appendix ",
            "allowedChatTypes": ["unknown", "explicit", "direct"],
            "allowedChatIds": [" A ", "a", "B", 123],
        }
    )
    agents.clear()
    assert config == ActiveMemoryConfig(
        agents=("Main", "Main"),
        mode="always",
        model="agent-model",
        model_fallback="fallback",
        fast_mode=False,
        query_mode="full",
        prompt_style="contextual",
        prompt_append="appendix",
        allowed_chat_types=("explicit", "direct"),
        allowed_chat_ids=("a", "b"),
    )
    assert is_enabled_for_agent(config, "Main")
    assert not is_enabled_for_agent(config, "main")
    assert not is_enabled_for_agent(ActiveMemoryConfig(agents=("Main",), enabled=False), "Main")
    assert ActiveMemoryConfig(query_mode="message").prompt_style == "strict"
    assert (
        ActiveMemoryConfig(query_mode="message", prompt_style="balanced").prompt_style == "balanced"
    )


def test_invalid_choices_and_non_numeric_values_use_defaults():
    config = ActiveMemoryConfig.from_mapping(
        {
            "mode": "invalid",
            "queryMode": "bad",
            "fastMode": "on",
            "thinking": "invalid",
            "promptStyle": "missing",
            "recentUserTurns": "4",
            "maxSummaryChars": True,
            "cacheTtlMs": float("inf"),
            "allowedChatTypes": ["unknown"],
            "timeoutMs": "1.5",
            "toolsAllow": ["exec", "group:plugins", "*", ""],
        }
    )
    assert config == ActiveMemoryConfig()


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("-400", 15_000),
        ("  +010 ", 250),
        ("1e3", 15_000),
        (0, 15_000),
        (1.5, 250),
        (250_000, 120_000),
    ],
)
def test_timeout_has_strict_positive_string_parsing(raw, expected):
    assert ActiveMemoryConfig.from_mapping({"timeoutMs": raw}).timeout_ms == expected


def test_bounds_for_timing_and_query_budgets():
    config = ActiveMemoryConfig(
        setup_grace_timeout_ms=30_001,
        cache_ttl_ms=0,
        circuit_breaker_max_timeouts=0,
        circuit_breaker_cooldown_ms=7,
        recent_user_turns=8,
        recent_assistant_turns=-3,
        recent_user_chars=1001,
        recent_assistant_chars=12,
        max_summary_chars=1010,
    )
    assert (config.setup_grace_timeout_ms, config.cache_ttl_ms) == (30_000, 1000)
    assert (config.circuit_breaker_max_timeouts, config.circuit_breaker_cooldown_ms) == (1, 5000)
    assert (config.recent_user_turns, config.recent_assistant_turns) == (4, 0)
    assert (config.recent_user_chars, config.recent_assistant_chars) == (1000, 40)
    assert config.max_summary_chars == 1000


def test_tool_precedence_reserved_names_and_count_limit():
    resolve = ActiveMemoryConfig.from_mapping
    args = {"memory_slot": "memory-lancedb"}
    assert resolve({"toolsAllow": ["*", "read", "Group:test"]}, **args).tools_allow == (
        "memory_recall",
    )
    assert resolve({}, recall_tool_names=[" Custom ", "custom"], **args).tools_allow == ("custom",)
    tools = ["exec", "custom_1", " CUSTOM_1 ", "web_search"] + [f"custom_{i}" for i in range(2, 36)]
    assert resolve({"toolsAllow": tools}, recall_tool_names=["other"], **args).tools_allow == tuple(
        f"custom_{i}" for i in range(1, 33)
    )


@pytest.mark.parametrize(
    "overrides, eligible",
    [
        ({}, True),
        ({"trigger": "cron"}, False),
        ({"inputProvenance": {"kind": "inter_session"}}, False),
        ({"sessionKey": None}, False),
        ({"sessionKey": None, "sessionId": "sid"}, True),
        ({"sessionKey": " AGENT:MAIN:INTERNAL-SESSION-EFFECTS:review-example "}, False),
        ({"sessionKey": "agent:main:webchat:internal-session-effects:room"}, True),
        ({"sessionKey": "dreaming-narrative-rem-test"}, False),
        ({"sessionKey": "agent:main:dreaming-narrative-deep-test"}, False),
        ({"sessionKey": "agent:main:feishu:group:dreaming-narrative-light-room"}, True),
        ({"messageProvider": "external", "channelId": " "}, False),
        ({"messageProvider": "external", "channelId": "peer"}, True),
    ],
)
def test_session_eligibility(overrides, eligible):
    ctx = {"sessionKey": "agent:main:main", "trigger": "user", "messageProvider": "WebChat"}
    assert is_eligible_interactive_session({**ctx, **overrides}) is eligible


@pytest.mark.parametrize(
    "key, expected",
    [
        ("agent:main:explicit:portal-123:group:shadow", "explicit"),
        ("agent:main:main", "direct"),
        ("agent:main:home", "direct"),
        ("agent:other:unknown", None),
        ("agent:main:a:group:b:THREAD:channel:shadow", "group"),
        ("agent:main:a:channel:b:thread:group:shadow", "channel"),
        ("agent:main:dm:abc", "direct"),
    ],
)
def test_chat_type_precedence(key, expected):
    ctx = {"sessionKey": key, "messageProvider": "chat", "channelId": "peer", "mainKey": "Home"}
    assert resolve_chat_type(ctx) == expected
    assert resolve_chat_type({"messageProvider": "webchat"}) == "direct"
    assert resolve_chat_type({"sessionKey": "agent:main:main"}) is None


def test_chat_filter_uses_peer_topic_or_trusted_main_channel_and_deny_wins():
    config = ActiveMemoryConfig(
        allowed_chat_ids=("owner", "room:topic:11", "blocked"), denied_chat_ids=("Blocked",)
    )
    assert is_allowed_chat_id(config, {"sessionKey": "agent:main:main", "channelId": " OWNER "})
    assert not is_allowed_chat_id(config, {"sessionKey": "agent:main:main"})
    assert not is_allowed_chat_id(
        config, {"sessionKey": "agent:main:dm:blocked", "channelId": "owner"}
    )
    assert is_allowed_chat_id(config, {"sessionKey": "agent:main:a:b:group:Room:topic:11:thread:3"})
    assert not is_allowed_chat_id(config, {"sessionKey": "agent:main:a:b:group:room:topic:12"})
    assert not is_allowed_chat_id(config, {"sessionKey": "channel:owner"})
    assert is_allowed_chat_id(ActiveMemoryConfig(denied_chat_ids=("blocked",)), {})


def test_harness_guard_respects_legacy_rows_and_failed_reads():
    skip = should_skip_active_memory_for_harness_session
    harness = {"sessionKey": "AGENT:main:harness:codex:supervision:thread-1"}
    assert skip(harness)
    assert skip({"sessionKey": "harness:test"})
    assert not skip({**harness, "entry": {}})
    assert skip({"sessionKey": "agent:main:main", "entry": {"modelSelectionLocked": True}})
    assert skip({"sessionKey": "agent:main:main", "readFailed": True})
    assert not skip({"readFailed": True})
    assert not skip({"sessionKey": "agent:main:chat:direct:harness:abc"})
