"""Pinned Active Memory cache, circuit and grounding contracts."""

from dataclasses import replace

import pytest


def test_cache_identity_matches_node_and_separates_grants():
    from memory_remains.active_memory.state import (
        build_cache_key,
        build_memory_audience_cache_identity,
    )

    assert build_memory_audience_cache_identity(None) == "none"
    assert (
        build_memory_audience_cache_identity(
            {"kind": "shared", "agentId": "main", "sessionKey": "team", "sessionId": "one"}
        )
        == '["shared","main","team","one"]'
    )
    options = dict(
        query="Flight details?",
        authority_fingerprint="acl-revision",
        memory_audience={"kind": "owner-private", "agentId": "main"},
        memory_slot="memory-core",
        active_project_keys=["z", "b", "a", "b"],
        model_provider_id="local",
        model_id="offline",
        recall_tool_names=["memory_search", "memory_get"],
        resource_scope="workspace",
        agent_id="main",
        session_key="direct",
        session_id="id",
    )
    expected = "main:direct:12946ff83a464fa24775ec8f11dd29b996113db0a02d6eb2b6b7a22a08e1b6c8"
    assert build_cache_key(**options) == expected
    assert (
        build_cache_key(
            **(options | {"active_project_keys": sorted(options["active_project_keys"])})
        )
        == expected
    )
    for key in (
        "query",
        "authority_fingerprint",
        "resource_scope",
        "agent_id",
        "session_key",
        "model_provider_id",
        "model_id",
        "memory_slot",
    ):
        assert build_cache_key(**(options | {key: "different"})) != expected
    assert build_cache_key(**(options | {"memory_audience": None})) != expected
    assert build_cache_key(**(options | {"recall_tool_names": []})) != expected
    assert (
        build_cache_key(
            agent_id="main", query="Coffee?", authority_fingerprint="now", recall_tool_names=[]
        )
        == "main:none:c3122eee4adf7f7ec417f26b4222a89c4e78a5f587b6de1c46ded047ced025b3"
    )


def test_completed_summary_only_is_cacheable_and_private_scope_isolated():
    from memory_remains.active_memory.result import RecallResult
    from memory_remains.active_memory.state import RecallState, should_cache_result
    from memory_remains.privacy import enter_session, leave_session

    state = RecallState()
    good = RecallResult("ok", "Confidential memory.")
    assert should_cache_result(good) and good.summary not in repr(good)
    for status in ("failed", "unavailable", "timeout_partial", "timeout", "no_relevant_memory"):
        bad = replace(good, status=status)
        assert not should_cache_result(bad)
        state.set_cached_result("key", bad, 1000)
        assert state.get_cached_result("key") is None
    assert not should_cache_result(RecallResult("ok"))
    state.set_cached_result("key", good, 1000)
    token = enter_session(True)
    try:
        assert state.get_cached_result("key") is None
        state.set_cached_result("private", good, 1000)
    finally:
        leave_session(token)
    assert state.get_cached_result("private") is None
    assert state.get_cached_result("key") == good
    assert RecallState().get_cached_result("key") is None
    state.clear()
    assert state.get_cached_result("key") is None


def test_cache_expiry_prunes_before_eviction_and_refreshes_writes_only():
    from memory_remains.active_memory.result import RecallResult
    from memory_remains.active_memory.state import RecallState

    now = 0
    state = RecallState(clock_ms=lambda: now, max_entries=2)
    item = RecallResult("ok", "Aisle seats.")
    state.set_cached_result("first", item, 1500)
    state.set_cached_result("second", item, 100)
    now = 100
    state.set_cached_result("third", item, 1500)
    assert state.get_cached_result("first") == item
    assert state.get_cached_result("second") is None
    state.set_cached_result("fourth", item, 1500)
    assert state.get_cached_result("first") is None
    state.set_cached_result("third", item, 200)
    state.set_cached_result("fifth", item, 100)
    assert state.get_cached_result("fourth") is None
    now = 200
    assert state.get_cached_result("third") == item
    assert state.get_cached_result("fifth") is None


def test_timeouts_count_across_cooldowns_and_are_scoped():
    from memory_remains.active_memory.state import RecallState, build_circuit_breaker_key

    now = 0
    state = RecallState(clock_ms=lambda: now, max_entries=2)
    key = build_circuit_breaker_key("main", "local", "fast")
    assert key == "main:local/fast"
    assert build_circuit_breaker_key("main") == "main:unknown/unknown"
    state.record_circuit_breaker_timeout(key)
    assert not state.is_circuit_breaker_open(key, 2, 5000)
    now = 5100
    state.record_circuit_breaker_timeout("peer")
    state.record_circuit_breaker_timeout(key)
    assert state.is_circuit_breaker_open(key, 2, 5000)
    state.record_circuit_breaker_timeout("third")
    assert not state.is_circuit_breaker_open("peer", 1, 5000)
    assert state.is_circuit_breaker_open(key, 2, 5000)
    now += 5000
    assert not state.is_circuit_breaker_open(key, 2, 5000)
    state.record_circuit_breaker_timeout(key)
    assert state.is_circuit_breaker_open(key, 3, 5000)
    state.reset_circuit_breaker(key)
    assert not state.is_circuit_breaker_open(key, 1, 5000)


