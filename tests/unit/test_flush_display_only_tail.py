"""A display-only transcript event must never displace a provider usage sample."""

from copy import deepcopy

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.flush_token_estimation import estimate_flush_messages_tokens
from memory_remains.host import HostKit, SessionState
from memory_remains.memory_flush import (
    build_memory_flush_plan,
    resolve_memory_flush_runtime_accounting,
)
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_context import (
    iterate_session_context_messages,
    project_session_entry_message,
)
from memory_remains.session_context_window import iterate_session_context_entries

NOW = 1_790_375_400_000
WINDOW = 100_000


def message(role, content, **fields):
    return {"type": "message", "message": {"role": role, "content": content, **fields}}


def activity(kind="message", **fields):
    data = {
        "customType": "tool-activity",
        "display": True,
        "excludeFromContext": True,
        **fields,
    }
    if kind == "custom_message":
        return {"type": kind, "content": "completed", "timestamp": "2026-09-01T00:00:00Z", **data}
    return message("custom", "completed", **data)


def usage():
    return message("assistant", "small answer", usage={"input": 90_000, "output": 2_000})


def account(events):
    plan = build_memory_flush_plan(workspace_dir=None, now_ms=NOW, context_window_tokens=WINDOW)
    return resolve_memory_flush_runtime_accounting(
        entry={"totalTokensFresh": False}, plan=plan, context_window_tokens=WINDOW,
        transcript_events=events,
    )


@pytest.mark.parametrize("count", [0, 510, 511, 513])
def test_catalog_activity_preserves_pressure_from_usage_and_followup(tmp_path, count):
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite", clock_ms=lambda: NOW)
    key, sid = "agent:main:main", "s1"
    state = SessionState(session_key=key, session_id=sid,
                         entry={"sessionId": sid, "totalTokensFresh": False})
    catalog.upsert_session(key, dict(state.entry))
    events = [usage(), *(activity() for _ in range(count)),
              message("user", "moderate follow-up " + "x" * 36_000)]
    catalog.append_events(sid, events, session_key=key)
    snapshot = catalog.read_continuation(sid, session_key=key)
    assert len(snapshot["context"]["messages"]) == 2
    assert len(snapshot["visibleEvents"]) == count + 2

    root = tmp_path / "workspace"
    config = MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
    with HostKit.open(root, config=config, session_catalog=catalog, now_ms=lambda: NOW) as kit:
        # HostSessionRunner passes both projections to the kit.
        result = kit.prepare_flush(
            state,
            transcript=snapshot["context"]["messages"],
            transcript_events=snapshot["visibleEvents"],
            context_window_tokens=WINDOW,
        )
    assert result.flush_decision.total_tokens == 101_005
    assert result.flush_decision.should_flush and result.flush is not None
    assert result.session == state
    assert catalog.read_continuation(sid, session_key=key) == snapshot


@pytest.mark.parametrize("kind", ["message", "custom_message"])
@pytest.mark.parametrize("length", [511, 512])
def test_only_eligible_events_consume_the_512_slots(kind, length):
    events = [usage()]
    for _ in range(length):
        events.extend([message("user", "x"), activity(kind)])
    before = deepcopy(events)
    result = account(events)
    assert result.decision.total_tokens == (92_511 if length == 511 else 512)
    assert events == before


@pytest.mark.parametrize("kind", ["message", "custom_message"])
@pytest.mark.parametrize("hidden_usage", [
    {"input": 1},
    {"contextUsage": {"state": "unavailable"}},
])
def test_excluded_usage_cannot_replace_or_invalidate_an_eligible_sample(kind, hidden_usage):
    result = account([usage(), activity(kind, usage=hidden_usage)])
    assert result.decision.total_tokens == 92_000


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_eligibility_requires_explicit_boolean_exclusion(value):
    result = account([usage(), activity(excludeFromContext=value, usage={"input": 123})])
    assert result.decision.total_tokens == 123


