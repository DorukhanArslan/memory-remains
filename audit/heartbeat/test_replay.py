"""Run the SDK side without Node, a model, a destination or a polling sleep."""

from audit.heartbeat.replay import ALERT, MINUTE, NOW, activity, overlap, recovery


def test_one_receipt_for_two_due_workers(tmp_path):
    observed = overlap(tmp_path)
    assert observed["externalProbes"] == [NOW, NOW]
    assert observed["replyTimes"] == [NOW]
    assert observed["sent"] == [ALERT]
    assert observed["competingClaim"] == "already-running"
    assert not observed["runningSlotEligible"]
    assert not observed["staleCompletionAccepted"]
    [receipt] = observed["receipts"]
    assert (receipt["status"], receipt["deliveryStatus"]) == ("ok", "delivered")
    assert observed["nextRunAtMs"] == NOW + MINUTE


def test_busy_retry_survives_a_handle_change(tmp_path):
    observed = activity(tmp_path)
    assert observed["targetDuringProbe"] == {"jobUnchanged": True, "replyTimes": []}
    assert observed["idle"] == [True, False, True]
    assert observed["eligible"] == [False, True, False, True]
    assert observed["keptOriginalSlot"]
    assert observed["deferred"]["attempts"] == 1
    assert not observed["receiptsBeforeRetry"]
    assert not observed["earlyReplies"]
    assert observed["replyTimes"] == [NOW + 30_000]
    assert observed["sent"] == [ALERT]
    assert len(observed["receipts"]) == 1


def test_receipt_write_failure_then_process_restart(tmp_path):
    observed = recovery(tmp_path)
    failed = observed["failedCompletion"]
    assert failed["sent"] == [ALERT]
    assert not failed["receipts"]
    assert failed["sameProcessRunningAtMs"] == NOW
    for case, status, delivery in (("retry", "ok", "delivered"), ("reopen", "error", "unknown")):
        local = observed[case]
        assert local["sent"] == [ALERT]
        assert local["sameProcessRunningAtMs"] is None
        assert local["eligibleOneIntervalLater"]
        [receipt] = local["receipts"]
        assert (receipt["status"], receipt["deliveryStatus"]) == (status, delivery)
    assert not failed["eligibleOneIntervalLater"]
    [repair] = observed["restartReceipts"]
    assert repair["deliveryStatus"] == "unknown"
    assert repair["status"] == "error"
    assert repair["nextRunAtMs"] == NOW + MINUTE
    assert not observed["staleCompletionAccepted"]
    assert not observed["replayedAtRestart"]
    assert observed["nextSlotSent"] == [ALERT]
    assert [row["runAtMs"] for row in observed["receipts"]] == [NOW + MINUTE, NOW]
