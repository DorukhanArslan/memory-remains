"""Finishing one claimed occurrence must preserve edits without sending it twice."""

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.automation import AutomationJob, FileAutomationStore, record_automation_job_run
from memory_remains.automation_reply import resolve_automation_reply

NOW = 1_790_000_000_000
MINUTE = 60_000
KEY = "agent:main:main"


def _job(kind, *, delete=False):
    stamp = datetime.fromtimestamp(NOW / 1000, tz=timezone.utc).isoformat()
    schedule = {
        "every": None,
        "at": {"kind": "at", "at": stamp},
        "cron": {"kind": "cron", "expr": "* * * * *", "tz": "UTC", "staggerMs": 0},
    }[kind]
    return AutomationJob(
        id="check", name="calendar", agent_id="main", text="", declaration_key="check",
        every_ms=MINUTE if schedule is None else None, calendar_schedule=schedule,
        next_run_at_ms=NOW, created_at_ms=NOW - MINUTE, updated_at_ms=NOW - MINUTE,
        session_target=f"session:{KEY}", agent_turn={"kind": "agentTurn", "message": "Check."},
        options={"sessionKey": KEY, "delivery": {"mode": "announce"}, "deleteAfterRun": delete},
    )


def _edit(store, **changes):
    current, = store.list_jobs()
    updated = replace(current, updated_at_ms=NOW + 1, **changes)
    store.save_jobs([updated], expected_jobs=[(current, updated)])


@pytest.mark.parametrize("field", ["name", "description", "display_name", "updated_at_ms"])
@pytest.mark.parametrize("phase", ["reply", "send"])
def test_metadata_edit_during_callback_cannot_send_the_same_slot_again(tmp_path, field, phase):
    clock = NOW - MINUTE
    session = SessionState.new(session_key=KEY, session_id="local")
    other = FileAutomationStore(tmp_path)
    calls, sent = [], []

    def edit():
        if len(calls) == 1:
            _edit(other, **({field: "Updated"} if field != "updated_at_ms" else {}))

    def reply(turn):
        calls.append(turn.started_at_ms)
        if phase == "reply":
            edit()
        return "An alert."

    def send(text):
        sent.append(text)
        if phase == "send":
            edit()

    with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
        worker = kit.heartbeat_scheduler(session, reply=reply, send=send)
        try:
            job = worker.schedule("check", "Check now.", every="1m")
            clock = job.next_run_at_ms
            worker._check()
            worker._check()
            assert calls == [NOW]
            assert sent == ["An alert."]
            reopened = FileAutomationStore(tmp_path)
            saved, = reopened.list_jobs()
            receipt, = reopened.list_session_job_runs("main", KEY, job.id)
            assert receipt["delivered"] and receipt["runAtMs"] == NOW
            assert saved.next_run_at_ms == receipt["nextRunAtMs"] == NOW + MINUTE
            assert saved.running_at_ms is None and "runningReceiptId" not in saved.runtime_state
            if field != "updated_at_ms":
                assert getattr(saved, field) == "Updated"
            clock += MINUTE
            worker._check()
            assert calls == [NOW, NOW + MINUTE] and sent == ["An alert."] * 2
        finally:
            worker.close()


@pytest.mark.parametrize("method", ["session", "claimed"])
@pytest.mark.parametrize("kind", ["every", "cron", "at"])
@pytest.mark.parametrize("status", ["ok", "error"])
def test_settlement_after_independent_edit_matches_the_admitted_schedule(tmp_path, method, kind, status):
    store = FileAutomationStore(tmp_path)
    store.save_jobs([_job(kind)])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    assert isinstance(claim, AutomationJob)
    other = FileAutomationStore(tmp_path)
    _edit(other, description="Keep", runtime_state={**claim.runtime_state, "hostNote": "survives"})
    done = record_automation_job_run(
        claim, started_at_ms=NOW, ended_at_ms=NOW + 2, status=status,
    )
    if method == "session":
        reply = resolve_automation_reply("Hello", error="Check failed" if status == "error" else None)
        store.complete_session_job(claim, reply, ended_at_ms=NOW + 2)
    else:
        store.complete_claimed_job(claim, done)
    reopened = FileAutomationStore(tmp_path)
    saved, = reopened.list_jobs()
    assert saved.description == "Keep" and saved.runtime_state["hostNote"] == "survives"
    assert saved.runtime_state["lastRunStatus"] == status
    assert (saved.enabled, saved.next_run_at_ms) == (done.enabled, done.next_run_at_ms)
    assert reopened.claim_session_job("main", KEY, "check", NOW + 3) == "not-due"
    assert not store.complete_claimed_job(claim, done)
    receipt, = reopened.list_session_job_runs("main", KEY, "check")
    assert receipt["status"] == status


