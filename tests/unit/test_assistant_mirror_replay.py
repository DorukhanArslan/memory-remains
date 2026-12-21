"""Replay suppresses recognized delivery notices without changing the transcript."""

import asyncio
from copy import deepcopy
import json

import pytest

from memory_remains.compaction_replay import ReplayModel
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import (
    HistoryReplayContext, HostModelResult, HostSessionRunner, RuntimePromptInput, SessionState,
)
from memory_remains.replay_history import normalize_assistant_replay_content
from memory_remains.session_catalog import MemorySessionCatalog


def _block(text):
    return {"type": "text", "text": text}


def _assistant(text, **fields):
    return {"role": "assistant", "content": [_block(text)], "stopReason": "stop", **fields}


def _notice():
    return _assistant(
        "Learned: created deploy.", provider="", model="", idempotencyKey="demo-notice:review-1",
        openclawDeliveryMirror={
            "kind": "plugin-notice", "pluginId": "demo", "type": "changed",
            "data": {"runId": "review-1", "skills": [{"name": "deploy", "action": "created"}]},
        },
    )


@pytest.mark.parametrize("kind", [
    "channel-final", "channel-final-suppressed", "message-tool-source-reply",
    "cron-direct-delivery-context", "subagent-completion-direct", "plugin-notice", "model-fallback",
])
@pytest.mark.parametrize("identity", [
    {}, {"provider": "", "model": ""}, {"provider": "example", "model": "custom"},
])
def test_known_assistant_markers_do_not_need_model_provenance(kind, identity):
    notice = _assistant("receipt", openclawDeliveryMirror={"kind": kind}, **identity)
    user = {"role": "user", "content": "Why?"}
    answer = _assistant("visible model answer")
    source = [user, notice, answer]
    before = deepcopy(source)
    assert normalize_assistant_replay_content(source) == [user, answer]
    assert source == before


def test_legacy_model_and_current_plugin_notice_are_omitted_without_matching_user_text():
    legacy = _assistant(
        "💾 Learned: updated deploy.", provider="openclaw", model="delivery-mirror",
        openclawDeliveryMirror={"kind": "skill-workshop-change"},
    )
    plain = _assistant("Learned: created deploy.")
    assert normalize_assistant_replay_content([legacy, _notice(), plain]) == [plain]


@pytest.mark.parametrize("marker", [
    {}, [], None, True, "plugin-notice", {"kind": []}, {"kind": {}}, {"kind": None},
    {"kind": "unknown"}, {"kind": "skill-workshop-change"}, {"kind": "PLUGIN-NOTICE"},
    {"kind": " plugin-notice"}, {"kind": "plugin-notice "},
])
def test_malformed_and_unknown_markers_keep_ordinary_assistant_identity(marker):
    source = [_assistant("ordinary reply", openclawDeliveryMirror=marker)]
    assert normalize_assistant_replay_content(source) is source


def test_only_the_assistant_envelope_can_mark_a_delivery_notice():
    marker = {"kind": "plugin-notice"}
    source = [
        {"role": "user", "content": "ordinary input", "openclawDeliveryMirror": marker},
        {"role": "toolResult", "content": [_block("tool data")], "openclawDeliveryMirror": marker},
        _assistant("ordinary model text", provider="openclaw", model=["delivery-mirror"]),
        _assistant("notice in metadata", metadata={"openclawDeliveryMirror": marker}),
        {"role": "assistant", "content": [{**_block("ordinary"), "openclawDeliveryMirror": marker}]},
    ]
    assert normalize_assistant_replay_content(source) is source


@pytest.mark.parametrize("identity", [
    {"provider": "openclaw", "model": "gateway-injected"},
    {"openclawDeliveryMirror": {"kind": "channel-final"}},
])
@pytest.mark.parametrize(("content", "flag", "keep"), [
    ([_block("partial answer"), _block("[Response interrupted]")], True, True),
    ([_block("partial answer")], True, True),
    ([_block("[Response interrupted]")], True, False),
    ([_block(" \t\ufeff")], True, False),
    ([{"type": "image", "data": "AA=="}], True, False),
    ([], True, False),
    ("legacy plain text", True, False),
    ([_block("ordinary notice")], 1, False),
    ([_block("ordinary notice")], "true", False),
])
def test_only_stopped_partials_with_streamed_text_reach_replay(identity, content, flag, keep):
    row = {"role": "assistant", "content": content, **identity, "openclawAbort": {"aborted": flag}}
    assert normalize_assistant_replay_content([row]) == ([row] if keep else [])


def test_equal_background_result_and_bare_delivery_receipt_have_different_owners():
    answer = _assistant("Report ready", usage={"output": 1, "totalTokens": 1})
    receipt = _assistant("Report ready", usage={"output": 0, "totalTokens": 0})
    automation = {**receipt, "provider": "openclaw", "model": "automation-result"}
    assert normalize_assistant_replay_content([answer, receipt]) == [answer]
    assert normalize_assistant_replay_content([answer, automation]) == [answer, automation]


def test_reopened_model_request_omits_plugin_notice_without_rewriting_history(tmp_path):
    now = 1_782_217_600_000
    root = tmp_path / "workspace"
    model = ReplayModel("openai", "openai-responses", "gpt-5.4", "https://api.openai.com/v1")
    options = RuntimePromptInput(history_replay=HistoryReplayContext(model))

    def reopen():
        catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=lambda: now)
        return HostSessionRunner.open(
            root, catalog=catalog, session=SessionState.new(
                session_key="agent:main:main", session_id="mirror",
            ),
            config=MemoryConfig(root, flags=FeatureFlags(vector_search=False)),
            seed_bootstrap=False, now_ms=lambda: now,
        )

    async def persist(turn):
        turn.record_message(_notice())
        turn.record_message(_assistant("genuine response", provider=model.provider,
                                       model=model.id, api=model.api))
        return HostModelResult()

    first = reopen()
    assert asyncio.run(first.run_turn("Please check.", execute=persist, prompt_context=options)).ready
    before = first.catalog.read_transcript("mirror").events
    assert "plugin-notice" in json.dumps(before) and "Learned: created deploy." in json.dumps(before)
    projected = []

    async def observe(turn):
        projected.extend([turn.model_request()["messages"], turn.responses_input()])
        return HostModelResult()

    second = reopen()
    assert asyncio.run(second.run_turn("Continue.", execute=observe, prompt_context=options)).ready
    assert second.catalog.read_transcript("mirror").events[:len(before)] == before
    assert len(projected) == 2
    for rows in projected:
        wire = json.dumps(rows)
        assert "genuine response" in wire
        assert "Learned: created deploy." not in wire and "plugin-notice" not in wire
