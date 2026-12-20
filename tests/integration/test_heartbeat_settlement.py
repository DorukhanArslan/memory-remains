"""A lost heartbeat receipt must never replay a send or block the next occurrence."""

from concurrent.futures import ThreadPoolExecutor
import multiprocessing
from threading import Event
from unittest.mock import patch

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.automation import FileAutomationStore
from memory_remains.automation_reply import resolve_automation_reply

NOW = 1_794_182_400_000
MINUTE = 60_000
ALERT = "The report is ready."
SESSION = SessionState.new(
    session_key="agent:main:heartbeat", session_id="scheduler", kind="heartbeat"
)


def _saved(root):
    [job] = FileAutomationStore(root).list_jobs()
    return job


def _history(root, job):
    return FileAutomationStore(root).list_session_job_runs("main", SESSION.session_key, job.id)


def _schedule(worker):
    return worker.schedule("report", "Review the report.", every="1m")


@pytest.mark.parametrize("when", ["before-replace", "after-replace"])
@pytest.mark.parametrize("action", ["deliver", "silent", "model-error", "transport-error"])
def test_retry_only_the_receipt_after_a_transient_write_error(tmp_path, when, action):
    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    original = store._save
    attempts, calls, sent = [], [], []

    def save(data):
        nonlocal clock
        if data.get("runHistory"):
            attempts.append(data["runHistory"][-1]["runId"])
            if len(attempts) == 1:
                if when == "after-replace":
                    original(data)
                clock += 500
                raise OSError("Lost completion acknowledgement")
        original(data)

    def reply(run):
        calls.append(run.started_at_ms)
        if action == "model-error":
            raise RuntimeError("Unavailable model")
        return "NO_REPLY" if action == "silent" else ALERT

    def send(text):
        sent.append(text)
        if action == "transport-error":
            raise RuntimeError("Transport error")

    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        worker = kit.heartbeat_scheduler(SESSION, reply=reply, send=send)
        job = _schedule(worker)
        clock = NOW
        with patch.object(store, "_save", save):
            worker._check()
        worker.close()

    [receipt] = _history(tmp_path, job)
    assert calls == [NOW]
    assert sent == ([ALERT] if action in ("deliver", "transport-error") else [])
    assert attempts == [receipt["runId"]] * (2 if when == "before-replace" else 1)
    assert receipt["ts"] == receipt["runAtMs"] == NOW
    assert receipt["status"] == ("error" if action.endswith("-error") else "ok")
    assert (
        receipt["deliveryStatus"]
        == {
            "deliver": "delivered",
            "silent": "not-delivered",
            "model-error": "unknown",
            "transport-error": "not-delivered",
        }[action]
    )
    assert _saved(tmp_path).running_at_ms is None
    assert _saved(tmp_path).next_run_at_ms == NOW + MINUTE


@pytest.mark.parametrize("resume", ["next-scan", "reopen"])
@pytest.mark.parametrize("lost", ["claim", "completion"])
def test_abandoned_worker_in_a_live_process_does_not_block_later_slots(tmp_path, resume, lost):
    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    original = store._save
    calls, sent = [], []

    def fail(data):
        if lost == "claim":
            original(data)
            raise OSError("Claim acknowledgement lost")
        if data.get("runHistory"):
            raise OSError("Storage unavailable")
        original(data)

    def reply(run):
        calls.append(run.started_at_ms)
        return ALERT

    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        worker = kit.heartbeat_scheduler(SESSION, reply=reply, send=sent.append)
        job = _schedule(worker)
        clock = NOW
        with patch.object(store, "_save", fail):
            worker._check()
        pending = _saved(tmp_path)
        assert pending.running_at_ms == NOW and not _history(tmp_path, job)
        clock += 1000
        if resume == "next-scan":
            worker._check()
        worker.close()

    if resume == "reopen":
        with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
            with kit.heartbeat_scheduler(SESSION, reply=reply, send=sent.append):
                assert _saved(tmp_path).running_at_ms is None

    [receipt] = _history(tmp_path, job)
    assert receipt["runId"] == pending.runtime_state["runningReceiptId"]
    assert (receipt["status"], receipt["deliveryStatus"]) == ("error", "unknown")
    assert _saved(tmp_path).next_run_at_ms == NOW + MINUTE
    assert not store.complete_session_job(
        pending, resolve_automation_reply(ALERT), ended_at_ms=clock, delivered=True
    )
    assert calls == ([NOW] if lost == "completion" else [])
    assert sent == ([ALERT] if lost == "completion" else [])
    clock = NOW + MINUTE
    with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
        resumed = kit.heartbeat_scheduler(SESSION, reply=reply, send=sent.append)
        resumed._check()
        resumed._check()
        resumed.close()
    assert calls == ([NOW] if lost == "completion" else []) + [NOW + MINUTE]
    assert sent == [ALERT] * len(calls)
    rows = _history(tmp_path, job)
    assert [row["runAtMs"] for row in rows] == [NOW + MINUTE, NOW]
    assert [row["deliveryStatus"] for row in rows] == ["delivered", "unknown"]


