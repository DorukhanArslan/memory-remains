"""Workspace cleanup beyond a single backfill receipt, including failure boundaries."""

from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event

import pytest

from memory_remains import consolidation as sdk
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import _history_batch, store
from memory_remains.consolidation.session_ingestion import SESSION_INGESTION_STATE_RELATIVE_PATH
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from tests.integration.test_history_backfill import (
    SENTENCE,
    _claims,
    _corpus,
    _journal,
    _json,
    _ledger,
    _published,
    _run,
    _undo,
)

ENTRY = {"isoDay": "2026-01-01", "bodyLines": ["First observation."]}
SECOND = {"isoDay": "2026-01-02", "bodyLines": ["Second observation."]}
NOTE = b"# Notes\r\nMy original note.\r\n"


def _maintain(root, **options):
    return sdk.maintain_session_backfill(config=MemoryConfig(root), **options)


def _apply(root, **options):
    preview = _maintain(root, **options)
    assert _maintain(root, apply=preview, **options) == preview
    return preview


def _stores(root):
    row = {
        "path": "memory/2026-01-01.md", "startLine": 1, "endLine": 1, "source": "memory",
        "groundedCount": 2, "dailyCount": 0, "recallCount": 0,
    }
    live = dict(row, recallCount=1, metadata={"keep": "full"})
    _json(recall_store_path(root), {
        "version": 1, "entries": {"past": row, "live": live}, "host": [1, 2],
    })
    _json(phase_signal_store_path(root), {
        "version": 1, "host": "keep",
        "entries": {
            "alias": {"key": "past", "remHits": 3},
            "past": {"lightHits": 2},
            "live": {"remHits": 1, "custom": True},
            "orphan": {"lightHits": 2},
        },
    })
    return live


def test_missing_receipt_can_clean_legacy_artifacts_without_rewinding_history(tmp_path):
    diary = tmp_path / "dreams.md"
    diary.write_bytes(NOTE)
    batch = _run(tmp_path, apply=True)
    (_journal(tmp_path) / f"{batch.batch_id}.json").unlink()
    key, = _claims(tmp_path)
    phase = phase_signal_store_path(tmp_path)
    _json(phase, {"version": 1, "entries": {key: {"lightHits": 1}}})
    ledger = _ledger(tmp_path)
    owners = ledger.list("main")
    corpus = _corpus(tmp_path).read_bytes()
    checkpoint = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    cursor = checkpoint.read_bytes()
    before = _published(tmp_path)
    assert not _undo(tmp_path, batch.batch_id)
    options = dict(diary_mode="remove", prune_grounded=True)
    plan = _maintain(tmp_path, **options)
    assert SENTENCE not in repr(plan)
    assert (plan.diary_removed, plan.grounded_removed, plan.signals_removed) == (1, 1, 1)
    assert _published(tmp_path) == before
    _maintain(tmp_path, apply=plan, **options)
    assert diary.read_bytes().startswith(NOTE) and SENTENCE.encode() not in diary.read_bytes()
    assert not (tmp_path / "DREAMS.md").exists()
    assert not _claims(tmp_path) and not json.loads(phase.read_bytes())["entries"]
    assert checkpoint.read_bytes() == cursor and _corpus(tmp_path).read_bytes() == corpus
    assert ledger.list("main") == owners and owners
    after = _published(tmp_path)
    retry = _apply(tmp_path, **options)
    assert retry.diary_removed == retry.grounded_removed == retry.signals_removed == 0
    assert _published(tmp_path) == after


def test_explicit_diary_modes_preserve_user_notes_and_ignore_unselected_store(tmp_path):
    diary = tmp_path / "DREAMS.md"
    diary.write_bytes(NOTE)
    _json(recall_store_path(tmp_path), {"future": "unsupported"})
    result = _apply(tmp_path, diary_mode="replace", entries=[ENTRY, ENTRY])
    assert result.diary_written == 2
    assert _apply(tmp_path, diary_mode="dedupe").diary_removed == 1
    update = _apply(tmp_path, diary_mode="preserve", entries=[ENTRY, SECOND, SECOND])
    assert update.diary_written == 1 and update.diary_removed == 0
    assert diary.read_bytes().count(b"First observation.") == 1
    change = _apply(tmp_path, diary_mode="replace", entries=[SECOND])
    assert (change.diary_removed, change.diary_written) == (2, 1)
    assert b"First" not in diary.read_bytes() and NOTE in diary.read_bytes()
    assert diary.read_bytes().count(b"Second observation.") == 1
    assert json.loads(recall_store_path(tmp_path).read_bytes()) == {"future": "unsupported"}


