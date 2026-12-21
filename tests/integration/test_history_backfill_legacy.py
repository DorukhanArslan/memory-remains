"""Restore missing session backfill receipts using trusted pre-import material."""

import json

import pytest

from memory_remains import consolidation as sdk
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import _history_batch
from memory_remains.consolidation.artifacts import resolve_dreams_path
from memory_remains.consolidation.session_ingestion import (
    SESSION_INGESTION_STATE_RELATIVE_PATH,
    hash_session_message_id,
)
from memory_remains.consolidation.store import recall_store_path
from tests.integration.test_history_backfill import (
    FIRST,
    NOW,
    SENTENCE,
    _claims,
    _corpus,
    _journal,
    _json,
    _ledger,
    _message,
    _published,
    _source,
    _undo,
)

FIRST_DAY = "2026-01-01"
SECOND_DAY = "2026-01-02"


def _baseline(root, *days, agent="main"):
    def read(path):
        return path.read_bytes() if path.exists() else None

    return sdk.SessionBackfillBaseline(
        agent_id=agent,
        checkpoint=read(root / SESSION_INGESTION_STATE_RELATIVE_PATH),
        diary=read(resolve_dreams_path(root)),
        recall=read(recall_store_path(root)),
        corpus={day: read(_corpus(root, day)) for day in days or (FIRST_DAY,)},
    )


def _request(root, sources=None, events=None, *, agent="main", **options):
    def snapshot(entry):
        rows = [_message()] if events is None else events[entry.session_id]
        return sdk.SessionHistoryTranscript(rows, FIRST, len(json.dumps(rows)))

    return dict(
        config=MemoryConfig(root, agent_id=agent),
        ledger=_ledger(root),
        provider=sdk.SessionBackfillProvider(
            sessions=lambda _: [_source()] if sources is None else sources,
            read=snapshot,
        ),
        now_ms=NOW,
        timezone="UTC",
        **options,
    )


def _legacy(root, **request):
    result = sdk.execute_session_backfill_batch(**request, apply=True)
    assert result.batch_id
    # Keep every artifact and the ledger, simulating a pre-journal installation.
    (_journal(root) / f"{result.batch_id}.json").unlink()
    return result


def _recover(root, baseline, **request):
    before = _published(root)
    batch_id = sdk.recover_legacy_session_backfill_batch(**request, baseline=baseline)
    after = _published(root)
    receipt = _journal(root) / f"{batch_id}.json"
    raw = after.pop(receipt.relative_to(root).as_posix())
    assert json.loads(raw)["id"] == batch_id
    assert before == after
    return batch_id


@pytest.mark.parametrize(
    "source,session", [("file", "first"), ("sqlite", "first"), ("sqlite", "first.jsonl")]
)
def test_recovered_batch_can_be_rewound_once_and_reapplied_exactly(tmp_path, source, session):
    request = _request(tmp_path, [_source(session, transcript_source=source)])
    baseline = _baseline(tmp_path)
    _legacy(tmp_path, **request)
    expected = _baseline(tmp_path)
    lineage = _ledger(tmp_path).list("main")
    assert sdk.execute_session_backfill_batch(**request).candidate_count == 0
    batch_id = _recover(tmp_path, baseline, **request)
    receipt = (_journal(tmp_path) / f"{batch_id}.json").read_bytes()
    assert SENTENCE.encode() not in receipt and session.encode() not in receipt
    assert _undo(tmp_path, batch_id)
    assert not _undo(tmp_path, batch_id)
    assert _baseline(tmp_path) == baseline and not _ledger(tmp_path).list("main")
    assert sdk.execute_session_backfill_batch(**request).candidate_count == 1
    assert sdk.execute_session_backfill_batch(**request, apply=True).candidate_count == 1
    assert _baseline(tmp_path) == expected
    assert _ledger(tmp_path).list("main") == lineage


def test_newer_receipt_cannot_hide_an_earlier_unjournaled_import(tmp_path):
    baseline = _baseline(tmp_path)
    legacy = _request(tmp_path)
    _legacy(tmp_path, **legacy)
    modern = _request(
        tmp_path, [_source("other")], {"other": [_message("Another decision.", day=1)]}
    )
    newer = sdk.execute_session_backfill_batch(**modern, apply=True)
    published = _baseline(tmp_path, FIRST_DAY, SECOND_DAY)
    assert len(_claims(tmp_path)) == 2
    # Both touched the same diary. Rewind newer publications first.
    assert _undo(tmp_path, newer.batch_id)
    assert _undo(tmp_path, _recover(tmp_path, baseline, **legacy))
    assert _baseline(tmp_path) == baseline
    for request in (legacy, modern):
        assert sdk.execute_session_backfill_batch(**request, apply=True).candidate_count == 1
    assert _baseline(tmp_path, FIRST_DAY, SECOND_DAY) == published


