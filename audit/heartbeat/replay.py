"""Exercise the scheduler, process recovery and a narrow upstream policy projection."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
import json
import multiprocessing
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from threading import Barrier, Event
from unittest.mock import patch

from audit.sources import PIN, ROOT, git, verify
from memory_remains import HostKit, SessionState
from memory_remains.automation import FileAutomationStore, is_job_due
from memory_remains.automation_reply import resolve_automation_reply
from memory_remains.host.agent_activity import busy

NOW = 1_794_182_400_000
MINUTE = 60_000
SESSION = SessionState.new(
    session_key="agent:main:heartbeat", session_id="scheduler", kind="heartbeat"
)
SIBLING = SessionState.new(session_key="agent:main:dm:sibling", session_id="sibling")
ALERT = "The synthetic report is ready."
LIMIT = 15


def require(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def receipt_rows(root, job):
    rows = FileAutomationStore(root).list_session_job_runs("main", SESSION.session_key, job.id)
    require(len({r["runId"] for r in rows}) == len(rows), "Duplicate receipt IDs")
    return [{k: v for k, v in row.items() if k not in {"runId", "jobId"}} for row in rows]


def saved(root):
    [job] = FileAutomationStore(root).list_jobs()
    return job


def schedule(worker):
    return worker.schedule("report", "Check report.", every="1m")


def overlap(root):
    """Two public workers both observe one due job before either obtains its claim."""
    clock = NOW - MINUTE
    barrier = Barrier(2, timeout=LIMIT)
    active, release = Event(), Event()
    calls, sent, probes = [], [], []

    def probe():
        probes.append(clock)
        barrier.wait()
        return False

    def reply(run):
        calls.append(run.started_at_ms)
        active.set()
        require(release.wait(LIMIT), "Timed out holding the winner")
        return ALERT

    with ExitStack() as stack:
        workers = []
        for _ in range(2):
            kit = stack.enter_context(HostKit.open(root, now_ms=lambda: clock))
            worker = kit.heartbeat_scheduler(
                SESSION, reply=reply, send=sent.append, is_agent_busy=probe
            )
            stack.callback(worker.close)
            workers.append(worker)
        first, second = workers
        job = schedule(first)
        require(schedule(second).id == job.id, "Identical registration created a second job")
        clock = NOW
        try:
            first.start()
            second.start()
            require(active.wait(LIMIT), "Neither worker obtained the due slot")
            current = saved(root)
            require(current.running_at_ms == NOW, "No durable running marker")
            store = FileAutomationStore(root)
            competing = store.claim_session_job("main", SESSION.session_key, job.id, NOW)
            require(isinstance(competing, str), "Third claim acquired the same slot")
        finally:
            release.set()
    stale = store.complete_session_job(
        current, resolve_automation_reply(ALERT), ended_at_ms=NOW, delivered=True
    )
    return {
        "externalProbes": probes,
        "replyTimes": calls,
        "sent": sent,
        "competingClaim": competing,
        "staleCompletionAccepted": stale,
        "receipts": receipt_rows(root, job),
        "nextRunAtMs": saved(root).next_run_at_ms,
        "runningSlotEligible": is_job_due(current, NOW),
    }


def activity(root):
    """Run controlled scans through the production admission path, without wall-time sleeps."""
    clock = NOW - MINUTE
    entered, release = Event(), Event()
    calls, sent = [], []

    def external():
        entered.set()
        require(release.wait(LIMIT), "Timed out awaiting foreground activity")
        return False

    def reply(run):
        calls.append(run.started_at_ms)
        return ALERT

    def idle():
        return not busy(root, "main", SESSION.session_key, idle_only=True)

    with HostKit.open(root, now_ms=lambda: clock) as kit, ExitStack() as stack:
        worker = kit.heartbeat_scheduler(
            SESSION, reply=reply, send=sent.append, is_agent_busy=external
        )
        stack.callback(worker.close)
        original = schedule(worker)
        clock = NOW
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(worker._check)
            require(entered.wait(LIMIT), "Missing external probe")
            with kit.agent_activity(SESSION):
                release.set()
                future.result(timeout=LIMIT)
                target = {"jobUnchanged": saved(root) == original, "replyTimes": list(calls)}
        states = [idle()]
        with kit.agent_activity(SIBLING):
            states.append(idle())
            worker._check()
            held = saved(root)
        states.append(idle())
        retry = held.runtime_state["admissionDeferred"]
        before_retry = receipt_rows(root, original)
    clock = NOW + 29_999
    with HostKit.open(root, now_ms=lambda: clock) as kit:
        resumed = kit.heartbeat_scheduler(SESSION, reply=reply, send=sent.append)
        try:
            resumed._check()
            early = list(calls)
            clock += 1
            resumed._check()
            resumed._check()
        finally:
            resumed.close()
    return {
        "targetDuringProbe": target,
        "idle": states,
        "deferred": retry,
        "keptOriginalSlot": held.next_run_at_ms == original.next_run_at_ms == NOW,
        "eligible": [
            is_job_due(original, NOW - 1),
            is_job_due(original, NOW),
            is_job_due(held, NOW + 29_999),
            is_job_due(held, NOW + 30_000),
        ],
        "receiptsBeforeRetry": before_retry,
        "earlyReplies": early,
        "replyTimes": calls,
        "sent": sent,
        "receipts": receipt_rows(root, original),
    }


def failed_completion(root, mode):
    """Fail once or keep storage unavailable until the original worker stops."""
    clock = NOW - MINUTE
    store = FileAutomationStore(root)
    original_save = store._save
    failed = Event()
    sent = []

    def save(data):
        if sent and data.get("runHistory") and (mode != "retry" or not failed.is_set()):
            failed.set()
            raise OSError("Synthetic receipt write failed")
        original_save(data)

    with HostKit.open(root, now_ms=lambda: clock, automation_store=store) as kit:
        worker = kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append)
        job = schedule(worker)
        clock = NOW
        with patch.object(store, "_save", save), worker:
            require(failed.wait(LIMIT), "Did not reach completion persistence")
    pending = saved(root)
    if mode != "retry":
        require(pending.running_at_ms == NOW, "Interrupted receipt is missing")
    observed = pending
    if mode == "reopen":
        clock = NOW + 1000
        with HostKit.open(root, now_ms=lambda: clock) as kit:
            with kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append):
                observed = saved(root)
        [row] = store.list_session_job_runs("main", SESSION.session_key, job.id)
        require(row["runId"] == pending.runtime_state["runningReceiptId"], "Wrong receipt")
    return {
        "sent": sent,
        "receipts": receipt_rows(root, job),
        "sameProcessRunningAtMs": observed.running_at_ms,
        "eligibleOneIntervalLater": is_job_due(observed, NOW + MINUTE),
    }


def recovery(root):
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        retry = pool.submit(failed_completion, root / "retry", "retry").result(timeout=60)
        reopen = pool.submit(failed_completion, root / "reopen", "reopen").result(timeout=60)
        failed = pool.submit(failed_completion, root, "restart").result(timeout=60)
    prior = saved(root)
    clock = NOW + 1000
    sent = []
    with HostKit.open(root, now_ms=lambda: clock) as kit:
        with kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=sent.append):
            repaired = saved(root)
    require(repaired.running_at_ms is None, "Dead process claim was not repaired")
    history = receipt_rows(root, repaired)
    stale = FileAutomationStore(root).complete_session_job(
        prior, resolve_automation_reply(ALERT), ended_at_ms=clock, delivered=True
    )
    status = {
        key: repaired.runtime_state[key]
        for key in (
            "lastRunStatus",
            "lastError",
            "lastDurationMs",
            "lastDelivered",
            "lastDeliveryStatus",
        )
    }
    status.update(lastRunAtMs=repaired.last_run_at_ms, nextRunAtMs=repaired.next_run_at_ms)
    at_restart = list(sent)
    clock = NOW + MINUTE
    delivered = Event()

    def notify(text):
        sent.append(text)
        delivered.set()

    with HostKit.open(root, now_ms=lambda: clock) as kit:
        with kit.heartbeat_scheduler(SESSION, reply=lambda _: ALERT, send=notify):
            require(delivered.wait(LIMIT), "Next recurring slot did not run")
    return {
        "retry": retry,
        "reopen": reopen,
        "failedCompletion": failed,
        "repaired": status,
        "restartReceipts": history,
        "staleCompletionAccepted": stale,
        "replayedAtRestart": at_restart,
        "nextSlotSent": sent,
        "receipts": receipt_rows(root, repaired),
    }


def check(data):
    race, idle, restart = data["overlap"], data["activity"], data["restart"]
    require(race["externalProbes"] == [NOW, NOW], "No simultaneous probes")
    require(race["replyTimes"] == [NOW] and race["sent"] == [ALERT], "Duplicate callback or send")
    require(
        race["competingClaim"] == "already-running" and not race["staleCompletionAccepted"],
        "Duplicate receipt admitted",
    )
    require(
        len(race["receipts"]) == 1
        and race["receipts"][0]["delivered"]
        and race["nextRunAtMs"] == NOW + MINUTE,
        "Invalid overlap history",
    )
    require(
        idle["targetDuringProbe"] == {"jobUnchanged": True, "replyTimes": []},
        "Foreground session lost priority",
    )
    require(
        idle["keptOriginalSlot"] and not idle["receiptsBeforeRetry"] and not idle["earlyReplies"],
        "Busy work consumed the original slot",
    )
    require(
        idle["deferred"]["retryAtMs"] == NOW + 30_000
        and idle["replyTimes"] == [NOW + 30_000]
        and idle["sent"] == [ALERT],
        "Retry timing or count changed",
    )
    for case, status, delivery in (("retry", "ok", "delivered"), ("reopen", "error", "unknown")):
        observed = restart[case]
        require(observed["sent"] == [ALERT], "Duplicate send after settlement failure")
        require(observed["sameProcessRunningAtMs"] is None, "Stranded local claim")
        require(observed["eligibleOneIntervalLater"], "Next interval is blocked")
        [receipt] = observed["receipts"]
        require((receipt["status"], receipt["deliveryStatus"]) == (status, delivery),
                "Invalid local recovery outcome")
    require(restart["failedCompletion"]["sent"] == [ALERT], "Fault did not follow one send")
    require(
        not restart["replayedAtRestart"] and not restart["staleCompletionAccepted"],
        "Interrupted send replayed or stale receipt accepted",
    )
    require(
        restart["nextSlotSent"] == [ALERT]
        and [r["status"] for r in restart["receipts"]] == ["ok", "error"],
        "Unexpected recovery history",
    )


def reference(root, node):
    identity = verify(root, PIN)
    version = subprocess.check_output([node, "--version"], text=True).strip()
    require(version == "v" + PIN["releaseNode"], "Select the release Node version")
    with tempfile.TemporaryDirectory() as home:
        raw = subprocess.check_output(
            [node, "--import=tsx", "--input-type=module"],
            cwd=root,
            input=Path(__file__).with_name("reference.mjs").read_bytes(),
            env={
                "TZ": "UTC",
                "LANG": "C.UTF-8",
                "HOME": home,
                "OPENCLAW_STATE_DIR": home,
                "PATH": str(node.parent) + os.pathsep + os.defpath,
            },
            timeout=300,
        )
    return {k: identity[k] for k in ("tag", "commit", "tree")} | {"node": version}, json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--node", type=Path, default=Path(shutil.which("node") or "node"))
    args = parser.parse_args()
    try:
        require(not git(ROOT, "status", "--porcelain", "--", "memory_remains"), "Dirty SDK")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = {
                "overlap": overlap(root / "race"),
                "activity": activity(root / "busy"),
                "restart": recovery(root / "restart"),
            }
        check(data)
        source, upstream = reference(args.upstream.resolve(), args.node.resolve())
        idle = data["activity"]
        comparisons = {
            "idle": idle["idle"] == upstream["idle"],
            "deferredReason": idle["deferred"]["reason"] == upstream["deferred"]["summary"],
            "allowed": idle["eligible"] + [data["overlap"]["runningSlotEligible"]]
            == upstream["allowed"],
            "repaired": data["restart"]["repaired"] == upstream["repaired"],
        }
        print(
            json.dumps(
                {
                    "sdkCommit": git(ROOT, "rev-parse", "HEAD"),
                    "sdkTree": git(ROOT, "rev-parse", "HEAD:memory_remains"),
                    "python": platform.python_version(),
                    "reference": source,
                    "nowMs": NOW,
                    "upstream": upstream,
                    "sdk": data,
                    "matches": comparisons,
                },
                indent=2,
                allow_nan=False,
            )
        )
        return int(not all(comparisons.values()))
    except (ValueError, RuntimeError, OSError, KeyError, subprocess.SubprocessError) as error:
        print(f"Heartbeat replay failed. {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