def test_absent_diary_and_orphan_only_prune_create_no_artifacts(tmp_path):
    options = dict(diary_mode="remove", prune_grounded=True)
    preview = _maintain(tmp_path, **options)
    assert not list(tmp_path.iterdir())
    _maintain(tmp_path, apply=preview, **options)
    assert not _published(tmp_path)
    _json(phase_signal_store_path(tmp_path), {"version": 1, "entries": {"gone": {"remHits": 1}}})
    before = _published(tmp_path)
    assert _apply(tmp_path, **options).signals_removed == 0
    assert _published(tmp_path) == before


def test_prune_preserves_host_fields_and_mixed_evidence_with_its_signal(tmp_path):
    live = _stores(tmp_path)
    result = _apply(tmp_path, prune_grounded=True)
    assert (result.grounded_removed, result.signals_removed) == (1, 3)
    recall = json.loads(recall_store_path(tmp_path).read_bytes())
    signals = json.loads(phase_signal_store_path(tmp_path).read_bytes())
    assert recall["entries"] == {"live": live}
    assert signals["entries"] == {"live": {"remHits": 1, "custom": True}}
    assert signals["updatedAt"] == recall["updatedAt"]
    assert recall["host"] == [1, 2] and signals["host"] == "keep"
    assert not (tmp_path / "DREAMS.md").exists()


@pytest.mark.parametrize("options", [{"diary_mode": "remove"}, {"prune_grounded": True}])
def test_completed_batch_remains_reversible(tmp_path, options):
    batch = _run(tmp_path, apply=True)
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="receipt"):
        _maintain(tmp_path, **options)
    assert _published(tmp_path) == before
    assert _undo(tmp_path, batch.batch_id)


def test_removing_an_earlier_duplicate_would_move_a_later_receipt(tmp_path):
    _apply(tmp_path, diary_mode="replace", entries=[ENTRY, ENTRY])
    batch = _run(tmp_path, apply=True)
    with pytest.raises(sdk.SessionBackfillConflict, match="diary range"):
        _maintain(tmp_path, diary_mode="dedupe")
    assert _undo(tmp_path, batch.batch_id)
    assert _apply(tmp_path, diary_mode="dedupe").diary_removed == 1


def test_pending_publication_takes_priority_over_cleanup(tmp_path):
    _stores(tmp_path)
    plan = _maintain(tmp_path, prune_grounded=True)
    batch = _run(tmp_path, apply=True)
    (_journal(tmp_path) / f"{batch.batch_id}.json").rename(_journal(tmp_path) / "pending.json")
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict) as exc:
        _maintain(tmp_path, prune_grounded=True, apply=plan)
    assert exc.value.batch_id == batch.batch_id
    assert _published(tmp_path) == before


@pytest.mark.parametrize("change", ["diary", "same-count", "signals", "input", "workspace"])
def test_recheck_exact_preview_under_lock_before_any_publication(tmp_path, change):
    root = tmp_path / "one"
    _stores(root)
    options = dict(diary_mode="replace", entries=[ENTRY], prune_grounded=True)
    preview = _maintain(root, **options)
    if change == "diary":
        (root / "DREAMS.md").write_bytes(NOTE)
    elif change == "same-count":
        doc = json.loads(recall_store_path(root).read_bytes())
        doc["entries"]["other"] = doc["entries"].pop("past")
        _json(recall_store_path(root), doc)
    elif change == "signals":
        with phase_signal_store_path(root).open("ab") as stream:
            stream.write(b" ")
    elif change == "input":
        options["entries"] = [SECOND]
    else:
        root = tmp_path / "two"
        _stores(root)
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="preview"):
        _maintain(root, apply=preview, **options)
    assert _published(tmp_path) == before