@pytest.mark.parametrize("boundary", [
    {"type": "reset"},
    {"type": "compaction", "summary": "short", "tokensBefore": 9,
     "timestamp": "2026-09-01T00:00:00Z"},
    message("assistant", "", api="cli", usage={"input": 2}),
    message("assistant", "", usage={"contextUsage": {"state": "unavailable"}}),
])
def test_hidden_rows_cannot_bypass_an_eligible_boundary(boundary):
    result = account([usage(), boundary, activity(usage={"input": 100_000}), message("user", "x")])
    assert result.transcript_output_tokens is None
    assert result.decision.total_tokens == (3 if boundary["type"] == "compaction" else 1)
    assert not result.decision.should_flush


def test_leaf_selection_keeps_the_predecessor_of_an_excluded_navigation_target():
    start = dict(usage(), id="answer", parentId=None)
    hidden = dict(activity(usage={"input": 1}), id="status", parentId="answer")
    other = dict(message("user", "unrelated", usage={"input": 2}), id="side", parentId="answer")
    leaf = {"type": "leaf", "id": "leaf", "targetId": "status", "parentId": None}
    result = account([start, hidden, other, leaf])
    assert result.decision.total_tokens == 92_000


def test_excluded_custom_content_is_absent_when_usage_is_missing():
    events = [activity("custom_message"), message("user", "x")]
    assert account(events).decision.total_tokens == 1


def test_excluded_first_kept_entry_does_not_discard_retained_context():
    first = dict(activity("custom_message"), id="status", parentId=None)
    kept = dict(message("user", "next"), id="keep", parentId="status")
    summary = {
        "type": "compaction", "id": "summary", "parentId": "keep", "summary": "short",
        "tokensBefore": 9, "timestamp": "2026-09-01T00:00:00Z", "firstKeptEntryId": "status",
    }
    assert account([first, kept, summary]).decision.total_tokens == 3


@pytest.mark.parametrize("display", [False, True])
def test_excluded_custom_entry_is_not_projected_or_validated(display):
    event = activity("custom_message", display=display)
    assert project_session_entry_message(event) is None
    # A display-only receipt need not carry a model-message timestamp.
    del event["timestamp"]
    assert project_session_entry_message(event) is None


@pytest.mark.parametrize("flag", [{}, {"excludeFromContext": False}, {"excludeFromContext": None},
                                  {"excludeFromContext": 1}, {"excludeFromContext": "true"}])
def test_visible_custom_entry_requires_no_display_permission(flag):
    event = activity("custom_message", display=False)
    del event["excludeFromContext"]
    event.update(flag)
    projected = project_session_entry_message(event)
    assert projected["content"] == "completed"
    assert list(iterate_session_context_messages([event])) == [projected]
    assert account([event]).decision.total_tokens == 3


def test_hidden_custom_boundary_is_resolved_without_hydrating_its_body():
    hidden = activity("custom_message", id="first", parentId=None)
    kept = dict(message("user", "next"), id="kept", parentId="first")
    summary = {
        "type": "compaction", "id": "summary", "parentId": "kept",
        "firstKeptEntryId": "first", "summary": "short", "tokensBefore": 9,
        "timestamp": "2026-09-01T00:00:00Z",
    }
    entries = [hidden, kept, summary]
    assert [(row["id"], scope) for row, scope in iterate_session_context_entries(entries)] == [
        ("summary", "current"), ("kept", "retained"),
    ]
    reads = []

    def hydrate(row):
        reads.append(row["id"])
        return row

    context = list(iterate_session_context_messages(entries, read_entry=hydrate))
    assert reads == ["summary", "kept"]
    assert [m["role"] for m in context] == ["compactionSummary", "user"]
    assert context[-1] == kept["message"]


def test_custom_exclusion_discovered_during_hydration_is_respected():
    stub = activity("custom_message", excludeFromContext=False)
    hidden = dict(stub, excludeFromContext=True)
    assert list(iterate_session_context_messages([stub], read_entry=lambda row: hidden)) == []


