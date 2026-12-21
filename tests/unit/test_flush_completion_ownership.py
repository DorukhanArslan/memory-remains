"""A detached maintenance result belongs to the session that requested it."""

from dataclasses import replace

import pytest

from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import FlushRequest, HostKit, SessionState, TurnUsage
from memory_remains.session_catalog import MemorySessionCatalog


@pytest.fixture
def kit(tmp_path):
    config = MemoryConfig(tmp_path, agent_id="team", flags=FeatureFlags(vector_search=False))
    memory = Memory.from_workspace(tmp_path, config=config, initialize=False)
    with HostKit(memory, now_ms=lambda: 1_790_375_400_000) as host:
        yield host


def _session(key="agent:team:thread"):
    return SessionState(key, "shared-id", entry={
        "sessionId": "shared-id", "compactionCount": 0,
        "totalTokens": 24, "totalTokensVersion": 2, "totalTokensFresh": True,
    })


@pytest.mark.parametrize("key", ["agent:team:elsewhere", "agent:peer:thread"])
@pytest.mark.parametrize("completion", [{}, {"error": "timeout"}, {"cancelled": True}],
                         ids=["success", "failure", "cancel"])
def test_wrong_owner_cannot_consume_a_completion_or_stamp_another_session(
    tmp_path, kit, key, completion,
):
    owner, other = _session(), _session(key)
    path = tmp_path / "sessions.sqlite"
    agent = key.split(":")[1]
    peer = MemorySessionCatalog(path, agent_id=agent)
    peer.upsert_session(key, other.entry)
    original = peer.get_session_entry(key)
    checks = []
    request = kit.prepare_flush(
        owner, context_window_tokens=64, assert_current=lambda: checks.append("checked")
    ).flush
    request.dispatch("write", {"path": request.target, "content": "One copy.\n"})
    checks.clear()

    with pytest.raises(ValueError, match="session"):
        request.complete(other, **completion)
    assert not checks
    assert MemorySessionCatalog(path, agent_id=agent).get_session_entry(key) == original

    outcome = request.complete(owner, **completion)
    assert outcome.entries == ("One copy.\n",)
    assert (tmp_path / request.target).read_bytes() == b"One copy.\n"
    assert outcome.cancelled == ("cancelled" in completion)
    assert bool(outcome.failure) == ("error" in completion)
    with pytest.raises(RuntimeError, match="already completed"):
        request.complete(owner)

    MemorySessionCatalog(path, agent_id="team").upsert_session(owner.session_key, outcome.session.entry)
    saved = MemorySessionCatalog(path, agent_id="team").get_session_entry(owner.session_key)
    assert MemorySessionCatalog(path, agent_id=agent).get_session_entry(key) == original
    retry = kit.prepare_flush(replace(owner, entry=saved), context_window_tokens=64)
    if not completion:
        assert retry.flush is None
        assert retry.flush_decision.reason == "already_flushed"
    else:
        assert retry.flush is not None
        retry.flush.complete(retry.session, cancelled=True)


@pytest.mark.parametrize(("source", "current"), [
    ("thread", " AGENT:TEAM:THREAD "),
    ("agent:team:thread", "Thread"),
    ("global", "GLOBAL"),
    ("signal:group:AbC", "agent:team:SIGNAL:GROUP:AbC"),
    ("matrix:channel:Room:thread:T", "agent:team:MATRIX:CHANNEL:Room:THREAD:T"),
])
def test_catalog_alias_keeps_the_original_cycle_after_compaction(kit, source, current):
    state = _session(source)
    request = kit.after_turn(state, transcript=(), usage=TurnUsage(176_000, 10)).flush
    advanced = replace(state.after_compaction(tokens_after=24), session_key=current)
    result = request.complete(advanced)
    assert result.session.session_key == current
    assert result.session.entry["compactionCount"] == 1
    assert result.session.entry["memoryFlush"] == {"kind": "succeeded", "compactionCount": 0}
    next_cycle = kit.prepare_flush(result.session, context_window_tokens=64)
    assert next_cycle.flush
    next_cycle.flush.complete(next_cycle.session, cancelled=True)


@pytest.mark.parametrize(("source", "other"), [
    ("thread", "agent:main:thread"),
    ("signal:group:AbC", "signal:group:abc"),
    ("matrix:group:Room:thread:T", "matrix:group:room:thread:T"),
    ("matrix:channel:Room:thread:T", "matrix:channel:Room:thread:t"),
    ("global", "agent:team:global"),
])
def test_shared_targets_with_distinct_catalog_keys_keep_independent_results(kit, source, other):
    first, second = _session(source), _session(other)
    a = kit.request_flush(first, transcript=())
    b = kit.request_flush(second, transcript=())
    with pytest.raises(ValueError, match="session"):
        a.complete(second)
    assert b.complete(second, error="unavailable").failure
    assert a.complete(first).failure is None


def test_recovery_rejects_a_catalog_entry_for_another_generation_before_closing(kit):
    state = _session()
    request = kit.prepare_flush(state, recovery_context_token_budget=64).flush
    current = replace(state, entry={**state.entry, "sessionId": "rotated"})
    with pytest.raises(ValueError, match="session"):
        request.complete(current)
    with pytest.raises(ValueError, match="session"):
        request.complete(replace(state, session_id="rotated"))
    assert request.complete(state).failure is None


@pytest.mark.parametrize("entry", [{}, {"sessionId": None}])
def test_legacy_state_keeps_explicit_identity_when_entry_omits_id(kit, entry):
    owner = _session()
    request = kit.request_flush(owner, transcript=())
    assert request.complete(replace(owner, entry=entry)).failure is None


def test_direct_request_without_a_key_retains_its_id_contract(kit):
    state = _session()
    request = FlushRequest(
        kit.memory, session_id=state.session_id, compaction_count=0, reason="forced",
        target="memory/2026-09-25.md", messages=(),
    )
    with pytest.raises(ValueError, match="session"):
        request.complete(replace(state, session_id="rotated"))
    assert request.complete(state).failure is None