@pytest.mark.parametrize("scenario", ["disabled", "new-next", "new-interval", "anchor", "marker"])
def test_new_schedule_owns_its_next_slot_even_if_it_uses_the_old_timestamp(tmp_path, scenario):
    store = FileAutomationStore(tmp_path)
    store.save_jobs([_job("every")])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    other = FileAutomationStore(tmp_path)
    changes = {
        "disabled": {"enabled": False, "next_run_at_ms": None},
        "new-next": {"next_run_at_ms": NOW + 7_000},
        "new-interval": {"every_ms": 3 * MINUTE},
        "anchor": {"anchor_ms": NOW},
        "marker": {"runtime_state": {**claim.runtime_state, "runningScheduleChangeId": "fresh"}},
    }[scenario]
    _edit(other, **changes)
    updated, = other.list_jobs()
    store.complete_session_job(claim, resolve_automation_reply("Hello"), ended_at_ms=NOW + 2)
    saved, = FileAutomationStore(tmp_path).list_jobs()
    assert (saved.enabled, saved.next_run_at_ms) == (updated.enabled, updated.next_run_at_ms)
    assert (saved.every_ms, saved.anchor_ms) == (updated.every_ms, updated.anchor_ms)
    assert saved.running_at_ms is None and "runningReceiptId" not in saved.runtime_state
    assert "runningScheduleChangeId" not in saved.runtime_state


@pytest.mark.parametrize("delete", [False, True])
def test_one_shot_settles_once_with_its_current_retention_choice(tmp_path, delete):
    store = FileAutomationStore(tmp_path)
    store.save_jobs([_job("at", delete=not delete)])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    other = FileAutomationStore(tmp_path)
    _edit(other, options={**claim.options, "deleteAfterRun": delete})
    store.complete_session_job(claim, resolve_automation_reply("Done"), ended_at_ms=NOW + 2)
    saved = other.list_jobs()
    if delete:
        assert saved == []
    else:
        assert len(saved) == 1 and not saved[0].enabled and saved[0].next_run_at_ms is None
    receipt, = other.list_session_job_runs("main", KEY, "check")
    assert receipt["status"] == "ok"


@pytest.mark.parametrize("edited", ["disable", "reschedule", "change-calendar", "pacing", "trigger"])
def test_a_replaced_one_shot_is_not_removed_by_the_previous_occurrence(tmp_path, edited):
    store = FileAutomationStore(tmp_path)
    store.save_jobs([_job("at", delete=True)])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    other = FileAutomationStore(tmp_path)
    changes = {
        "disable": {"enabled": False, "next_run_at_ms": None},
        "reschedule": {"next_run_at_ms": NOW + MINUTE},
        "change-calendar": {"calendar_schedule": {"kind": "at", "at": "2027-01-01T00:00:00Z"}},
        "pacing": {"options": {**claim.options, "pacing": {"min": "1m"}}},
        "trigger": {"options": {**claim.options, "trigger": {"kind": "script"}}},
    }[edited]
    _edit(other, **changes)
    changed, = other.list_jobs()
    assert not store.complete_session_job(claim, resolve_automation_reply("Done"), ended_at_ms=NOW + 2)
    saved, = other.list_jobs()
    assert saved.enabled == changed.enabled and saved.next_run_at_ms == changed.next_run_at_ms
    assert saved.calendar_schedule == changed.calendar_schedule and saved.options == changed.options
    receipt, = other.list_session_job_runs("main", KEY, "check")
    assert receipt.get("nextRunAtMs") == changed.next_run_at_ms


def test_retry_after_metadata_edit_commits_one_receipt_and_no_second_alert(tmp_path, monkeypatch):
    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    other = FileAutomationStore(tmp_path)
    session = SessionState.new(session_key=KEY, session_id="local")
    attempts, sent = [], []
    complete = store.complete_session_job

    def retry(claim, reply, **kwargs):
        attempts.append(claim.runtime_state["runningReceiptId"])
        if len(attempts) == 1:
            _edit(other, description="During settlement")
            raise OSError("Temporary storage issue")
        return complete(claim, reply, **kwargs)

    monkeypatch.setattr(store, "complete_session_job", retry)
    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        worker = kit.heartbeat_scheduler(session, reply=lambda _: "Ready.", send=sent.append)
        try:
            job = worker.schedule("report", "Check.", every="1m")
            clock = NOW
            worker._check()
            worker._check()
        finally:
            worker.close()
    receipt, = other.list_session_job_runs("main", KEY, job.id)
    assert attempts == [receipt["runId"]] * 2 and sent == ["Ready."]
    current, = other.list_jobs()
    assert current.next_run_at_ms == NOW + MINUTE and current.description == "During settlement"


