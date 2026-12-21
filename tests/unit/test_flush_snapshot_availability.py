"""A next prompt requires a known context before it can cross the pressure threshold."""

from copy import deepcopy

import pytest

from memory_remains.host import TurnUsage
from memory_remains.memory_flush import build_memory_flush_plan, resolve_memory_flush_runtime_accounting
from tests.unit.test_flush_runtime_accounting import NOW, event, fresh, kit, session

PROMPT = "a" * 96  # 24 tokens, exactly the threshold for this 64-token window.
OLD = [event({"input": 33, "output": 2})]


@pytest.mark.parametrize("size", [92, 96, 100])
@pytest.mark.parametrize("entry", [
    {}, fresh(totalTokensFresh=False), fresh(totalTokensVersion=1),
    fresh(totalTokensFresh=None), fresh(totalTokens="24"),
])
def test_unknown_context_ignores_the_prompt_alone_and_stale_history(entry, size):
    plan = build_memory_flush_plan(workspace_dir=None, now_ms=NOW, context_window_tokens=64)
    original = deepcopy((entry, OLD))
    result = resolve_memory_flush_runtime_accounting(
        entry=entry, plan=plan, context_window_tokens=64, transcript_usage_available=False,
        transcript_events=OLD, prompt_for_estimate="a" * size,
    )
    assert not result.read_transcript_usage and result.transcript_prompt_tokens is None
    assert result.prompt_token_estimate == size // 4
    assert result.decision.reason == "missing_tokens" and result.decision.total_tokens is None
    assert not result.decision.should_flush and result.decision.threshold == 24
    assert result.entry == entry and original == (entry, OLD)


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
@pytest.mark.parametrize("available,events,messages,expected", [
    (False, None, (), None),
    (False, (), (), None),
    (False, OLD, (), None),
    (False, None, ({"role": "user", "content": "four"},), None),
    (True, (), (), 24),
    (True, None, (), 24),
    (True, [event(role="user", text="four")], (), 25),
    (True, None, ({"role": "user", "content": "four"},), 25),
])
def test_host_distinguishes_missing_empty_and_populated_context(tmp_path, method, available, events, messages, expected):
    state = session()
    with kit(tmp_path) as host:
        extra = {"usage": None} if method == "after_turn" else {}
        record = getattr(host, method)(
            state, transcript=messages, transcript_events=events, context_window_tokens=64,
            transcript_usage_available=available, prompt_for_estimate=PROMPT, **extra,
        )
        assert record.flush_decision.total_tokens == expected
        assert record.flush_decision.should_flush is (expected is not None)
        # after_turn records that usage was missing, whereas prepare_flush
        # must preserve the supplied metadata exactly.
        assert record.session == (session({"totalTokensFresh": False}) if method == "after_turn" else state)
        assert (record.flush is not None) is (expected is not None)
        if record.flush:
            assert record.flush.complete(record.session, cancelled=True).cancelled
        else:
            assert record.flush_failure is None
            assert not list((tmp_path / "memory").glob("*.md"))


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
@pytest.mark.parametrize("total,projected", [(0, 0), (2, 26), (24, 48)])
def test_current_usage_is_independent_of_transcript_availability(tmp_path, method, total, projected):
    with kit(tmp_path) as host:
        state = session(fresh(total))
        extra = {"usage": TurnUsage(total, 0)} if method == "after_turn" else {}
        record = getattr(host, method)(
            state, transcript=(), transcript_events=OLD, context_window_tokens=64,
            transcript_usage_available=False, prompt_for_estimate=PROMPT, **extra,
        )
        # A newly reported zero prompt marks the previous snapshot stale.
        expected = None if method == "after_turn" and total == 0 else projected
        assert record.flush_decision.total_tokens == expected
        assert (record.flush is not None) is (total > 0)
        if record.flush:
            assert record.flush.reason == "token_threshold"
            record.flush.complete(record.session, cancelled=True)


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
def test_independent_byte_measurement_keeps_cycle_and_reset_guards(tmp_path, method):
    with kit(tmp_path, flush_config={"forceFlushTranscriptBytes": 2048}) as host:
        extra = {"usage": None} if method == "after_turn" else {}
        state = session()
        options = dict(transcript=(), transcript_usage_available=False, context_window_tokens=64,
                       transcript_bytes=2048, prompt_for_estimate=PROMPT, **extra)
        record = getattr(host, method)(state, **options)
        assert record.flush.reason == "transcript_size" and not record.flush_decision.token_gate
        done = record.flush.complete(record.session).session
        assert getattr(host, method)(done, **options).flush_decision.reason == "already_flushed"

        def reset():
            raise RuntimeError("The session changed during the read")

        with pytest.raises(RuntimeError, match="session changed"):
            getattr(host, method)(state, assert_current=reset, **options)
        assert "memoryFlush" not in state.entry


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true", [], {}])
def test_unavailable_state_requires_a_real_boolean_before_target_creation(tmp_path, value):
    with kit(tmp_path) as host:
        with pytest.raises(ValueError, match="transcript_usage_available must be a boolean"):
            host.prepare_flush(session(), transcript_usage_available=value, prompt_for_estimate=PROMPT,
                               context_window_tokens=64)
    assert not list((tmp_path / "memory").glob("*.md"))


