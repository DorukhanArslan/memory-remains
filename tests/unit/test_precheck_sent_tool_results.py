"""Predicted pressure can shrink only the unsent batch in an active session."""

import asyncio
import json
from copy import deepcopy
from threading import Event
from types import SimpleNamespace

import pytest

from memory_remains.compaction_replay import ReplayModel
from memory_remains.host import ProviderTurnExecutor
from memory_remains.preemptive_compaction import (
    estimate_tool_result_reduction_potential,
    should_preemptively_compact_before_prompt,
    truncate_oversized_tool_results_in_session_file,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.tool_result_projection import (
    create_tool_result_prompt_projection_state,
    truncate_oversized_tool_results_in_messages,
)


def _calls(prefix, count):
    return {
        "role": "assistant",
        "content": [
            {"type": "toolCall", "id": f"{prefix}{i}", "name": "read", "arguments": {}}
            for i in range(count)
        ],
    }


def _result(call, size=64_000):
    return {
        "role": "toolResult",
        "toolName": "read",
        "toolCallId": call,
        "content": [{"type": "text", "text": "x" * size}],
    }


def _assistant(text):
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


def _results(messages):
    return {
        row["toolCallId"]: row["content"] for row in messages if row.get("role") == "toolResult"
    }


def _exercise(tmp_path, sent_count, fresh_count, *, rejected=False):
    path = tmp_path / "history.sqlite"
    key, sid = "agent:main:main", "local"
    now = 1_790_000_000_000
    catalog = MemorySessionCatalog(path, clock_ms=lambda: now)
    catalog.upsert_session(key, {"sessionId": sid, "updatedAt": now})
    messages = []

    def record(message):
        catalog.append_message(sid, message, session_key=key)
        messages.append(message)

    if sent_count:
        record({"role": "user", "content": "Read earlier files."})
        record(_calls("old", sent_count))
        for index in range(sent_count):
            record(_result(f"old{index}"))
        record(_assistant("Read the files."))
    record({"role": "user", "content": "Continue."})
    originals = deepcopy(_results(messages))
    requests, observations = [], []

    async def stream(request):
        requests.append(_results(request["messages"]))
        if len(requests) == 1:
            if rejected:
                raise RuntimeError("Context overflow: prompt too large for the model.")
            return _calls("new", fresh_count or 1)
        return _assistant("Done.")

    async def dispatch(call, name, args):
        record(_result(call, 64_000 if fresh_count else 2))

    async def summary(_):
        # Failure must not let the recovery fallback rewrite old results.
        raise RuntimeError("summary unavailable")

    def restore(snapshot):
        messages[:] = snapshot["context"]["messages"]

    runner = SimpleNamespace(
        catalog=catalog, _clock=lambda: now + 1, _cancel_requested=Event(), extra_tools=[]
    )
    turn = SimpleNamespace(
        _runner=runner,
        session=SimpleNamespace(session_key=key, session_id=sid),
        _restore_provider_context=restore,
        turn_id="turn",
        messages=messages,
        model_request=lambda: {"messages": deepcopy(messages), "tools": [], "systemPrompt": ""},
        dispatch_async=dispatch,
        record_message=record,
        _receipts=[],
        _before_overflow_compaction=None,
    )
    executor = ProviderTurnExecutor(
        ReplayModel("openai", "openai-responses", "fixture"),
        64_000,
        stream,
        summary,
        reserve_tokens=8_000,
        mid_turn_precheck=True,
        observe=lambda kind, value: observations.append((kind, value)),
    )
    asyncio.run(executor(turn))
    snapshot = MemorySessionCatalog(path).read_continuation(sid, session_key=key)
    visible = _results(snapshot["context"]["messages"])
    return originals, visible, requests, observations


@pytest.mark.parametrize(("sent_count", "fresh_count"), [(0, 3), (1, 2), (2, 1), (3, 0), (2, 2)])
def test_midturn_preserves_prior_requests_and_reopened_history(tmp_path, sent_count, fresh_count):
    originals, visible, requests, observations = _exercise(tmp_path, sent_count, fresh_count)
    for call, content in originals.items():
        assert visible[call] == content
        assert len(requests[0][call][0]["text"]) == 32_000
    if fresh_count:
        if sent_count + fresh_count == 4:
            assert observations[0] == ("midturn", "compact_then_truncate")
            assert ("truncation", {"count": fresh_count}) in observations
        else:
            assert observations[0] == ("midturn", "truncate_tool_results_only")
        assert observations[-1][1]["kind"] == "completed"
        assert len(requests) == 2
        for call in originals:
            assert requests[1][call] == requests[0][call]
        for i in range(fresh_count):
            assert len(visible[f"new{i}"][0]["text"]) == 16_000
            assert requests[1][f"new{i}"] == visible[f"new{i}"]
    else:
        assert observations[0] == ("midturn", "compact_only")
        assert observations[-1][1]["kind"] == "compaction_failure"
        assert len(requests) == 1
        assert visible["new0"] == _result("new0", 2)["content"]


def test_real_rejection_can_still_recover_consumed_results(tmp_path):
    _, visible, requests, observations = _exercise(tmp_path, 1, 0, rejected=True)
    assert observations[0][0] == "compaction-attempt"
    assert ("truncation", {"count": 1}) in observations
    assert observations[-1][1]["kind"] == "completed"
    assert len(requests[0]["old0"][0]["text"]) == 32_000
    assert len(requests[1]["old0"][0]["text"]) == 16_000
    assert requests[1]["old0"] == visible["old0"]


def test_fitting_request_reports_no_recovery_budget():
    decision = should_preemptively_compact_before_prompt(
        messages=[_calls("new", 1), _result("new0", 6_000)],
        prompt="continue",
        context_token_budget=64_000,
        reserve_tokens=0,
        tool_result_max_chars=2_000,
    )
    assert decision.route == "fits"
    assert decision.tool_result_reducible_chars == 0


@pytest.mark.parametrize("with_assistant", [False, True], ids=["orphan", "consumed"])
def test_no_pending_results_means_compaction_only(with_assistant):
    history = [_result("old")]
    if with_assistant:
        history.append(_assistant("Already read."))
    decision = should_preemptively_compact_before_prompt(
        messages=history, prompt="continue", context_token_budget=8_000, reserve_tokens=0
    )
    assert decision.overflow_tokens > 0
    assert decision.route == "compact_only"
    assert decision.tool_result_reducible_chars == 0
    # Provider rejection remains eligible for unrestricted recovery.
    actual = estimate_tool_result_reduction_potential(messages=history, context_window_tokens=8_000)
    assert actual.max_reducible_chars > 0


def test_aggregate_estimate_counts_old_pressure_but_only_reduces_pending_batch():
    fresh = [
        _calls("new", 2),
        _result("new0", 3_000),
        {"role": "user", "content": "Steering."},
        _result("new1", 3_000),
    ]
    full = [_result("old0"), _assistant("Done."), _result("old1"), *fresh]

    def estimate(history):
        return estimate_tool_result_reduction_potential(
            messages=history,
            context_window_tokens=64_000,
            max_chars_override=8_000,
            aggregate_max_chars_override=4_000,
            preserve_sent_tool_results=True,
        )

    pending, mixed = estimate(fresh), estimate(full)
    assert mixed.tool_result_count == 4
    assert mixed.total_tool_result_chars > pending.total_tool_result_chars
    assert mixed.oversized_count == 0
    assert mixed.aggregate_reducible_chars == pending.aggregate_reducible_chars > 0
    assert estimate(full[:-1]).max_reducible_chars == 0


@pytest.mark.parametrize("fresh", [False, True])
def test_frozen_projection_cannot_authorize_a_precheck_history_edit(tmp_path, fresh):
    sent = [_calls("old", 1), _result("old0", 18_000), _assistant("Seen.")]
    state = create_tool_result_prompt_projection_state()
    projected = truncate_oversized_tool_results_in_messages(
        sent, 64_000, max_chars_override=9_000, projection_state=state
    )
    assert projected.truncated_count == 1
    rows = sent + ([_calls("new", 1), _result("new0", 18_000)] if fresh else [])
    path = tmp_path / "session.jsonl"
    raw = "".join(
        json.dumps(
            {"id": str(i), "parentId": str(i - 1) if i else None, "type": "message", "message": row}
        )
        + "\n"
        for i, row in enumerate(rows)
    ).encode()
    path.write_bytes(raw)
    options = dict(context_window_tokens=64_000, max_chars_override=6_000, projection_state=state)
    predicted = truncate_oversized_tool_results_in_session_file(
        path, **options, preserve_sent_tool_results=True
    )
    assert predicted.truncated_count == int(fresh)
    assert len(predicted.tool_texts[0]) == 18_000
    if fresh:
        assert len(predicted.tool_texts[1]) == 6_000
        assert path.read_bytes().startswith(raw)
    else:
        assert path.read_bytes() == raw
    rejected = truncate_oversized_tool_results_in_session_file(path, **options)
    assert rejected.truncated
    assert len(rejected.tool_texts[0]) == 6_000
