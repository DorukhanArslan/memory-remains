"""Offline replay decisions and actual assistant projections against the December model contract."""

from copy import deepcopy

import pytest

from memory_remains import HistoryReplayContext
from memory_remains.compaction_replay import ReplayModel
from memory_remains.history_replay import HistoryReplay
from memory_remains.responses_converter import (
    convert_provider_responses_messages,
    convert_responses_messages,
)
from memory_remains.transcript_transform import (
    resolve_model_bound_thinking_replay_mode,
    transform_provider_messages,
    transform_transport_messages,
)

_MESSAGES = "anthropic-messages"
_TRANSPORT = "openclaw-anthropic-messages-transport"
_UNBOUND = ("claude-opus-5", "claude-sonnet-5", "claude-fable-5", "claude-sonnet-4")
_BOUND = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-mythos-5-1")


def _assistant(source, api=_MESSAGES, response=None):
    message = {
        "role": "assistant",
        "provider": "anthropic",
        "api": api,
        "model": source,
        "content": [
            {
                "type": "thinking",
                "thinking": "  synthetic marker\r\n  ",
                "thinkingSignature": "synthetic-signature",
            },
            {"type": "text", "text": "Visible answer."},
        ],
        "usage": {"input": 1, "output": 1, "totalTokens": 2},
        "stopReason": "stop",
        "timestamp": 1,
    }
    if response:
        message["responseModel"] = response
    return message


@pytest.mark.parametrize("source", _UNBOUND + _BOUND)
@pytest.mark.parametrize("target", _UNBOUND + _BOUND)
def test_source_generation_controls_model_switch(source, target):
    route = {"provider": "anthropic", "api": _MESSAGES}
    expected = "preserve" if source == target or source in _UNBOUND else "drop"
    assert (
        resolve_model_bound_thinking_replay_mode(
            {**route, "modelId": source}, {**route, "modelId": target}
        )
        == expected
    )


# OpenClaw packages/ai/src/anthropic-context-management-parity.test.ts at ba32dcf0.
@pytest.mark.parametrize(
    ("source", "target", "preserve"),
    [
        ("haiku-5-5", "haiku-5-5", True),
        ("haiku-5-5", "haiku-4-5", False),
        ("haiku-4-5", "haiku-5-5", True),
        ("haiku-5-5", "fable-5-1", False),
        ("haiku-5-5", "sonnet-5-5", False),
        ("opus-5-5", "opus-5-5", True),
        ("fable-5-1", "opus-5-5", False),
        ("opus-5-5", "opus-5", False),
        ("sonnet-5-5", "sonnet-5-5", True),
        ("sonnet-5", "sonnet-5-5", True),
        ("opus-4-8", "sonnet-5-5", True),
        ("opus-5-5", "sonnet-5-5", False),
        ("mythos-5-1", "sonnet-5-5", False),
        ("sonnet-5-5", "sonnet-5", False),
        ("sonnet-5-5", "fable-5-1", False),
        ("opus-5", "fable-5-2", True),
        ("fable-5-2", "opus-5-5", False),
        ("fable-5-2", "zzz-9-9", False),
        ("zzz-9-9", "zzz-9-9", True),
    ],
)
def test_both_transforms_preserve_exact_signature_or_remove_whole_block(source, target, preserve):
    source_message = _assistant("claude-" + source)
    source_message["content"].insert(1, {"type": "thinking", "redacted": True, "data": "opaque"})
    before = deepcopy(source_message)
    model = ReplayModel("anthropic", _MESSAGES, "claude-" + target)
    for transform in (transform_provider_messages, transform_transport_messages):
        result = transform([source_message], model)
        expected = before["content"] if preserve else before["content"][2:]
        assert result[0]["content"] == expected
        assert source_message == before