@pytest.mark.parametrize("broken", ["symlink", "hardlink", "json", "encoding", "duplicate"])
def test_invalid_sibling_cannot_leave_a_partial_edit(tmp_path, broken):
    _stores(tmp_path)
    path = phase_signal_store_path(tmp_path)
    if broken == "symlink":
        path.rename(tmp_path / "target")
        path.symlink_to(tmp_path / "target")
    elif broken == "hardlink":
        (tmp_path / "alias").hardlink_to(path)
    elif broken == "json":
        path.write_bytes(b"{")
    elif broken == "encoding":
        (tmp_path / "DREAMS.md").write_bytes(NOTE + b"\xff")
    else:
        path.write_bytes(b'{"version":1,"entries":{},"entries":{}}')
    before = _published(tmp_path)
    with pytest.raises((sdk.SessionBackfillConflict, ValueError)):
        _maintain(tmp_path, prune_grounded=True, diary_mode="replace", entries=[ENTRY])
    assert _published(tmp_path) == before


@pytest.mark.parametrize("target", ["diary", "signals", "recall"])
@pytest.mark.parametrize("committed", [False, True])
def test_retry_after_each_publication_boundary(tmp_path, monkeypatch, target, committed):
    live = _stores(tmp_path)
    options = dict(diary_mode="preserve", entries=[ENTRY], prune_grounded=True)
    selected = {
        "diary": tmp_path / "DREAMS.md", "signals": phase_signal_store_path(tmp_path),
        "recall": recall_store_path(tmp_path),
    }[target]
    publish = _history_batch._Change.publish

    def interrupt(change, root, **kwargs):
        assert store.workspace_lock_held(root)
        if change.path != selected or committed:
            publish(change, root, **kwargs)
        if change.path == selected:
            raise OSError("publication interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(_history_batch._Change, "publish", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            _apply(tmp_path, **options)
    _apply(tmp_path, **options)
    assert _claims(tmp_path) == {"live": live}
    assert (tmp_path / "DREAMS.md").read_bytes().count(b"First observation.") == 1
    assert json.loads(phase_signal_store_path(tmp_path).read_bytes())["entries"].keys() == {"live"}


def test_competing_writer_cannot_enter_before_the_last_accepted_write_settles(tmp_path, monkeypatch):
    _stores(tmp_path)
    waiting, release = Event(), Event()
    publish = _history_batch._Change.publish

    def hold(change, root, **kwargs):
        if change.path == recall_store_path(root):
            waiting.set()
            assert release.wait(10)
            raise OSError("last write refused")
        publish(change, root, **kwargs)

    monkeypatch.setattr(_history_batch._Change, "publish", hold)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(_apply, tmp_path, prune_grounded=True)
        try:
            assert waiting.wait(10)
            with pytest.raises(store.MemoryWorkspaceLockHeldError):
                with store.memory_workspace_lock(tmp_path, timeout_ms=0):
                    pytest.fail("A competing writer entered during publication")
        finally:
            release.set()
        with pytest.raises(OSError, match="last write refused"):
            result.result()
    with store.memory_workspace_lock(tmp_path, timeout_ms=0):
        assert "past" in _claims(tmp_path)


@pytest.mark.parametrize("selected", ["signals", "recall"])
def test_after_staging_a_changed_sibling_prevents_publication(tmp_path, monkeypatch, selected):
    _stores(tmp_path)
    recall = recall_store_path(tmp_path)
    phase = phase_signal_store_path(tmp_path)
    target, sibling = (phase, recall) if selected == "signals" else (recall, phase)
    before = target.read_bytes()
    commit = _history_batch.commit_memory_content

    def race(path, *, before_publish, **kwargs):
        def after_staging():
            if path == target:
                doc = json.loads(sibling.read_bytes())
                if sibling == recall:
                    doc["entries"]["past"]["recallCount"] = 1
                else:
                    doc["entries"]["new"] = {"key": "past", "remHits": 1}
                _json(sibling, doc)
            before_publish()

        commit(path, before_publish=after_staging, **kwargs)

    monkeypatch.setattr(_history_batch, "commit_memory_content", race)
    with pytest.raises(sdk.SessionBackfillConflict):
        _apply(tmp_path, prune_grounded=True)
    assert target.read_bytes() == before
    if sibling == recall:
        assert _claims(tmp_path)["past"]["recallCount"] == 1
    else:
        assert "new" in json.loads(phase.read_bytes())["entries"]


@pytest.mark.parametrize("field,value", [("version", True), ("updatedAt", {"host": 1})])
def test_malformed_store_metadata_is_not_overwritten(tmp_path, field, value):
    _stores(tmp_path)
    path = recall_store_path(tmp_path)
    doc = json.loads(path.read_bytes())
    doc[field] = value
    _json(path, doc)
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict):
        _maintain(tmp_path, prune_grounded=True)
    assert _published(tmp_path) == before
