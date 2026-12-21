"""Only an admitted recovery may bypass the ordinary pressure threshold."""

import asyncio
from dataclasses import replace

import pytest

from memory_remains.host import SessionState
from tests.unit.test_host_kit_flush import _kit, _session


def _fresh(total=1, **extra):
    return _session(totalTokens=total, totalTokensFresh=True, totalTokensVersion=2, **extra)


@pytest.mark.parametrize(("window", "budget", "effective"), [(128, 64, 64), (64, 128, 64), (64, 64, 64)])
@pytest.mark.parametrize("total", [1, 24])
def test_admitted_recovery_uses_the_smaller_window(tmp_path, window, budget, effective, total):
    session = _fresh(total)
    with _kit(tmp_path) as kit:
        ordinary = kit.prepare_flush(session, context_window_tokens=effective)
        assert ordinary.flush_decision.should_flush == (total == 24)
        if ordinary.flush:
            ordinary.flush.complete(session, cancelled=True)
        result = kit.prepare_flush(
            session,
            context_window_tokens=window,
            recovery_context_token_budget=budget,
        )
        assert result.flush_plan == ordinary.flush_plan
        assert result.flush_decision.token_gate == (total == 24)
        assert result.flush_decision.threshold == 24
        assert result.flush_decision.should_flush and result.flush is not None
        assert result.flush.reason == ("token_threshold" if total == 24 else "recovery")
        assert result.session == session and result.flush_decision.total_tokens == total
        assert result.flush.target == result.flush_plan.relative_path
        completed = result.flush.complete(session)
        repeat = kit.prepare_flush(completed.session, recovery_context_token_budget=64)
        assert repeat.flush is None and repeat.flush_decision.reason == "already_flushed"


@pytest.mark.parametrize(
    "mode",
    [
        "private-key",
        "private-entry",
        "read-only",
        "cli",
        "heartbeat",
        "heartbeat-kind",
        "heartbeat-kind-override",
        "disabled",
        "same-cycle",
    ],
)
def test_recovery_does_not_override_admission_and_cycle_guards(tmp_path, mode):
    session = _fresh()
    options = {}
    if mode == "private-key":
        session = replace(session, session_key="agent:main:dashboard:incognito-test")
    elif mode == "private-entry":
        session = _fresh(incognito=True)
    elif mode == "read-only":
        options["memory_flush_writable"] = False
    elif mode == "cli":
        options["is_cli"] = True
    elif mode == "heartbeat":
        options["is_heartbeat"] = True
    elif mode.startswith("heartbeat-kind"):
        if mode == "heartbeat-kind-override":
            options["is_heartbeat"] = False
        session = SessionState.new(session_key="agent:main:heartbeat", session_id="s1", kind="heartbeat")
    elif mode == "same-cycle":
        session = _fresh(memoryFlush={"kind": "succeeded", "compactionCount": 0})
    with _kit(tmp_path, flush_config={"enabled": mode != "disabled"}) as kit:
        result = kit.prepare_flush(session, recovery_context_token_budget=64, **options)
        assert result.flush is None and not result.flush_decision.should_flush
        assert result.session == session
        assert not list(tmp_path.glob("memory/*.md"))


@pytest.mark.parametrize("invalid", [0, -1, 2.5, True, "64", float("inf"), float("nan")])
def test_invalid_recovery_budget_cannot_create_a_note(tmp_path, invalid):
    with _kit(tmp_path) as kit, pytest.raises(ValueError, match="recovery_context_token_budget"):
        kit.prepare_flush(_fresh(), recovery_context_token_budget=invalid)
    assert not list(tmp_path.glob("memory/*.md"))


