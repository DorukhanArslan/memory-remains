"""Automatic session history imports over the real checkpoint and rollback journal."""

import json

import pytest

from memory_remains import consolidation as sdk
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import _history_batch, history
from memory_remains.consolidation.store import promotion_lock_path
from tests.integration.test_history_backfill import (
    FIRST,
    NOW,
    _claims,
    _corpus,
    _journal,
    _ledger,
    _message,
    _published,
    _source,
    _undo,
)


def _run(root, events, *, sessions=None, **options):
    def snapshot(entry):
        rows = events[entry.session_id]
        return sdk.SessionHistoryTranscript(rows, FIRST, len(json.dumps(rows)))

    return sdk.run_session_backfill(
        config=MemoryConfig(root),
        ledger=_ledger(root),
        provider=sdk.SessionBackfillProvider(
            sessions=sessions or (lambda _: [_source(sid) for sid in events]),
            read=snapshot,
        ),
        now_ms=NOW,
        timezone="UTC",
        **options,
    )


@pytest.mark.parametrize(
    "options",
    [{"max_batches": limit} for limit in (0, -1, True, 1.5, "2", 10_001)]
    + [{"apply": 1}, {"rem": "false"}, {"limit_days": False}, {"from_day": "2026-02-29"}],
)
def test_invalid_run_options_fail_before_catalog_access(tmp_path, options):
    with pytest.raises(ValueError):
        _run(tmp_path, {}, sessions=lambda _: pytest.fail("catalog read"), **options)
    assert not list(tmp_path.iterdir())


def test_preview_stops_after_one_batch_with_no_workspace_or_source_details(tmp_path):
    rows = [_message(f"Confidential agenda item {i}.", offset=i) for i in range(81)]
    preview = _run(
        tmp_path, {"personal": rows}, max_batches=1, on_batch=lambda _: pytest.fail("no commit")
    )
    assert isinstance(preview, sdk.SessionBackfillRun)
    assert preview.batches == (sdk.SessionBackfillResult((("2026-01-01", 80),), True),)
    assert preview.has_more and preview.batch_count == 1 and preview.batch_ids == ()
    assert preview.candidate_count == 80
    assert preview.written_diary_entries == preview.staged_entries == 0
    assert "personal" not in repr(preview) and "Confidential" not in repr(preview)
    assert not list(tmp_path.iterdir())


def test_apply_reorders_days_split_across_sources_and_rewinds_newest_first(tmp_path):
    # The per-source cap defers a January 2 event behind another source's January 3.
    events = {
        "first": [_message("Confirm travel details.", day=1)]
        + [_message(f"Add task number {i}.", offset=i) for i in reversed(range(81))],
        "other": [_message("Post the annual schedule.", day=2)],
    }
    receipts = []
    run = _run(tmp_path, events, apply=True, max_batches=2, on_batch=receipts.append)
    assert run.days == (("2026-01-01", 81), ("2026-01-02", 1), ("2026-01-03", 1))
    assert [batch.candidate_count for batch in run.batches] == [81, 2]
    assert run.batch_count == 2 and not run.has_more
    assert run.batches == tuple(receipts)
    assert run.batch_ids == tuple(batch.batch_id for batch in run.batches)
    assert len(set(run.batch_ids)) == 2
    assert run.candidate_count == run.staged_entries == len(_claims(tmp_path)) == 83
    assert run.written_diary_entries == 4
    assert [line.split("User: ")[1] for line in _corpus(tmp_path).read_text().splitlines()] == [
        f"Add task number {i}." for i in range(81)
    ]
    before = _published(tmp_path)
    replay = _run(tmp_path, events, apply=True, on_batch=receipts.append)
    assert replay.candidate_count == 0 and replay.batch_ids == () and len(receipts) == 2
    assert _published(tmp_path) == before
    with pytest.raises(sdk.SessionBackfillConflict):
        _undo(tmp_path, run.batch_ids[0])
    for batch_id in reversed(run.batch_ids):
        assert _undo(tmp_path, batch_id)
    assert not _ledger(tmp_path).list("main")
    assert not (tmp_path / "DREAMS.md").exists()
    assert not list(_corpus(tmp_path).parent.glob("*.txt"))
    assert _run(tmp_path, events).candidate_count == 81