def test_recovery_keeps_earlier_receipt_and_each_owner_of_a_shared_claim(tmp_path):
    prior = sdk.execute_session_backfill_batch(**_request(tmp_path), apply=True)
    baseline = _baseline(tmp_path, SECOND_DAY)
    origins = _ledger(tmp_path).list("main")
    request = _request(
        tmp_path,
        [_source("alpha"), _source("beta", transcript_source="file")],
        {
            "alpha": [_message("Publish the minutes.", day=1)],
            "beta": [_message("Publish the minutes.", day=1)],
        },
    )
    _legacy(tmp_path, **request)
    [claim] = [
        row for row in _claims(tmp_path).values() if row["snippet"] == "Publish the minutes."
    ]
    owners = _ledger(tmp_path).list("main", entry_keys=[claim["key"]])
    assert {row.session_id for row in owners} == {"alpha", "beta"}
    assert _undo(tmp_path, _recover(tmp_path, baseline, **request))
    assert _baseline(tmp_path, SECOND_DAY) == baseline
    assert _ledger(tmp_path).list("main") == origins
    assert _undo(tmp_path, prior.batch_id)


def test_two_day_replay_reuses_the_earlier_redacted_diary_marker(tmp_path):
    rows = [_message("Confidential synthetic claim.")]
    request = _request(
        tmp_path,
        events={"first": rows},
        redact_text=lambda text: text.replace("Confidential", "Reviewed"),
    )
    sdk.execute_session_backfill_batch(**request, apply=True)
    baseline = _baseline(tmp_path, FIRST_DAY, SECOND_DAY)
    prior_owners = _ledger(tmp_path).list("main")
    rows.extend(
        [
            _message("Independent second day.", day=1),
            _message("Confidential synthetic claim.", offset=1),
        ]
    )
    batch = _legacy(tmp_path, **request)
    assert batch.days == ((FIRST_DAY, 1), (SECOND_DAY, 1))
    assert batch.staged_entries == 2 and batch.written_diary_entries == 1
    published = _baseline(tmp_path, FIRST_DAY, SECOND_DAY)
    assert published.diary.count(b"Reviewed synthetic claim.") == 1
    assert b"Confidential" not in published.diary
    assert _undo(tmp_path, _recover(tmp_path, baseline, **request))
    assert _baseline(tmp_path, FIRST_DAY, SECOND_DAY) == baseline
    assert _ledger(tmp_path).list("main") == prior_owners
    assert sdk.execute_session_backfill_batch(**request, apply=True).days == batch.days
    assert _baseline(tmp_path, FIRST_DAY, SECOND_DAY) == published


def test_later_live_and_legacy_hashes_survive_without_reimporting_their_messages(tmp_path):
    checkpoint = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    scope = "main:sessions/main/first"
    prior = hash_session_message_id(f"main:first\nts:{FIRST + 1}\nUser: Older SQLite message.")
    later = hash_session_message_id(f"{scope}\nts:{FIRST + 2}\nUser: Later live message.")
    _json(
        checkpoint,
        {"version": 3, "files": {}, "seenMessages": {"main:first": [prior], scope: ["other"]}},
    )
    baseline = _baseline(tmp_path)
    rows = [_message(), _message("Older SQLite message.", offset=1)]
    request = _request(tmp_path, events={"first": rows})
    assert _legacy(tmp_path, **request).candidate_count == 1
    current = json.loads(checkpoint.read_bytes())
    current["seenMessages"][scope].append(later)
    _json(checkpoint, current)
    assert _undo(tmp_path, _recover(tmp_path, baseline, **request))
    assert json.loads(checkpoint.read_bytes())["seenMessages"] == {
        "main:first": [prior],
        scope: ["other", later],
    }
    rows.append(_message("Later live message.", offset=2))
    assert sdk.execute_session_backfill_batch(**request, apply=True).candidate_count == 1
    corpus = _corpus(tmp_path).read_text()
    assert SENTENCE in corpus and "SQLite" not in corpus and "live message" not in corpus


