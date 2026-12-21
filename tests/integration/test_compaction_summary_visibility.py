"""Only the summary callback receives the reduced view of a compaction source."""

import asyncio
from copy import deepcopy
from dataclasses import replace

import pytest

from memory_remains.compaction_replay import (
    ReplayIdentity,
    ReplayModel,
    build_openai_responses_reasoning_replay_metadata,
    capture_openai_responses_compaction,
)
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostSessionRunner, ProviderTurnExecutor, SessionState
from memory_remains.host.provider_overflow import _QueuedAdmissionRecovery
from memory_remains.preemptive_compaction import estimate_message_token_pressure
from memory_remains.replay_repair import SYNTHETIC_MISSING_TOOL_RESULT_DETAIL_KEY as MARKER
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY as SDK,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY as COMPAT,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.transcript_rewrite import TranscriptSessionManager

CLOCK = 1_790_000_000_000
MODEL = ReplayModel("openai", "openai-responses", "example", "https://example.invalid/v1")
OVERFLOW = "the prompt has 17,000 tokens, but the configured context size is 16,000 tokens"
ALTERNATE = replace(SDK, runtime_context_custom_type="alternate-context")


def _custom(kind):
    return {
        "role": "custom",
        "customType": kind,
        "display": False,
        "content": "context",
        "details": {"source": "local"},
        "timestamp": CLOCK,
    }


def _assistant(block):
    return {
        "role": "assistant",
        "provider": MODEL.provider,
        "api": MODEL.api,
        "model": MODEL.id,
        "stopReason": "toolUse" if block["type"] == "toolCall" else "stop",
        "content": [block],
        "timestamp": CLOCK,
        "usage": {"input": 1, "output": 1, "totalTokens": 2, "cacheRead": 0, "cacheWrite": 0},
    }


def _pair(details):
    call = _assistant(
        {
            "type": "toolCall",
            "name": "memory_search",
            "id": "call_1",
            "arguments": {"query": "example"},
        }
    )
    result = {
        "role": "toolResult",
        "toolName": "memory_search",
        "toolCallId": "call_1",
        "content": [{"type": "text", "text": "visible", "details": "part of content"}],
        "details": details,
        "timestamp": CLOCK,
    }
    return call, result


@pytest.mark.parametrize(
    "identity,hidden",
    [
        (SDK, {"memory_remains.runtime-context", "memory_core.runtime-context"}),
        (COMPAT, {"openclaw.runtime-context"}),
        (ALTERNATE, {"alternate-context"}),
    ],
    ids=["sdk-and-legacy", "compatibility", "configured"],
)
@pytest.mark.parametrize("predicted", [False, True], ids=["rejection", "preflight"])
def test_summary_respects_host_identity_and_preserves_original_events(
    tmp_path, identity, hidden, predicted
):
    key, sid = "agent:main:main", "exercise"
    db, root = tmp_path / "catalog.sqlite", tmp_path / "workspace"
    catalog = MemorySessionCatalog(db, clock_ms=lambda: CLOCK)
    catalog.upsert_session(key, {"sessionId": sid, "updatedAt": CLOCK})
    kinds = [
        "memory_remains.runtime-context",
        "memory_core.runtime-context",
        "openclaw.runtime-context",
        "alternate-context",
        "ordinary",
    ]
    call, result = _pair({"diagnostics": [1, 2]})
    rows = [
        {"role": "user", "content": "ask", "timestamp": CLOCK},
        *(_custom(kind) for kind in kinds),
        call,
        result,
    ]
    for _ in range(5):
        rows.extend(
            [
                {"role": "user", "content": "history " * 225, "timestamp": CLOCK},
                _assistant({"type": "text", "text": "answer"}),
            ]
        )
    if predicted:
        # Only a canonical replay checkpoint can trigger preflight recovery.
        item = {"type": "compaction", "encrypted_content": "opaque" * 10_000}
        metadata = build_openai_responses_reasoning_replay_metadata(
            MODEL, ReplayIdentity(session_id=sid)
        )
        capture_openai_responses_compaction(call, item, 0, MODEL, metadata)
        rows.append({"role": "user", "content": "queued prompt", "timestamp": CLOCK})
    for row in rows:
        catalog.append_message(sid, row, session_key=key)
    original = catalog.read_continuation(sid, session_key=key)["events"]
    runner = HostSessionRunner.open(
        root,
        catalog=catalog,
        session=SessionState.new(session_key=key, session_id=sid),
        config=MemoryConfig(
            workspace_dir=root,
            store_path=tmp_path / "index.sqlite",
            flags=FeatureFlags(vector_search=False),
        ),
        identity=identity,
        seed_bootstrap=False,
        flush_config={"enabled": False},
        now_ms=lambda: CLOCK,
    )
    order, summaries = [], []

    async def stream(_request):
        order.append("model")
        if not predicted and len(order) == 1:
            raise RuntimeError(OVERFLOW)
        return _assistant({"type": "text", "text": "done"})

    async def summarize(request):
        order.append("summary")
        summaries.extend(deepcopy(request.messages))
        for msg in request.messages:
            if msg["role"] == "toolResult":
                msg["content"][0]["text"] = "callback edit"
        return "Reviewed earlier turns."

    outcome = asyncio.run(
        runner.run_turn(
            "continue",
            request_id="review",
            execute=ProviderTurnExecutor(MODEL, 16_000, stream, summarize, keep_recent_tokens=280),
        )
    )
    assert not outcome.failures
    assert order == (["summary", "model"] if predicted else ["model", "summary", "model"])
    after = MemorySessionCatalog(db).read_continuation(sid, session_key=key)
    assert after["events"][: len(original)] == original
    assert sum(row.get("type") == "compaction" for row in after["events"]) == 1
    assert [m for m in summaries if m["role"] == "custom"] == [
        _custom(kind) for kind in kinds if kind not in hidden
    ]
    (tool,) = [m for m in summaries if m["role"] == "toolResult"]
    assert "details" not in tool
    assert tool["content"] == result["content"]