def test_each_batch_honors_the_range_without_advancing_over_excluded_lines(tmp_path):
    events = {"first": [_message(day=i) for i in (0, 3, 2, 1)]}
    run = _run(
        tmp_path, events, apply=True, limit_days=1, from_day="2026-01-02", to_day="2026-01-03"
    )
    assert run.batch_count == 2 and not run.has_more
    assert run.days == (("2026-01-02", 1), ("2026-01-03", 1))
    assert not _corpus(tmp_path).exists() and not _corpus(tmp_path, "2026-01-04").exists()
    remaining = _run(tmp_path, events, apply=True)
    assert remaining.days == (("2026-01-01", 1), ("2026-01-04", 1))
    assert len(_claims(tmp_path)) == 4


def test_rechecks_visibility_between_batches_before_using_deferred_messages(tmp_path):
    events = {
        "first": [_message(), _message(day=1)],
        "withdrawn": [_message("Discard these private instructions.", day=2)],
    }

    def catalog(_):
        return [_source(), _source("withdrawn", private=_corpus(tmp_path).exists())]

    result = _run(tmp_path, events, sessions=catalog, apply=True, limit_days=1)
    assert result.days == (("2026-01-01", 1), ("2026-01-02", 1))
    assert not _corpus(tmp_path, "2026-01-03").exists()
    assert {row.session_id for row in _ledger(tmp_path).list("main")} == {"first"}


@pytest.mark.parametrize("reason", ["ceiling", "catalog", "callback"])
def test_interruption_exposes_completed_receipts_and_fresh_run_resumes(tmp_path, reason):
    events = {"first": [_message(f"Check item {i} in the report.", offset=i) for i in range(81)]}
    unavailable = OSError("Catalog temporarily unavailable")
    host_error = sdk.SessionBackfillConflict("Another workspace needs recovery", batch_id="f" * 32)

    def catalog(_):
        if _corpus(tmp_path).exists() and reason == "catalog":
            raise unavailable
        return [_source()]

    def committed(batch):
        assert not promotion_lock_path(tmp_path).exists()
        assert not (_journal(tmp_path) / "pending.json").exists()
        assert (_journal(tmp_path) / f"{batch.batch_id}.json").exists()
        if reason == "callback":
            raise host_error

    with pytest.raises(sdk.SessionBackfillInterrupted) as caught:
        _run(
            tmp_path,
            events,
            sessions=catalog,
            apply=True,
            max_batches=1 if reason == "ceiling" else 2,
            on_batch=committed,
        )
    error = caught.value
    assert isinstance(error, sdk.SessionBackfillConflict) and error.batch_id is None
    assert (
        error.__cause__ is {"ceiling": None, "catalog": unavailable, "callback": host_error}[reason]
    )
    completed = error.completed
    assert completed.has_more and completed.batch_count == len(completed.batch_ids) == 1
    assert completed.days == (("2026-01-01", 80),) and len(_claims(tmp_path)) == 80
    resumed = _run(tmp_path, events, apply=True, max_batches=1)
    assert resumed.days == (("2026-01-01", 1),) and not resumed.has_more
    assert len(_claims(tmp_path)) == len(_corpus(tmp_path).read_text().splitlines()) == 81
    assert _undo(tmp_path, resumed.batch_ids[0])
    assert _undo(tmp_path, completed.batch_ids[0])
    assert not _corpus(tmp_path).exists()


def test_interruption_distinguishes_pending_batch_from_previous_commit(tmp_path, monkeypatch):
    events = {"first": [_message(), _message(day=1)]}
    publish = _history_batch._Change.publish
    pending = _journal(tmp_path) / "pending.json"

    def interrupt(change, root):
        publish(change, root)
        if change.path == _corpus(root, "2026-01-02"):
            raise OSError("Interrupted during corpus publication")

    with monkeypatch.context() as patch:
        patch.setattr(_history_batch._Change, "publish", interrupt)
        with pytest.raises(sdk.SessionBackfillInterrupted) as caught:
            _run(tmp_path, events, apply=True, limit_days=1)
    error = caught.value
    assert error.completed.days == (("2026-01-01", 1),)
    assert error.batch_id == json.loads(pending.read_bytes())["id"]
    assert error.batch_id not in error.completed.batch_ids
    assert _undo(tmp_path, error.batch_id)
    assert _corpus(tmp_path).exists() and not _corpus(tmp_path, "2026-01-02").exists()
    assert _run(tmp_path, events, apply=True).days == (("2026-01-02", 1),)


