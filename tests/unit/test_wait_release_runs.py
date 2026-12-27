"""Poll only the two release rehearsal prerequisites, without GitHub or real sleeps."""

from unittest.mock import Mock

import pytest

from scripts import wait_release_runs as waiter


REPO = "owner/repo"
SHA = "a" * 40
PACKAGE = "101"
COMPARISON = "202"
PENDING = {"status": "in_progress", "conclusion": None}


@pytest.fixture
def polling(monkeypatch):
    runs = {
        PACKAGE: {"path": ".github/workflows/offline.yml", "event": "push"},
        COMPARISON: {
            "path": ".github/workflows/equivalence-december.yml",
            "event": "workflow_dispatch",
        },
    }
    replies = {PACKAGE: [{}], COMPARISON: [{}]}

    def get_run(repo, run_id):
        assert repo == REPO
        return {
            "id": int(run_id),
            "head_sha": SHA,
            "head_branch": "main",
            "status": "completed",
            "conclusion": "success",
            **runs[run_id],
            **replies[run_id].pop(0),
        }

    clock = Mock()
    clock.monotonic.return_value = 0
    monkeypatch.setattr(waiter, "get_run", get_run)
    monkeypatch.setattr(waiter, "time", clock)
    return replies, clock


def test_waits_for_both_ids_and_stops_polling_completed_runs(polling):
    replies, clock = polling
    replies[PACKAGE] = [PENDING, {}]
    replies[COMPARISON] = [{"status": "queued", "conclusion": None}, PENDING, {}]
    waiter.wait_for_runs(REPO, SHA, PACKAGE, COMPARISON)
    assert not any(replies.values())
    assert clock.sleep.called


@pytest.mark.parametrize(
    "run_id,change",
    [
        (PACKAGE, {"id": 999}),
        (PACKAGE, {"head_sha": "b" * 40}),
        (COMPARISON, {"head_branch": "other"}),
        (COMPARISON, {"path": ".github/workflows/offline.yml"}),
        (COMPARISON, {"event": "push"}),
        (PACKAGE, {"event": "pull_request"}),
        (PACKAGE, {"conclusion": "failure"}),
        (COMPARISON, {"conclusion": "cancelled"}),
    ],
)
def test_rejects_unrelated_or_unsuccessful_runs(polling, run_id, change):
    replies, clock = polling
    replies[run_id] = [change]
    with pytest.raises(ValueError):
        waiter.wait_for_runs(REPO, SHA, PACKAGE, COMPARISON)
    clock.sleep.assert_not_called()


def test_timeout_while_comparison_is_still_running(polling):
    replies, clock = polling
    replies[COMPARISON] = [PENDING, PENDING]

    def advance(_seconds):
        clock.monotonic.return_value += 1_000_000

    clock.sleep.side_effect = advance
    with pytest.raises(TimeoutError):
        waiter.wait_for_runs(REPO, SHA, PACKAGE, COMPARISON)