def test_reopening_while_a_local_callback_is_live_cannot_recover_its_claim(tmp_path):
    clock = NOW - MINUTE
    active, release = Event(), Event()
    sent = []

    def reply(run):
        active.set()
        assert release.wait(15)
        return ALERT

    with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
        first = kit.heartbeat_scheduler(SESSION, reply=reply, send=sent.append)
        job = _schedule(first)
        clock = NOW
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(first._check)
            try:
                assert active.wait(15)
                live = _saved(tmp_path)
                with HostKit.open(tmp_path, now_ms=lambda: clock) as other:
                    with other.heartbeat_scheduler(
                        SESSION, reply=lambda _: ALERT, send=sent.append
                    ):
                        assert _saved(tmp_path) == live and not _history(tmp_path, job)
            finally:
                release.set()
            future.result(timeout=15)
        first.close()
    assert sent == [ALERT]
    [receipt] = _history(tmp_path, job)
    assert receipt["runId"] == live.runtime_state["runningReceiptId"]


def _child(root, delivered, release):
    store = FileAutomationStore(root)

    def send(text):
        assert text == ALERT
        with (root / "delivery.log").open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")
        delivered.set()
        assert release.wait(20)

    with HostKit.open(root, automation_store=store, now_ms=lambda: NOW) as kit:
        child = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=send)
        with patch.object(store, "complete_session_job", side_effect=OSError("Save failed")):
            child._check()
        child.close()


def test_process_recovery_does_not_replay_an_unconfirmed_delivery(tmp_path):
    clock = NOW - MINUTE
    sent = []
    with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
        first = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        job = _schedule(first)
        first.close()
        context = multiprocessing.get_context("spawn")
        entered, release = context.Event(), context.Event()
        child = context.Process(target=_child, args=(tmp_path, entered, release))
        child.start()
        try:
            assert entered.wait(20)
            clock = NOW + 1000
            with kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append):
                assert _saved(tmp_path).running_at_ms == NOW
                assert not _history(tmp_path, job)
        finally:
            release.set()
            child.join(20)
            if child.is_alive():
                child.kill()
                child.join()
        assert child.exitcode == 0
        with kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append):
            assert _saved(tmp_path).running_at_ms is None
    assert (tmp_path / "delivery.log").read_text(encoding="utf-8") == ALERT + "\n"
    assert not sent
    [receipt] = _history(tmp_path, job)
    assert receipt["deliveryStatus"] == "unknown"
    assert receipt["nextRunAtMs"] == NOW + MINUTE


@pytest.mark.parametrize("edit", ["pause", "replace"])
def test_receipt_retry_honors_a_concurrent_edit(tmp_path, edit):
    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    complete = store.complete_session_job
    attempts, sent = [], []

    def race(claim, reply, **kwargs):
        attempts.append(claim.runtime_state["runningReceiptId"])
        if len(attempts) == 1:
            if edit == "pause":
                assert worker.set_enabled("report", False)
            else:
                assert worker.cancel("report")
                assert _schedule(worker).id != job.id
            raise OSError("Unavailable storage")
        return complete(claim, reply, **kwargs)

    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        worker = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        job = _schedule(worker)
        clock = NOW
        with patch.object(store, "complete_session_job", race):
            worker._check()
        worker.close()
    current = _saved(tmp_path)
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert sent == [ALERT] and current.running_at_ms is None
    if edit == "replace":
        assert current.id != job.id and current.next_run_at_ms == NOW + MINUTE
        assert not _history(tmp_path, current)
    else:
        assert current.id == job.id and not current.enabled
        [receipt] = _history(tmp_path, current)
        assert receipt["runId"] == attempts[0] and receipt["delivered"]


def test_delivery_remains_reserved_until_the_last_settlement_attempt(tmp_path):
    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    complete = store.complete_session_job
    active, release = Event(), Event()
    attempts, sent = [], []

    def hold(claim, reply, **kwargs):
        attempts.append(claim)
        if len(attempts) == 1:
            raise OSError("Transient failure")
        active.set()
        assert release.wait(15)
        return complete(claim, reply, **kwargs)

    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        first = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        job = _schedule(first)
        clock = NOW
        with patch.object(store, "complete_session_job", hold), first:
            try:
                assert active.wait(5)
                with HostKit.open(tmp_path, now_ms=lambda: clock) as other:
                    with other.heartbeat_scheduler(
                        SESSION, reply=lambda _: ALERT, send=sent.append
                    ):
                        assert _saved(tmp_path) == attempts[0] and not _history(tmp_path, job)
            finally:
                release.set()
    assert sent == [ALERT]
    [receipt] = _history(tmp_path, job)
    assert receipt["runId"] == attempts[0].runtime_state["runningReceiptId"]
    assert receipt["status"] == "ok" and receipt["deliveryStatus"] == "delivered"