def test_missing_usage_still_honors_exhaustion_and_reopens_on_new_cycle(tmp_path):
    with _kit(tmp_path) as kit:
        state = _session(compactionCount=5)
        assert kit.prepare_flush(state).flush is None
        for attempt in range(1, 4):
            record = kit.prepare_flush(state, recovery_context_token_budget=64)
            assert record.flush.reason == "recovery"
            failed = record.flush.complete(state, error=RuntimeError("Synthetic checkpoint failure"))
            assert failed.failure.failure_count == attempt and failed.failure.exhausted == (attempt == 3)
            state = failed.session
        with _kit(tmp_path) as reopened:
            assert reopened.prepare_flush(state, recovery_context_token_budget=64).flush is None
            next_cycle = replace(state, entry={**state.entry, "compactionCount": 6})
            record = reopened.prepare_flush(next_cycle, recovery_context_token_budget=64)
            assert record.flush and record.flush.reason == "recovery"
            assert record.flush.complete(next_cycle).session.entry["memoryFlush"]["compactionCount"] == 6


@pytest.mark.parametrize("zone", ["Pacific/Honolulu", "invalid/timezone", "system"])
def test_recovery_rechecks_the_target_date_at_preparation(tmp_path, zone):
    # 09:59:59 UTC is the last second before midnight in Honolulu.
    before = 1_735_725_599_000
    clock = iter([before])
    with _kit(tmp_path, timezone="Pacific/Honolulu", flush_timezone=zone) as kit:
        kit._clock = lambda: next(clock, before + 1000)
        record = kit.prepare_flush(_fresh(), recovery_context_token_budget=64)
        assert record.flush.target == "memory/2025-01-01.md"
        assert record.flush.target in record.flush_plan.prompt
        assert not (tmp_path / "memory/2024-12-31.md").exists()
        assert record.flush.complete(record.session, cancelled=True).cancelled


def test_recovery_requires_current_authority_through_completion(tmp_path):
    with _kit(tmp_path) as kit:

        def withdrawn():
            raise asyncio.CancelledError("Authority revoked")

        with pytest.raises(asyncio.CancelledError):
            kit.prepare_flush(_fresh(), recovery_context_token_budget=64, assert_current=withdrawn)
        assert not list(tmp_path.glob("memory/*.md"))
        state = _fresh()
        record = kit.prepare_flush(state, recovery_context_token_budget=64)
        request = record.flush
        request.dispatch("write", {"path": request.target, "content": "Keep this single note.\n"})
        result = request.complete(state, cancelled=True)
        assert result.cancelled and result.wrote and "memoryFlush" not in result.session.entry
        assert (tmp_path / request.target).read_bytes() == b"Keep this single note.\n"


def test_lost_acknowledgement_after_recovery_append_does_not_duplicate_text(tmp_path):
    line = "Remember the 09:00 ferry.\r\n"
    state = _fresh()
    with _kit(tmp_path) as kit:
        request = kit.prepare_flush(state, recovery_context_token_budget=64).flush
        target = tmp_path / request.target
        args = {"path": request.target, "content": line}
        assert request.dispatch("write", args)["action"] == "appended"
        failed = request.complete(state, error=ConnectionError("Lost acknowledgement"))
        assert failed.wrote and failed.failure.failure_count == 1
        assert target.read_bytes() == line.encode()
    with _kit(tmp_path) as kit:
        retry = kit.prepare_flush(failed.session, recovery_context_token_budget=64).flush
        assert "Nothing was appended" in retry.dispatch("write", args)["error"]
        assert target.read_bytes() == line.encode()
        settled = retry.complete(failed.session, cancelled=True)
        assert not settled.wrote and settled.session == failed.session


def test_recovery_preserves_the_byte_gate_without_a_usage_anchor(tmp_path):
    with _kit(tmp_path, flush_config={"forceFlushTranscriptBytes": 2048}) as kit:
        record = kit.prepare_flush(_session(), recovery_context_token_budget=64, transcript_bytes=2048)
        assert record.flush.reason == "transcript_size"
        assert record.flush_decision.transcript_size_gate and not record.flush_decision.token_gate
        assert record.flush.complete(record.session).session.entry["memoryFlush"]["kind"] == "succeeded"