def _stage(messages, *, prior=None, retained=1):
    manager = TranscriptSessionManager()
    ids = [manager.append_message(row) for row in messages]
    if prior:
        manager.append_compaction(prior, ids[0], 100)
    original = manager.get_branch()
    staged = _QueuedAdmissionRecovery("test", deepcopy(original))
    summaries = []

    async def summarize(request):
        summaries.append(request)
        return "Reviewed."

    async def unexpected_stream(_request):
        raise AssertionError("unexpected model call")

    executor = ProviderTurnExecutor(
        MODEL,
        16_000,
        unexpected_stream,
        summarize,
        keep_recent_tokens=sum(
            estimate_message_token_pressure(row) for row in messages[-retained:]
        ),
    )
    ok, reason = asyncio.run(
        executor._compact(
            staged,
            foreground="go",
            mid_turn=False,
            allowed_tools={"memory_search"},
        )
    )
    assert ok, reason
    assert staged.entries[:-1] == original
    assert staged.checkpoints[0]["firstKeptEntryId"] == ids[-retained]
    assert staged.read()["context"]["messages"][-retained:] == messages[-retained:]
    return summaries, staged.checkpoints[0]


@pytest.mark.parametrize(
    "details",
    [
        None,
        [],
        "diagnostic",
        {},
        {MARKER: 1},
        {MARKER: False},
        {MARKER: True},
        {MARKER: True, "diagnostics": {"value": 1}},
    ],
)
def test_split_summary_preserves_only_true_synthetic_missing_result_marker(details):
    rows = [
        {"role": "user", "content": "previous"},
        _custom(SDK.runtime_context_custom_type),
        {"role": "user", "content": "current"},
        _custom("memory_core.runtime-context"),
        *_pair(details),
        _assistant({"type": "text", "text": "retained"}),
    ]
    requests, checkpoint = _stage(rows, prior="previous summary")
    assert [r.split_turn for r in requests] == [False, True]
    assert [r.previous_summary for r in requests] == ["previous summary", None]
    assert [m["role"] for r in requests for m in r.messages] == [
        "user",
        "user",
        "assistant",
        "toolResult",
    ]
    tool = requests[-1].messages[-1]
    if isinstance(details, dict) and details.get(MARKER) is True:
        assert tool["details"] == {MARKER: True}
    else:
        assert "details" not in tool
    assert checkpoint["details"]["latestUnresolvedUserRequest"] == "current"


@pytest.mark.parametrize("prior", [None, "existing summary"])
def test_hidden_only_prefix_avoids_empty_summary_call(prior):
    messages = [_custom(SDK.runtime_context_custom_type), {"role": "user", "content": "latest"}]
    requests, checkpoint = _stage(messages, prior=prior)
    assert requests == []
    assert checkpoint["summary"].endswith(prior or "No prior history.")


def test_replay_keeps_runtime_context_and_tool_details_after_the_cut():
    tail = [_custom(SDK.runtime_context_custom_type), *_pair({"diagnostics": [1, 2]})]
    head = [{"role": "user", "content": "previous", "details": {"authored": True}}]
    requests, _ = _stage(head + tail, retained=len(tail))
    assert requests[0].messages == tuple(head)


def test_visible_tool_output_keeps_its_nested_details_and_drops_top_level_metadata():
    call, result = _pair({"diagnostics": [1, 2]})
    requests, _ = _stage([call, result, {"role": "user", "content": "latest"}])
    assert requests[0].messages[1]["content"] == result["content"]
    assert "details" not in requests[0].messages[1]