@pytest.mark.parametrize("phase", ["model", "delivery"])
def test_intermittent_process_metadata_cannot_release_a_live_worker(tmp_path, phase):
    """Two consecutive reads of this process's start time may disagree."""
    from memory_remains.host import lifecycle

    clock = NOW - MINUTE
    active, release = Event(), Event()
    sent = []

    def pause():
        active.set()
        assert release.wait(15)

    def reply(run):
        if phase == "model":
            pause()
        return ALERT

    def send(message):
        sent.append(message)
        if phase == "delivery":
            pause()

    owner = {**lifecycle._writer_process(), "start": 42}
    with patch.object(lifecycle, "_writer_process", return_value=owner) as identity:
        with HostKit.open(tmp_path, now_ms=lambda: clock) as kit:
            first = kit.heartbeat_scheduler(SESSION, reply=reply, send=send)
            other = kit.heartbeat_scheduler(SESSION, reply=reply, send=send)
            job = _schedule(first)
            clock = NOW
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(first._check)
                try:
                    assert active.wait(15)
                    live = _saved(tmp_path)
                    identity.side_effect = [{**owner, "start": None}, owner]
                    other._check()
                    assert _saved(tmp_path) == live and not _history(tmp_path, job)
                finally:
                    identity.side_effect = None
                    release.set()
                future.result(timeout=15)
            other.close()
            first.close()
    [receipt] = _history(tmp_path, job)
    assert sent == [ALERT]
    assert receipt["runId"] == live.runtime_state["runningReceiptId"]
    assert receipt["deliveryStatus"] == "delivered"


def _forked_worker(root, parent_scope):
    from memory_remains import heartbeat_policy

    sent = []
    with HostKit.open(root, now_ms=lambda: NOW) as kit:
        worker = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        worker._check()
        worker.close()
    assert sent == [ALERT]
    assert heartbeat_policy._EXECUTION_SCOPE != parent_scope
    assert not heartbeat_policy._active_executions


@pytest.mark.skipif("fork" not in multiprocessing.get_all_start_methods(), reason="POSIX fork")
def test_first_child_job_survives_fork_during_a_registry_update(tmp_path):
    from memory_remains import heartbeat_policy

    with HostKit.open(tmp_path, now_ms=lambda: NOW - MINUTE) as kit:
        first = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT)
        job = _schedule(first)
        first.close()
    with heartbeat_policy.heartbeat_execution() as owner:
        child = multiprocessing.get_context("fork").Process(
            target=_forked_worker, args=(tmp_path, owner["scope"])
        )
        with heartbeat_policy._execution_lock:
            child.start()
        child.join(10)
        if child.is_alive():
            child.kill()
            child.join()
        assert child.exitcode == 0
        assert owner["invocation"] in heartbeat_policy._active_executions
    [receipt] = _history(tmp_path, job)
    assert receipt["deliveryStatus"] == "delivered"


@pytest.mark.parametrize("missing", ["start", "boot", "machine", "namespace"])
def test_incomplete_claim_metadata_does_not_block_future_slots(tmp_path, missing):
    from memory_remains.host import lifecycle

    clock = NOW - MINUTE
    store = FileAutomationStore(tmp_path)
    sent = []
    owner = {**lifecycle._writer_process(), "start": 42, "machine": "local", "boot": "one", "namespace": "test"}
    partial = owner.copy()
    partial.pop(missing)
    if missing == "start":
        partial["start"] = None
    with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
        first = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        job = _schedule(first)
        clock = NOW
        with (
            patch.object(lifecycle, "_writer_process", return_value=partial),
            patch.object(store, "complete_session_job", side_effect=OSError("Save failed")),
        ):
            first._check()
        first.close()
    assert _saved(tmp_path).running_at_ms == NOW and sent == [ALERT]
    with patch.object(lifecycle, "_writer_process", return_value=owner):
        with HostKit.open(tmp_path, automation_store=store, now_ms=lambda: clock) as kit:
            resumed = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
            resumed._check()
            assert _saved(tmp_path).running_at_ms is None
            [receipt] = _history(tmp_path, job)
            assert receipt["deliveryStatus"] == "unknown" and sent == [ALERT]
            clock += MINUTE
            resumed._check()
            resumed.close()
    assert sent == [ALERT, ALERT]