@pytest.mark.parametrize(
    ("source", "route", "response"),
    [
        (source, route, None)
        for route in (_MESSAGES, _TRANSPORT)
        for source in (
            "claude-sonnet-4",
            "claude-opus-4-8",
            "claude-haiku-5-5",
            "claude-zzz-9-9",
            "claude-3-5-sonnet-20241022",
            "claude-fable-5-1",
            "claude-sonnet-5-5",
            "claude-mythos-5",
        )
    ]
    + [
        ("deployment", _MESSAGES, "claude-haiku-4-5"),
        ("anthropic/claude-sonnet-4.5", _MESSAGES, None),
    ],
)
@pytest.mark.parametrize(
    "api", ("openai-responses", "openai-chatgpt-responses", "azure-openai-responses")
)
def test_responses_inputs_never_render_claude_thinking_as_output(source, route, response, api):
    model = ReplayModel("openai", api, "gpt-x", "https://api.openai.com/v1")
    replay = HistoryReplay(
        HistoryReplayContext(model),
        session_key="agent:main:main",
        events=[],
        allowed_tool_names=[],
        now_ms=3,
    )
    messages = [
        {"role": "user", "content": "Question."},
        _assistant(source, route, response),
        {"role": "user", "content": "Continue."},
    ]
    before = deepcopy(messages)
    request = replay.request(replay.prepare(messages))
    for convert in (convert_provider_responses_messages, convert_responses_messages):
        wire = convert(model, request)
        assert [item["role"] for item in wire] == ["user", "assistant", "user"]
        assert wire[1]["content"] == [
            {"type": "output_text", "text": "Visible answer.", "annotations": []}
        ]
    assert messages == before


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("anthropic/CLAUDE.OPUS_5-20260724", "preserve"),
        ("us.anthropic.claude-sonnet-5-v1:0", "preserve"),
        ("claude-gateway/cloud/claude-3-5-sonnet", "preserve"),
        ("claude-mythos-preview", "preserve"),
        ("claude-mythos-5", "preserve"),
        ("claude-opus-5-1-20260724", "drop"),
        ("claude-sonnet-50", "drop"),
        ("claude-gateway/vendor/claude-unknown", "drop"),
    ],
)
def test_release_and_cloud_id_boundaries(source, expected):
    assert (
        resolve_model_bound_thinking_replay_mode(
            {"api": _TRANSPORT, "modelId": source},
            {"api": _MESSAGES, "modelId": "claude-fable-5-2"},
        )
        == expected
    )


@pytest.mark.parametrize(
    ("response", "provider", "expected"),
    [
        (None, "same", "preserve"),
        ("Deployment", "same", "preserve"),
        ("claude-opus-4-8", "same", "preserve"),
        ("claude-haiku-5-5", "same", "drop"),
        ("different-alias", "same", "drop"),
        (None, "other", "drop"),
    ],
)
def test_deployment_route_cannot_override_concrete_response(response, provider, expected):
    assert (
        resolve_model_bound_thinking_replay_mode(
            {
                "provider": provider,
                "api": _MESSAGES,
                "modelId": "deployment",
                "responseModelId": response,
            },
            {
                "provider": "same",
                "api": _TRANSPORT,
                "modelId": "deployment",
                "modelParams": {"canonicalModelId": "claude-sonnet-5-5"},
            },
        )
        == expected
    )


@pytest.mark.parametrize("alias", ("opus", "opus-5", "opus-5.5"))
def test_known_bare_opus_aliases_still_drop_on_cross_api_switch(alias):
    source = {"api": _MESSAGES, "modelId": alias}
    assert resolve_model_bound_thinking_replay_mode(source, source) == "preserve"
    assert (
        resolve_model_bound_thinking_replay_mode(
            source,
            {"api": "openai-responses", "modelId": "gpt-x"},
        )
        == "drop"
    )


def test_unrelated_models_still_use_the_default_cross_model_text_projection():
    message = {**_assistant("gpt-x", "openai-responses"), "provider": "openai"}
    model = ReplayModel("openai", "openai-responses", "gpt-y")
    for transform in (transform_provider_messages, transform_transport_messages):
        assert transform([message], model)[0]["content"] == [
            {"type": "text", "text": "  synthetic marker\r\n  "},
            {"type": "text", "text": "Visible answer."},
        ]