@pytest.mark.parametrize("empty", ["NONE", "", " No Reply ", "{}", "Model timed out.", "Hey!"])
def test_absent_or_ungrounded_summary_stays_out_of_context(empty):
    from memory_remains.active_memory.result import (
        build_subagent_recall_result,
        build_timeout_recall_result,
    )

    for callback, status in [
        (build_subagent_recall_result, "no_relevant_memory"),
        (build_timeout_recall_result, "timeout"),
    ]:
        for text, usable in [(empty, True), ("Fabricated memory.", False)]:
            result = callback(text, has_usable_memory_result=usable)
            assert result.status == status and result.summary is None


def test_partial_timeout_requires_grounding_and_clean_completion():
    from memory_remains.active_memory.result import (
        build_subagent_recall_result,
        build_timeout_recall_result,
    )

    reply = " User\n   prefers aisle seats. "
    options = dict(max_summary_chars=13, has_usable_memory_result=True, elapsed_ms=19)
    partial = build_timeout_recall_result(reply, **options)
    assert partial.status == "timeout_partial"
    assert partial.summary == "User prefers…" and partial.elapsed_ms == 19
    for flags in [
        {"settled": False},
        {"cleanup_failed": True},
        {"result_status": "failed"},
        {"has_unavailable_memory_search_result": True},
        {"search_error": True},
    ]:
        blocked = build_timeout_recall_result(reply, **options, **flags)
        assert blocked.status == "timeout" and blocked.summary is None
    completed = build_subagent_recall_result(reply, **options, search_error=True)
    assert completed.status == "ok" and completed.summary == partial.summary
    assert build_subagent_recall_result(reply, **options, result_status="failed").status == "failed"
    assert (
        build_subagent_recall_result("NONE", **options, search_error=True).status == "unavailable"
    )


def test_timeout_without_a_model_reply_discards_tool_results():
    from memory_remains.active_memory.result import build_timeout_recall_result

    result = build_timeout_recall_result(has_usable_memory_result=True, elapsed_ms=5000)
    assert result.status == "timeout" and result.summary is None and result.elapsed_ms == 5000


@pytest.mark.parametrize(
    ("tool", "result", "usable", "unavailable"),
    [
        ("memory_search", {"details": {"results": [{"score": 1}]}}, True, False),
        (
            "memory_search",
            {"details": {"results": []}, "content": '{"results":[{}]}'},
            False,
            False,
        ),
        ("memory_search", {"content": '{"results":[{"snippet":'}, True, False),
        ("memory_search", {"details": {"disabled": True, "results": [{}]}}, False, True),
        ("memory_get", {"content": '{"text":"an excerpt"}'}, True, False),
        ("memory_get", {"details": {"text": "   "}}, False, False),
        ("memory_recall", {"content": "Found 2 memories:"}, True, False),
        ("memory_recall", {"details": {"memories": []}}, False, False),
        ("lcm_grep", {"details": {"totalMatches": 1}}, True, False),
        ("lcm_describe", {"details": {"type": "summary", "id": "a"}}, True, False),
        ("lcm_expand_query", {"content": '{"answer":"yes","expandedSummaryCount":2}'}, True, False),
        ("custom", {"content": "A note."}, True, False),
        ("custom", {"content": "A note.", "detailedContent": '{"status":"error"}'}, False, True),
        ("custom", {"content": [], "detailedContent": "A note."}, False, False),
        ("custom", {"detailedContent": "A note.", "details": {"hasResults": False}}, False, False),
        ("custom", {"content": [{"text": "snippet"}, {"text": '{"error":"denied"}'}]}, False, True),
    ],
)
def test_structured_tool_evidence(tool, result, usable, unavailable):
    from memory_remains.active_memory.result import read_memory_tool_result_evidence

    assert read_memory_tool_result_evidence(tool, result, tools_allow=(tool,)) == (
        usable,
        unavailable,
    )
    assert read_memory_tool_result_evidence(tool, result, tools_allow=()) == (False, False)
    assert read_memory_tool_result_evidence(tool, result, tools_allow=(tool,), is_error=True) == (
        False,
        True,
    )
