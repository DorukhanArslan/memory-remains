"""Legacy recovery must prove ownership before creating a rollback receipt."""

from dataclasses import replace
import json

import pytest

from memory_remains import consolidation as sdk
from memory_remains.consolidation import _history_batch
from memory_remains.consolidation.origins import MemoryEntryOrigin
from memory_remains.consolidation.session_ingestion import SESSION_INGESTION_STATE_RELATIVE_PATH
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from tests.integration.test_history_backfill import (
    NOW,
    SENTENCE,
    _claims,
    _corpus,
    _journal,
    _json,
    _message,
    _published,
    _run,
    _source,
    _undo,
)
from tests.integration.test_history_backfill_legacy import (
    FIRST_DAY,
    SECOND_DAY,
    _baseline,
    _legacy,
    _request,
)

_SCOPE = "main:sessions/main/first"


def _prepare(root, *, receipt=False):
    request = _request(root)
    baseline = _baseline(root)
    if receipt:
        sdk.execute_session_backfill_batch(**request, apply=True)
    else:
        _legacy(root, **request)
    return {**request, "baseline": baseline}


def _refuses(root, request):
    before = _published(root)
    with pytest.raises(sdk.SessionBackfillConflict) as conflict:
        sdk.recover_legacy_session_backfill_batch(**request)
    assert _published(root) == before
    return conflict.value


@pytest.mark.parametrize(
    "change",
    [
        "diary",
        "corpus",
        "claim",
        "phase",
        "cursor",
        "indexed",
        "extra-owner",
        "missing-owner",
        "tombstone",
        "symlink",
    ],
)
def test_recovery_rejects_conflicting_ownership_before_any_write(tmp_path, change):
    request = _prepare(tmp_path)
    ledger = request["ledger"]
    [key] = _claims(tmp_path)
    if change in ("diary", "corpus"):
        path = tmp_path / "DREAMS.md" if change == "diary" else _corpus(tmp_path)
        path.write_bytes(path.read_bytes().replace(b"Friday", b"Monday"))
    elif change == "claim":
        path = recall_store_path(tmp_path)
        data = json.loads(path.read_bytes())
        data["entries"][key]["recallCount"] = 1
        _json(path, data)
    elif change == "phase":
        _json(
            phase_signal_store_path(tmp_path), {"version": 1, "entries": {key: {"lightCount": 1}}}
        )
    elif change == "cursor":
        path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
        data = json.loads(path.read_bytes())
        data["files"][_SCOPE]["lastContentLine"] = 0
        _json(path, data)
    elif change == "indexed":
        request["ledger"] = sdk.MemoryEntryOriginLedger(
            ledger.database_path, indexed_promotion_keys=lambda _: {key}
        )
    elif change == "extra-owner":
        ledger.record("main", [MemoryEntryOrigin(key, "main", "other", None, "owner", NOW)])
    elif change == "missing-owner":
        assert ledger.delete("main", [key]) == 1
    elif change == "tombstone":
        ledger.record_session_tombstones("main", ["first"], created_at=NOW)
    elif change == "symlink":
        path = _corpus(tmp_path)
        target = path.rename(tmp_path / "other.txt")
        path.symlink_to(target)
    _refuses(tmp_path, request)


@pytest.mark.parametrize("pending", [False, True])
def test_existing_receipt_stays_authoritative(tmp_path, pending):
    request = _prepare(tmp_path, receipt=True)
    [path] = _journal(tmp_path).glob("*.json")
    if pending:
        path.rename(path.with_name("pending.json"))
    assert _refuses(tmp_path, request).batch_id == path.stem
    assert _undo(tmp_path, path.stem)