def test_apply_detects_no_progress_before_requesting_another_batch(tmp_path, monkeypatch):
    calls = []

    def stalled(**kwargs):
        calls.append(kwargs)
        return sdk.SessionBackfillResult((), True)

    monkeypatch.setattr(history, "execute_session_backfill_batch", stalled)
    with pytest.raises(sdk.SessionBackfillInterrupted) as caught:
        _run(tmp_path, {}, apply=True, max_batches=3)
    assert len(calls) == 1
    assert caught.value.completed.batch_ids == () and caught.value.batch_id is None
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["apply", "rem"])
def test_concurrent_import_wins_over_a_stale_scan(tmp_path, mode):
    events = {"first": [_message()]}
    committed = []

    def read(entry):
        # Publish after the outer reader loaded its checkpoint, before it takes the lease.
        winner = _run(tmp_path, events, apply=True)
        committed.append((winner, _published(tmp_path)))
        return sdk.SessionHistoryTranscript(events[entry.session_id], FIRST, 50)

    with pytest.raises(sdk.SessionBackfillConflict, match="checkpoint changed"):
        sdk.run_session_backfill(
            config=MemoryConfig(tmp_path),
            ledger=_ledger(tmp_path),
            provider=sdk.SessionBackfillProvider(lambda _: [_source()], read),
            now_ms=NOW,
            timezone="UTC",
            **{mode: True},
        )
    [(winner, files)] = committed
    assert _published(tmp_path) == files
    assert _run(tmp_path, events, apply=True).candidate_count == 0
    assert _undo(tmp_path, winner.batch_ids[0])


def test_capacity_stop_keeps_previous_batch_and_unprocessed_day(tmp_path, monkeypatch):
    from memory_remains.consolidation import store

    events = {"first": [_message(), _message(day=1)]}
    with monkeypatch.context() as patch:
        patch.setattr(store, "SHORT_TERM_RECALL_MAX_ENTRIES", 1)
        with pytest.raises(sdk.SessionBackfillInterrupted) as caught:
            _run(tmp_path, events, apply=True, limit_days=1)
    failed = caught.value
    assert isinstance(failed.__cause__, sdk.SessionBackfillConflict)
    assert failed.batch_id is None and not (_journal(tmp_path) / "pending.json").exists()
    assert failed.completed.days == (("2026-01-01", 1),)
    assert len(_claims(tmp_path)) == 1
    assert not _corpus(tmp_path, "2026-01-02").exists()
    assert _run(tmp_path, events, apply=True).days == (("2026-01-02", 1),)
    assert len(_claims(tmp_path)) == 2


@pytest.mark.parametrize("mode", ["apply", "rem"])
def test_receipt_survives_a_lost_acknowledgement_after_pending_is_removed(
    tmp_path, monkeypatch, mode
):
    events = {"first": [_message(), _message(day=1)]}
    publish = _history_batch._Change.publish
    receipts = []

    def lose_acknowledgement(change, root):
        publish(change, root)
        if change.path == _journal(root) / "pending.json" and change.after is None:
            receipts.append(json.loads(change.before)["id"])
            if mode == "rem" or len(receipts) == 2:
                raise OSError("Acknowledgement lost after completed publication")

    with monkeypatch.context() as patch:
        patch.setattr(_history_batch._Change, "publish", lose_acknowledgement)
        result = _run(tmp_path, events, limit_days=1, **{mode: True})
    assert len(receipts) == (1 if mode == "rem" else 2)
    assert tuple(receipts) == result.batch_ids
    for batch_id in reversed(result.batch_ids):
        assert _undo(tmp_path, batch_id)
    assert not (tmp_path / "DREAMS.md").exists()