def test_readable_empty_remains_the_default(tmp_path):
    with kit(tmp_path) as host:
        record = host.prepare_flush(session(), context_window_tokens=64, prompt_for_estimate=PROMPT)
        assert record.flush.reason == "token_threshold"
        assert record.flush_decision.total_tokens == 24
        assert record.flush.complete(record.session, cancelled=True).cancelled


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
@pytest.mark.parametrize("source", ["events", "visible"])
def test_unavailable_snapshot_is_never_read_for_usage(tmp_path, method, source):
    class Unavailable:
        def __iter__(self):
            raise AssertionError("attempted to consume a stale iterator")

    with kit(tmp_path) as host:
        extra = {"usage": None} if method == "after_turn" else {}
        record = getattr(host, method)(
            session(), transcript=Unavailable() if source == "visible" else (),
            transcript_events=Unavailable() if source == "events" else None,
            context_window_tokens=64, transcript_usage_available=False,
            prompt_for_estimate=PROMPT, **extra,
        )
        assert not record.flush and record.flush_decision.reason == "missing_tokens"


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
def test_lost_authority_after_admission_blocks_writes_even_with_known_usage(tmp_path, method):
    current = True

    def check_current():
        if not current:
            raise RuntimeError("The original session has been reset")

    with kit(tmp_path) as host:
        extra = {"usage": TurnUsage(24, 0)} if method == "after_turn" else {}
        record = getattr(host, method)(
            session(fresh(24)), transcript=(), transcript_usage_available=False,
            context_window_tokens=64, assert_current=check_current, **extra,
        )
        assert record.flush.reason == "token_threshold"
        current = False
        args = {"path": record.flush.target, "content": "No stale write.\n"}
        with pytest.raises(RuntimeError, match="has been reset"):
            record.flush.dispatch("write", args)
        assert (tmp_path / record.flush.target).read_bytes() == b""


@pytest.mark.parametrize("method", ["after_turn", "prepare_flush"])
@pytest.mark.parametrize("policy,reason", [
    ("readonly", "runtime_skip:not_writable"),
    ("heartbeat", "runtime_skip:heartbeat"),
    ("private", "runtime_skip:incognito"),
    ("cli", "runtime_skip:cli"),
    ("disabled", "disabled"),
])
def test_unavailable_usage_never_lifts_host_guards(tmp_path, method, policy, reason):
    config = {"enabled": policy != "disabled", "forceFlushTranscriptBytes": 2048}
    with kit(tmp_path, flush_config=config) as host:
        state = session(fresh(24, incognito=policy == "private"), kind="heartbeat" if policy == "heartbeat" else "main")
        extra = {"usage": TurnUsage(24, 0)} if method == "after_turn" else {}
        record = getattr(host, method)(
            state, transcript=(), transcript_usage_available=False, transcript_bytes=2048,
            memory_flush_writable=policy != "readonly", is_cli=policy == "cli",
            context_window_tokens=64, **extra,
        )
        assert record.flush_decision.reason == reason
        assert not record.flush and record.flush_failure is None
        assert not list((tmp_path / "memory").glob("*.md"))