def test_archive_agent_does_not_own_every_archived_session(tmp_path):
    checkpoint = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    file_state = {
        "mtimeMs": 1,
        "size": 1,
        "contentHash": "a" * 40,
        "lineCount": 1,
        "lastContentLine": 1,
    }
    old = {
        "version": 3,
        "files": {
            "archive:sessions/archive/other": file_state,
            "main:sessions/main/peer": file_state,
            "session-backfill:/tmp/foreign.jsonl": file_state,
        },
        "seenMessages": {
            "archive:main:/tmp/foreign.jsonl": ["peer-archive"],
            "archive:archive:/tmp/old.jsonl": ["own-archive"],
            "archive:sessions/archive/other": ["own-live"],
            "main:sessions/main/peer": ["peer-live"],
        },
    }
    _json(checkpoint, old)
    baseline = _baseline(tmp_path, agent="archive")
    source = _source(agent_id="archive", session_key="agent:archive:first")
    request = _request(tmp_path, [source], agent="archive")
    _legacy(tmp_path, **request)
    batch_id = _recover(tmp_path, baseline, **request)
    assert _undo(tmp_path, batch_id, config=request["config"])
    assert json.loads(checkpoint.read_bytes()) == old
    assert sdk.execute_session_backfill_batch(**request).candidate_count == 1


def test_recovery_replays_only_the_original_window_with_a_blocked_cursor(tmp_path):
    rows = [_message(day=2), _message(day=0), _message(day=1)]
    original = _request(tmp_path, events={"first": rows}, to_day=FIRST_DAY)
    older = sdk.execute_session_backfill_batch(**original, apply=True)
    baseline = _baseline(tmp_path, SECOND_DAY)
    checkpoint = json.loads(baseline.checkpoint)
    assert checkpoint["files"]["main:sessions/main/first"]["lastContentLine"] == 0
    request = _request(tmp_path, events={"first": rows}, from_day=SECOND_DAY, limit_days=1)
    assert _legacy(tmp_path, **request).has_more
    assert _undo(tmp_path, _recover(tmp_path, baseline, **request))
    assert _baseline(tmp_path, SECOND_DAY) == baseline
    assert sdk.execute_session_backfill_batch(**request).days == ((SECOND_DAY, 1),)
    assert _undo(tmp_path, older.batch_id)


@pytest.mark.parametrize("interrupt", [False, True])
def test_recovered_rewind_preserves_operator_edits_and_retry(tmp_path, interrupt, monkeypatch):
    diary = tmp_path / "dreams.md"
    diary.write_bytes(b"Prior operator note.\r\n")
    corpus = _corpus(tmp_path)
    corpus.parent.mkdir(parents=True)
    corpus.write_bytes(b"Earlier session.\r\nUnterminated line")
    _json(recall_store_path(tmp_path), {"version": 1, "entries": {"prior": {"snippet": "keep"}}})
    baseline = _baseline(tmp_path)
    request = _request(tmp_path)
    _legacy(tmp_path, **request)
    later = b"\nKeep this later operator note.\n"
    diary.write_bytes(diary.read_bytes() + later)
    batch_id = _recover(tmp_path, baseline, **request)
    if interrupt:
        publish = _history_batch._Change.publish

        def fail_after_diary(change, root):
            publish(change, root)
            if change.path == diary:
                raise OSError("Interrupted after diary rewind")

        with monkeypatch.context() as patch:
            patch.setattr(_history_batch._Change, "publish", fail_after_diary)
            with pytest.raises(OSError, match="Interrupted"):
                _undo(tmp_path, batch_id)
        assert (_journal(tmp_path) / "pending.json").exists()
    assert _undo(tmp_path, batch_id)
    assert not _undo(tmp_path, batch_id)
    assert diary.read_bytes() == baseline.diary + later
    assert corpus.read_bytes() == baseline.corpus[FIRST_DAY]
    assert json.loads(recall_store_path(tmp_path).read_bytes()) == json.loads(baseline.recall)
    assert not _ledger(tmp_path).list("main")


def test_journaled_suffix_must_be_undone_before_recovering_the_same_scope(tmp_path):
    def on_day(rows, day):
        return _request(tmp_path, events={"first": rows}, from_day=day, to_day=day)

    # January 3 pins the cursor. The second January 2 message reuses its diary
    # block, so only the newer receipt reveals who owns the hash at the tail.
    original = [_message(day=2), _message(day=1)]
    older = sdk.execute_session_backfill_batch(**on_day(original, SECOND_DAY), apply=True)
    baseline = _baseline(tmp_path)
    rows = original + [_message(day=0), _message(day=1, offset=1000)]
    legacy = on_day(rows, FIRST_DAY)
    _legacy(tmp_path, **legacy)
    newer = sdk.execute_session_backfill_batch(**on_day(rows, SECOND_DAY), apply=True)
    assert newer.candidate_count == 1 and newer.written_diary_entries == 0

    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict) as caught:
        sdk.recover_legacy_session_backfill_batch(**legacy, baseline=baseline)
    assert caught.value.batch_id == newer.batch_id
    assert _published(tmp_path) == before

    assert _undo(tmp_path, newer.batch_id)
    assert _undo(tmp_path, _recover(tmp_path, baseline, **legacy))
    assert _baseline(tmp_path) == baseline
    assert _undo(tmp_path, older.batch_id)