@pytest.mark.parametrize("excluded", [True, False], ids=["excluded", "visible"])
def test_large_custom_entry_agrees_with_model_continuation_and_flush(tmp_path, excluded):
    path = tmp_path / "sessions.sqlite"
    catalog = MemorySessionCatalog(path, clock_ms=lambda: NOW)
    key, sid = "agent:main:main", "s1"
    catalog.upsert_session(key, {"sessionId": sid})
    custom = activity("custom_message", excludeFromContext=excluded)
    custom["content"] = "x" * 320_000
    events = [message("user", "next"), custom]
    before = deepcopy(events)
    catalog.append_events(sid, events, session_key=key)
    reopened = MemorySessionCatalog(path, clock_ms=lambda: NOW)
    snapshot = reopened.read_continuation(sid, session_key=key)
    assert events == before == snapshot["events"] == snapshot["visibleEvents"]
    context, model = snapshot["context"]["messages"], snapshot["llmMessages"]
    assert [row["role"] for row in context] == (["user"] if excluded else ["user", "custom"])
    assert model[0] == events[0]["message"]
    assert len(model) == (1 if excluded else 2)
    if not excluded:
        assert model[1]["role"] == "user"
        assert model[1]["content"] == [{"type": "text", "text": custom["content"]}]
    result = account(snapshot["visibleEvents"])
    assert result.decision.total_tokens == estimate_flush_messages_tokens(model)
    assert result.decision.total_tokens == (1 if excluded else 80_001)
    assert result.decision.should_flush is (not excluded)
    assert reopened.read_continuation(sid, session_key=key) == snapshot


@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("retained", [True, False])
@pytest.mark.parametrize("excluded", [True, False])
def test_flush_estimate_respects_reset_retention_over_ordinary_exclusion(role, retained, excluded):
    body = [{"type": "text", "text": "x" * 320_000}]
    earlier = dict(message(role, body, excludeFromContext=excluded), id="prior", parentId=None)
    reset = {"type": "reset", "id": "reset", "parentId": "prior"}
    if retained:
        reset["firstKeptEntryId"] = "prior"
    hidden = dict(message("user", "y" * 320_000, excludeFromContext=True), id="hidden", parentId="reset")
    current = dict(message("user", "next"), id="new", parentId="hidden")
    events = [earlier, reset, hidden, current]
    before = deepcopy(events)
    context = list(iterate_session_context_messages(events))
    assert [row["role"] for row in context] == ([role, "user"] if retained else ["user"])
    result = account(events)
    assert result.decision.total_tokens == (80_001 if retained else 1)
    assert result.decision.should_flush is retained
    assert events == before


@pytest.mark.parametrize("paired", [True, False])
def test_flush_estimate_counts_only_paired_tool_results_retained_by_reset(paired):
    call = {"type": "toolCall", "id": "call", "name": "read", "arguments": {}}
    assistant = dict(message("assistant", [call]), id="a", parentId=None)
    result = message("toolResult", [{"type": "text", "text": "x" * 320_000}],
                     toolCallId="call" if paired else "orphan", excludeFromContext=True)
    events = [
        assistant, dict(result, id="tool", parentId="a"),
        {"type": "reset", "id": "reset", "parentId": "tool", "firstKeptEntryId": "a"},
    ]
    context = list(iterate_session_context_messages(events))
    assert [m["role"] for m in context] == (["assistant", "toolResult"] if paired else ["assistant"])
    # Tool projection caps the body before estimating it. An explicitly
    # retained result must cost the same as its ordinary visible twin.
    visible = deepcopy(events)
    del visible[1]["message"]["excludeFromContext"]
    total = account(events).decision.total_tokens
    assert total == account(visible).decision.total_tokens
    assert (total > estimate_flush_messages_tokens([assistant["message"]])) is paired