@pytest.mark.parametrize("kind", ["every", "cron", "at"])
@pytest.mark.parametrize(
    "before, after, same",
    [
        ({"min": "1m"}, {"min": "60s"}, True),
        ({"max": "1h30m"}, {"max": " 90m "}, True),
        ({"min": "0.5s", "max": "5m"}, {"min": "500", "max": "300s"}, True),
        ({"min": "1m"}, {"min": "2m"}, False),
        ({"min": "1m"}, {"max": "60s"}, False),
        ({"min": "1m"}, {"min": "0s"}, False),
        ({"min": "1m"}, {"min": "bad"}, False),
        ({"min": "2m", "max": "1m"}, {"min": "120s", "max": "60s"}, False),
    ],
)
def test_schedule_ownership_compares_pacing_bounds_in_milliseconds(tmp_path, kind, before, after, same):
    job = _job(kind, delete=True)
    store = FileAutomationStore(tmp_path)
    store.save_jobs([replace(job, options={**job.options, "pacing": before})])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    other = FileAutomationStore(tmp_path)
    _edit(other, options={**claim.options, "pacing": after})
    store.complete_session_job(claim, resolve_automation_reply("Done"), ended_at_ms=NOW + 2)
    receipt, = other.list_session_job_runs("main", KEY, "check")
    if same and kind == "at":
        assert other.list_jobs() == [] and receipt.get("nextRunAtMs") is None
        return
    saved, = other.list_jobs()
    assert saved.options["pacing"] == after
    assert receipt["nextRunAtMs"] == saved.next_run_at_ms
    if same:
        assert saved.next_run_at_ms > NOW
        assert other.claim_session_job("main", KEY, "check", NOW) == "not-due"
    else:
        assert saved.next_run_at_ms == NOW


@pytest.mark.parametrize(
    "changes, same",
    [
        ({"expr": "  * * * * *  "}, True),
        ({"tz": " UTC "}, True),
        ({"note": "Calendar note"}, True),
        ({"tz": "Europe/Istanbul"}, False),
        ({"expr": "0 * * * *"}, False),
        ({"staggerMs": 5_000}, False),
    ],
)
def test_calendar_identity_respects_actual_schedule_changes(tmp_path, changes, same):
    store = FileAutomationStore(tmp_path)
    store.save_jobs([_job("cron")])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    calendar = {**claim.calendar_schedule, **changes}
    _edit(FileAutomationStore(tmp_path), calendar_schedule=calendar)
    done = record_automation_job_run(claim, started_at_ms=NOW, ended_at_ms=NOW + 2)
    store.complete_claimed_job(claim, done)
    reopened = FileAutomationStore(tmp_path)
    saved, = reopened.list_jobs()
    assert saved.calendar_schedule == calendar
    assert saved.next_run_at_ms == (done.next_run_at_ms if same else NOW)
    assert (reopened.claim_session_job("main", KEY, "check", NOW) == "not-due") == same


def test_calendar_identity_distinguishes_explicit_stagger_from_default():
    from memory_remains.automation import _owns_claimed_slot, assert_automation_jobs_can_persist

    job = _job("cron")
    raw = job.to_json()
    raw["schedule"]["staggerMs"] = "0"
    edited = AutomationJob.from_json(raw)
    assert _owns_claimed_slot(job, edited)
    # Comparing a host input does not expand the accepted file-store schema.
    with pytest.raises(ValueError):
        assert_automation_jobs_can_persist([edited])
    del raw["schedule"]["staggerMs"]
    assert not _owns_claimed_slot(job, AutomationJob.from_json(raw))


@pytest.mark.parametrize("method", ["session", "claimed"])
@pytest.mark.parametrize("reschedule", [True, False])
@pytest.mark.parametrize("status", ["ok", "error"])
def test_edited_job_records_only_the_current_run_diagnostics(tmp_path, method, reschedule, status):
    initial = {
        "lastError": "Previous failure", "lastErrorReason": "stale", "lastDiagnostics": ["old"],
        "lastDiagnosticSummary": "Previous attempt", "lastFailureAlertAtMs": NOW - MINUTE,
    }
    store = FileAutomationStore(tmp_path)
    store.save_jobs([replace(_job("every"), runtime_state=initial)])
    claim = store.claim_session_job("main", KEY, "check", NOW)
    other = FileAutomationStore(tmp_path)
    _edit(other, name="Updated", next_run_at_ms=NOW + MINUTE * 3 if reschedule else NOW)
    error = "Current failure" if status == "error" else None
    reply = resolve_automation_reply("Done", error=error)
    expected = record_automation_job_run(
        claim, started_at_ms=NOW, ended_at_ms=NOW + 2, status=status,
        error=reply.summary if method == "session" and error else error,
    )
    if method == "session":
        store.complete_session_job(claim, reply, ended_at_ms=NOW + 2)
    else:
        store.complete_claimed_job(claim, expected)
    saved, = other.list_jobs()
    assert saved.name == "Updated" and saved.runtime_state["lastRunStatus"] == status
    assert {k: saved.runtime_state[k] for k in initial if k in saved.runtime_state} == {
        k: expected.runtime_state[k] for k in initial if k in expected.runtime_state
    }