@pytest.mark.parametrize(
    "evidence",
    [
        {"agent_id": "other"},
        {"corpus": {}},
        {"corpus": {"../2026-01-01": None}},
        {"corpus": {FIRST_DAY: b"Unrelated text.\n"}},
        {"diary": b"Missing operator note.\n"},
        {"checkpoint": b'{"version":3,"files":{},"seenMessages":{},"files":{}}'},
        {"recall": b'{"version":1,"entries":null}'},
    ],
)
def test_wrong_or_corrupt_baselines_confer_no_authority(tmp_path, evidence):
    request = _prepare(tmp_path)
    before = _published(tmp_path)
    with pytest.raises((ValueError, sdk.SessionBackfillConflict)):
        request["baseline"] = replace(request["baseline"], **evidence)
        sdk.recover_legacy_session_backfill_batch(**request)
    assert _published(tmp_path) == before


def test_ambiguous_owner_stops_before_transcript_read(tmp_path):
    request = _prepare(tmp_path)
    request["provider"] = sdk.SessionBackfillProvider(
        sessions=lambda _: [_source(), _source(private=True)],
        read=lambda _: pytest.fail("read an ambiguous session"),
    )
    _refuses(tmp_path, request)


@pytest.mark.parametrize("change", ["forgotten", "host-edit"])
def test_concurrent_change_during_snapshot_wins(tmp_path, change):
    request = _prepare(tmp_path)
    provider = request["provider"]
    changed = []

    def read(entry):
        if change == "forgotten":
            request["ledger"].record_session_tombstones("main", [entry.session_id], created_at=NOW)
        else:
            _corpus(tmp_path).write_bytes(b"Keep the new host text.\n")
        changed.append(_published(tmp_path))
        return provider.read(entry)

    request["provider"] = replace(provider, read=read)
    with pytest.raises(sdk.SessionBackfillConflict):
        sdk.recover_legacy_session_backfill_batch(**request)
    assert changed == [_published(tmp_path)]


def test_later_live_hash_does_not_authorize_rewinding_an_edited_prefix(tmp_path):
    path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    _json(path, {"version": 3, "files": {}, "seenMessages": {_SCOPE: ["a" * 40]}})
    request = _prepare(tmp_path)
    data = json.loads(path.read_bytes())
    hashes = data["seenMessages"][_SCOPE]
    assert hashes[0] == "a" * 40 and len(hashes) == 2
    hashes[0] = "b" * 40
    hashes.append("c" * 40)
    _json(path, data)
    _refuses(tmp_path, request)


@pytest.mark.parametrize("adopted", [False, True])
def test_blocked_cursor_cannot_advance_past_messages_being_rewound(tmp_path, adopted):
    # The excluded first line holds the file cursor at zero across both imports.
    events = {"first": [_message(day=2), _message(), _message(day=1)]}
    sdk.execute_session_backfill_batch(
        **_request(tmp_path, events=events, to_day=FIRST_DAY), apply=True
    )
    baseline = _baseline(tmp_path, SECOND_DAY)
    request = _request(tmp_path, events=events, from_day=SECOND_DAY, limit_days=1)
    _legacy(tmp_path, **request)
    request["baseline"] = baseline
    if adopted:
        batch_id = sdk.recover_legacy_session_backfill_batch(**request)

    # Removing only the seen hash would now put the message behind the live cursor.
    path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    data = json.loads(path.read_bytes())
    assert data["files"][_SCOPE]["lastContentLine"] == 0
    data["files"][_SCOPE]["lastContentLine"] = 3
    _json(path, data)
    if not adopted:
        _refuses(tmp_path, request)
    else:
        before = _published(tmp_path)
        with pytest.raises(sdk.SessionBackfillConflict):
            _undo(tmp_path, batch_id)
        assert _published(tmp_path) == before


