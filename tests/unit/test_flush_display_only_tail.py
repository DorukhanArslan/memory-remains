"""A display-only transcript event must never displace a provider usage sample."""

from copy import deepcopy

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostKit, SessionState
from memory_remains.memory_flush import (
    build_memory_flush_plan,
    resolve_memory_flush_runtime_accounting,
)
from memory_remains.session_catalog import MemorySessionCatalog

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