@pytest.mark.parametrize("lost_ack", [False, True])
def test_receipt_write_failure_never_duplicates_or_changes_the_import(
    tmp_path, monkeypatch, lost_ack
):
    request = _prepare(tmp_path)
    before = _published(tmp_path)
    publish = _history_batch._Change.publish
    writes = []

    def interrupt(change, root):
        if change.path.parent == _journal(root) and change.path.name != "pending.json":
            writes.append(change.path)
            if lost_ack:
                publish(change, root)
            raise OSError("Interrupted receipt publication")
        publish(change, root)

    with monkeypatch.context() as patch:
        patch.setattr(_history_batch._Change, "publish", interrupt)
        if lost_ack:
            batch_id = sdk.recover_legacy_session_backfill_batch(**request)
        else:
            with pytest.raises((OSError, sdk.SessionBackfillConflict)):
                sdk.recover_legacy_session_backfill_batch(**request)
            assert _published(tmp_path) == before
    assert len(writes) == 1
    if not lost_ack:
        batch_id = sdk.recover_legacy_session_backfill_batch(**request)
    assert sdk.recover_legacy_session_backfill_batch(**request) == batch_id
    [receipt] = _journal(tmp_path).glob("*.json")
    assert receipt.stem == batch_id and SENTENCE.encode() not in receipt.read_bytes()
    after = _published(tmp_path)
    del after[receipt.relative_to(tmp_path).as_posix()]
    assert after == before
    assert _undo(tmp_path, batch_id) and not _undo(tmp_path, batch_id)
    assert _run(tmp_path).candidate_count == 1


@pytest.mark.parametrize("adopted", [False, True])
def test_aliased_ledger_owner_stops_recovery_and_rollback(tmp_path, adopted):
    request = _prepare(tmp_path)
    if adopted:
        batch_id = sdk.recover_legacy_session_backfill_batch(**request)

    [key] = _claims(tmp_path)
    request["ledger"].record("MAIN", [MemoryEntryOrigin(key, "MAIN", "other", None, "owner", NOW)])
    if not adopted:
        _refuses(tmp_path, request)
    else:
        before = _published(tmp_path)
        with pytest.raises(sdk.SessionBackfillConflict):
            _undo(tmp_path, batch_id)
        assert _published(tmp_path) == before


@pytest.mark.parametrize("adopted", [False, True])
def test_newer_diary_receipt_keeps_its_byte_offset(tmp_path, adopted):
    prior = _request(tmp_path, [_source("prior")], {"prior": [_message(day=2)]})
    original = sdk.execute_session_backfill_batch(**prior, apply=True)
    request = _prepare(tmp_path)
    batch_id = sdk.recover_legacy_session_backfill_batch(**request) if adopted else None
    modern = _request(tmp_path, [_source("other")], {"other": [_message(day=1)]})
    newer = sdk.execute_session_backfill_batch(**modern, apply=True)

    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict) as conflict:
        if batch_id:
            _undo(tmp_path, batch_id)
        else:
            sdk.recover_legacy_session_backfill_batch(**request)
    assert conflict.value.batch_id == newer.batch_id
    assert _published(tmp_path) == before
    assert _undo(tmp_path, newer.batch_id)
    assert _undo(tmp_path, batch_id or sdk.recover_legacy_session_backfill_batch(**request))
    assert _undo(tmp_path, original.batch_id)


def test_import_instant_and_transcript_must_match(tmp_path):
    request = _prepare(tmp_path)
    _refuses(tmp_path, {**request, "now_ms": NOW + 1})
    changed = _request(tmp_path, events={"first": [_message("Changed evidence.")]})
    _refuses(tmp_path, {**request, "provider": changed["provider"]})
    assert not list(_journal(tmp_path).glob("*.json"))


def test_baseline_does_not_disclose_operator_text_and_cannot_be_mutated(tmp_path):
    secret = "A private operator observation."
    (tmp_path / "DREAMS.md").write_text(secret)
    corpus = {FIRST_DAY: None}
    baseline = replace(_baseline(tmp_path), corpus=corpus)
    corpus[FIRST_DAY] = b"Changed outside the snapshot"
    assert secret not in repr(baseline)
    request = _request(tmp_path)
    _legacy(tmp_path, **request)
    batch_id = sdk.recover_legacy_session_backfill_batch(**request, baseline=baseline)
    assert secret not in (_journal(tmp_path) / f"{batch_id}.json").read_text()
    assert _undo(tmp_path, batch_id)
    assert (tmp_path / "DREAMS.md").read_text() == secret
