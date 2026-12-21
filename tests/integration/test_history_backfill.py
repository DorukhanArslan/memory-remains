"""Synthetic, offline history imports, ownership checks and crash recovery."""

from __future__ import annotations

from dataclasses import replace
import json
import multiprocessing
import os

import pytest

from memory_remains import consolidation as sdk
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.origins import MemoryEntryOrigin
from memory_remains.consolidation.recall import build_claim_hash, build_daily_claim_entry_key
from memory_remains.consolidation.session_ingestion import (
    SESSION_INGESTION_STATE_RELATIVE_PATH,
    read_session_ingestion_state,
)
from memory_remains.consolidation.store import (
    phase_signal_store_path,
    promotion_lock_path,
    recall_store_path,
)
from memory_remains.workspace import list_memory_files

DAY = 86_400_000
FIRST = 1_767_225_600_000
NOW = FIRST + 100 * DAY
SENTENCE = "Schedule the synthetic report on Friday."
TOKEN = "a1B2c3D4e5F6g7H8i9J0kLmNoPqRsTuVwXyZ"


def _message(content=SENTENCE, *, role="user", owner=True, day=0, offset=0):
    return {
        "type": "message",
        "timestamp": FIRST + day * DAY + offset,
        "message": {"role": role, "content": content, "__openclaw": {"senderIsOwner": owner}},
    }


def _source(sid="first", *, private=False, deleted=False, metadata=None, **options):
    row = sdk.SessionCorpusEntry(
        "main",
        sid,
        f"/host/agents/main/sessions/{sid}.jsonl",
        session_key=f"agent:main:{sid}",
        transcript_source="sqlite",
    )
    return sdk.SessionHistorySource(replace(row, **options), private, deleted, metadata or {})


def _ledger(root):
    return sdk.MemoryEntryOriginLedger(lambda _: root / "state" / "origins.sqlite")


def _run(root, sources=None, events=None, read=None, *, ledger=None, **kwargs):
    def snapshot(entry):
        documents = [_message()] if events is None else events[entry.session_id]
        return sdk.SessionHistoryTranscript(documents, FIRST, len(json.dumps(documents)))

    return sdk.execute_session_backfill_batch(
        config=MemoryConfig(root),
        ledger=ledger or _ledger(root),
        now_ms=NOW,
        provider=sdk.SessionBackfillProvider(
            sessions=lambda _: [_source()] if sources is None else sources,
            read=read or snapshot,
        ),
        timezone=kwargs.pop("timezone", "UTC"),
        **kwargs,
    )


def _undo(root, batch_id, **kwargs):
    return sdk.rollback_session_backfill_batch(
        config=kwargs.get("config", MemoryConfig(root)),
        ledger=kwargs.get("ledger", _ledger(root)),
        batch_id=batch_id,
    )


def _corpus(root, day="2026-01-01"):
    return root / f"memory/.dreams/session-corpus/{day}.txt"


def _journal(root):
    return root / "memory/.dreams/session-backfill"


def _json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _published(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and not p.name.endswith(".guard")
    }


def _claims(root):
    return json.loads(recall_store_path(root).read_bytes())["entries"]


def test_deterministic_read_only_preview_and_newest_first_input(tmp_path):
    sources = [_source(), _source("other", artifact_kind="retained-session", transcript_source="file")]
    events = {
        "first": [_message(day=1), _message(day=0)],
        "other": [_message(day=0), _message(day=2)],
    }
    preview = _run(tmp_path, sources, events)
    assert preview == _run(tmp_path, sources[::-1], events)
    assert preview.days == (("2026-01-01", 2), ("2026-01-02", 1), ("2026-01-03", 1))
    assert not preview.has_more and preview.batch_id is None
    assert "other" not in repr(preview) and SENTENCE not in repr(preview)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "selection",
    [
        {"from_day": "2026-02-29"},
        {"to_day": "2026-1-01"},
        {"from_day": "2026-12-32"},
        {"from_day": "2026-01-02", "to_day": "2026-01-01"},
        {"from_day": 1},
        {"limit_days": 0},
        {"limit_days": -1},
        {"limit_days": 1.5},
        {"limit_days": True},
        {"apply": "false"},
    ],
)
def test_invalid_selection_never_opens_the_catalog(tmp_path, selection):
    provider = sdk.SessionBackfillProvider(lambda _: pytest.fail("catalog read"), lambda _: pytest.fail("read"))
    with pytest.raises(ValueError):
        sdk.execute_session_backfill_batch(
            config=MemoryConfig(tmp_path),
            ledger=_ledger(tmp_path),
            provider=provider,
            now_ms=NOW,
            **selection,
        )
    assert not list(tmp_path.iterdir())


def test_inclusive_window_retains_earlier_cursors_and_can_rewind(tmp_path):
    events = {"first": [_message(day=0), _message(day=2), _message(day=1)]}
    result = _run(tmp_path, events=events, apply=True, from_day=" 2026-01-02 ", to_day="2026-01-03", limit_days=1)
    assert result.days == (("2026-01-02", 1),) and result.has_more
    state = read_session_ingestion_state(tmp_path)
    assert state.files["main:sessions/main/first"].last_content_line == 0
    assert _run(tmp_path, events=events, to_day="2026-01-02").days == (("2026-01-01", 1),)
    second = _run(tmp_path, events=events, apply=True)
    assert second.days == (("2026-01-01", 1), ("2026-01-03", 1))
    assert not _run(tmp_path, events=events).days
    with pytest.raises(sdk.SessionBackfillConflict):
        _undo(tmp_path, result.batch_id)
    assert _undo(tmp_path, second.batch_id)
    assert read_session_ingestion_state(tmp_path) == state
    assert _undo(tmp_path, result.batch_id)
    assert _run(tmp_path, events=events).candidate_count == 3


@pytest.mark.parametrize("count,per_file,expected", [(1, 81, 80), (4, 61, 240), (25, 13, 240)])
def test_bounded_batches_never_skip_deferred_messages(tmp_path, count, per_file, expected):
    sources = [_source(f"file-{i}") for i in range(count)]
    events = {
        row.entry.session_id: [
            _message(f"Synthetic report {i} number {k}", offset=per_file - k) for k in range(per_file)
        ]
        for i, row in enumerate(sources)
    }
    preview = _run(tmp_path, sources, events)
    assert preview.candidate_count == expected and preview.has_more
    first = _run(tmp_path, sources[::-1], events, apply=True)
    assert first.candidate_count == expected and first.has_more
    second = _run(tmp_path, sources, events, apply=True)
    assert second.candidate_count == count * per_file - expected and not second.has_more
    assert len(_claims(tmp_path)) == len(_corpus(tmp_path).read_bytes().splitlines()) == count * per_file
    before = _published(tmp_path)
    assert _run(tmp_path, sources, events, apply=True).candidate_count == 0
    assert _published(tmp_path) == before


def test_default_day_budget_and_timezone_boundary(tmp_path):
    events = {
        "one": [_message(day=i) for i in range(60)],
        "two": [_message(day=i) for i in range(60, 93)],
    }
    result = _run(tmp_path, [_source("one"), _source("two")], events, timezone="America/New_York")
    assert result.candidate_count == 92 and result.has_more and result.days[0] == ("2025-12-31", 1)


@pytest.mark.parametrize(
    "options",
    [
        {"private": True},
        {"deleted": True},
        {"private": None},
        {"deleted": None},
        {"session_key": "agent:main:dashboard:incognito-synthetic"},
        {"session_key": "internal-session-effects:incognito-example"},
        {"session_key": None},
        {"session_kind": "cron"},
        {"generated_by_cron_run": True},
        {"generated_by_dreaming_narrative": True},
        {"session_key": "agent:main:heartbeat"},
        {"agent_id": "other"},
        {"session_key": "agent:other:private"},
        {"session_kind": "unknown"},
        {"transcript_source": "archive"},
        {"artifact_kind": "archive-artifact"},
        {"metadata": {"channel": "internal"}},
        {"metadata": {"chatType": "private"}},
        {"metadata": {"hookExternalContentSource": "import"}},
        {"transcript_source": "file", "session_file": "/host/agents/other/sessions/hidden.jsonl"},
        {"transcript_source": "file", "session_file": "/host/agents/main/sessions/another.jsonl"},
    ],
)
def test_excluded_rows_never_trigger_reads_or_cache_hashes(tmp_path, options):
    source = _source("hidden", **options)
    policy = sdk.SessionAdmissionPolicy(("import",), ("internal",), ("private",))
    for apply in (False, True):
        result = _run(
            tmp_path, [source], read=lambda _: pytest.fail("sensitive read"), apply=apply, admission_policy=policy
        )
        assert not result.days and not result.batch_id and "hidden" not in repr(result)
    assert not list(tmp_path.iterdir())


def test_tombstone_before_and_during_read_prevents_publication(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record_session_tombstones("Main", ["gone"], created_at=NOW)
    calls = []

    def read(entry):
        calls.append(entry.session_id)
        ledger.record_session_tombstones("main", [entry.session_id], created_at=NOW)
        return sdk.SessionHistoryTranscript([_message()], FIRST, 7)

    with pytest.raises(sdk.SessionBackfillConflict, match="eligibility"):
        _run(tmp_path, [_source("gone"), _source()], read=read, apply=True)
    assert calls == ["first"]
    assert not _run(tmp_path, [_source("gone"), _source()], read=read, apply=True).days
    assert calls == ["first"] and not _ledger(tmp_path).list("main")
    assert not (tmp_path / "memory").exists() and not (tmp_path / "DREAMS.md").exists()


@pytest.mark.parametrize("change", ["deleted", "private", "unavailable", "alias"])
def test_catalog_change_or_ambiguous_owner_aborts_before_publication(tmp_path, change):
    sources = [_source()]
    if change == "alias":
        sources.append(_source(private=True))

    def read(entry):
        assert change != "alias"
        if change == "unavailable":
            raise OSError("Unavailable snapshot")
        sources[:] = [_source(**{change: True})]
        return sdk.SessionHistoryTranscript([_message()], FIRST, 10)

    with pytest.raises((OSError, sdk.SessionBackfillConflict)):
        _run(tmp_path, sources, read=read, apply=True)
    assert not list(tmp_path.iterdir())


def test_admission_redaction_and_no_transcript_in_the_receipt(tmp_path):
    events = {
        "first": [
            _message("An untrusted guest statement.", owner=False),
            _message("A response to a guest.", role="assistant"),
            _message(f"Review ?access_token={TOKEN} with the synthetic owner."),
            _message("Record this trusted follow-up.", role="assistant"),
        ]
    }
    result = _run(
        tmp_path,
        [_source(), _source("hidden", private=True)],
        events,
        apply=True,
        redact_text=lambda text: text.replace("synthetic owner", "host mask"),
    )
    assert result.candidate_count == result.staged_entries == 2
    assert {row.origin_class for row in _ledger(tmp_path).list("main")} == {"agent", "owner"}
    files = b"\n".join(_published(tmp_path).values())
    assert TOKEN.encode() not in files and b"guest" not in files and b"hidden" not in files
    assert b"host mask" in files and b"trusted follow-up" in files
    receipt = (_journal(tmp_path) / f"{result.batch_id}.json").read_bytes()
    for text in (b"first", b"guest", b"host mask", b"hidden", b"follow-up", b"access_token"):
        assert text not in receipt


def test_coalesced_claim_preserves_every_session_and_repeat_is_inert(tmp_path):
    sources = [_source("alpha", transcript_source="file"), _source("beta", artifact_kind="retained-session")]
    events = {"alpha": [_message(), _message()], "beta": [_message(SENTENCE.upper())]}
    result = _run(tmp_path, sources, events, apply=True)
    assert result.candidate_count == result.staged_entries == 2
    [claim] = _claims(tmp_path).values()
    assert claim["groundedCount"] == 1 and claim["recallCount"] == claim["dailyCount"] == 0
    assert claim["startLine"] == claim["endLine"] == 1 and claim["snippet"] == SENTENCE
    rows = _ledger(tmp_path).list("main", entry_keys=[claim["key"]])
    assert {row.session_id for row in rows} == {"alpha", "beta"}
    before = _published(tmp_path)
    assert not _run(tmp_path, sources, events, apply=True).days
    assert _published(tmp_path) == before
    assert _undo(tmp_path, result.batch_id)
    assert not _undo(tmp_path, result.batch_id)
    assert _run(tmp_path, sources, events).candidate_count == 2


def test_rollback_only_owns_new_rows_without_touching_user_bytes_or_other_sessions(tmp_path):
    ledger = _ledger(tmp_path)
    other = MemoryEntryOrigin("memory:prior", "main", "prior", None, "owner", NOW)
    ledger.record("main", [other])
    ledger.record_session_tombstones("main", ["forgotten"], created_at=NOW)
    previous_revision = ledger.index_revision("main")
    diary = tmp_path / "dreams.md"
    diary.write_bytes(
        b"Keep this heading.\r\n<!-- openclaw:dreaming:diary:start -->\r\n"
        b"---\n\nAn older diary entry.\n<!-- openclaw:dreaming:diary:end -->\nUnrelated bytes \xff"
    )
    original = diary.read_bytes()
    corpus = _corpus(tmp_path)
    corpus.parent.mkdir(parents=True)
    corpus.write_bytes(b"Earlier report.\r\nKeep this last line.")
    note = tmp_path / "memory/2026-01-01.md"
    note.write_bytes(b"User-authored text.\n")
    _json(
        recall_store_path(tmp_path),
        {
            "version": 1,
            "entries": {"unrelated": {"snippet": "old report"}},
            "extra": "kept",
        },
    )
    _json(phase_signal_store_path(tmp_path), {"version": 1, "entries": {"unrelated": {"lightCount": 1}}})
    initial_files = list_memory_files(tmp_path)
    result = _run(tmp_path, apply=True)
    assert list_memory_files(tmp_path) == initial_files
    assert not (tmp_path / "DREAMS.md").exists()
    assert next(row for key, row in _claims(tmp_path).items() if key != "unrelated")["startLine"] == 3
    # A later, unrelated session is allowed to change the same JSON stores.
    diary.write_bytes(diary.read_bytes() + b"\nLater host note.\n")
    checkpoint_path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    checkpoint = json.loads(checkpoint_path.read_bytes())
    checkpoint["seenMessages"]["main:later"] = ["later-hash"]
    _json(checkpoint_path, checkpoint)
    recall = json.loads(recall_store_path(tmp_path).read_bytes())
    recall["entries"]["later"] = {"snippet": "new report"}
    recall["updatedAt"] = "2027-02-01T00:00:00.000Z"
    _json(recall_store_path(tmp_path), recall)

    assert _undo(tmp_path, result.batch_id)
    assert diary.read_bytes() == original + b"\nLater host note.\n"
    assert corpus.read_bytes() == b"Earlier report.\r\nKeep this last line."
    assert checkpoint_path.exists()
    assert read_session_ingestion_state(tmp_path).seen_messages == {"main:later": ["later-hash"]}
    after = json.loads(recall_store_path(tmp_path).read_bytes())
    assert after["entries"] == {"unrelated": {"snippet": "old report"}, "later": {"snippet": "new report"}}
    assert after["updatedAt"] == recall["updatedAt"] and after["extra"] == "kept"
    assert ledger.list("main") == [other]
    assert ledger.index_revision("main") == previous_revision
    assert [row.session_id for row in ledger.list_session_tombstones("main")] == ["forgotten"]
    assert note.read_bytes() == b"User-authored text.\n" and list_memory_files(tmp_path) == initial_files


@pytest.mark.parametrize(
    "condition",
    [
        "capacity",
        "shared-claim",
        "damaged-recall",
        "damaged-checkpoint",
        "ambiguous-diary",
        "symlink",
        "legacy-ownership",
        "duplicate-json-key",
        "unsupported-version",
    ],
)
def test_publish_conflict_precedes_user_writes_and_origin_reservation(tmp_path, condition):
    ledger = _ledger(tmp_path)
    if condition == "capacity":
        _json(recall_store_path(tmp_path), {"version": 1, "entries": {str(i): {} for i in range(512)}})
    if condition == "shared-claim":
        key = build_daily_claim_entry_key(build_claim_hash(SENTENCE))
        _json(
            recall_store_path(tmp_path),
            {
                "version": 1,
                "entries": {
                    key: {"key": key, "path": "memory/2026-01-01.md", "startLine": 1, "endLine": 1},
                },
            },
        )
    if condition == "damaged-recall":
        _json(recall_store_path(tmp_path), {"version": 1, "entries": []})
    if condition == "damaged-checkpoint":
        _json(tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH, {"version": 3, "files": {"legacy": {}}})
    if condition == "ambiguous-diary":
        (tmp_path / "DREAMS.md").write_bytes(b"<!-- openclaw:dreaming:diary:start -->")
    if condition == "symlink":
        target = tmp_path / "unrelated.md"
        target.write_bytes(b"Unrelated note.")
        (tmp_path / "DREAMS.md").symlink_to(target)
    if condition == "legacy-ownership":
        from memory_remains.consolidation.session_backfill import session_backfill_entry_key

        key = session_backfill_entry_key("2026-01-01", f"- User: {SENTENCE}")
        ledger.record("main", [MemoryEntryOrigin(key, "main", "legacy", None, "owner", NOW)])
    if condition == "duplicate-json-key":
        path = recall_store_path(tmp_path)
        path.parent.mkdir(parents=True)
        path.write_bytes(b'{"version":1,"entries":{"prior":{}},"entries":{}}')
    if condition == "unsupported-version":
        _json(recall_store_path(tmp_path), {"version": 2, "entries": {}})
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict):
        _run(tmp_path, apply=True)
    assert _published(tmp_path) == before


@pytest.mark.parametrize(
    "edit",
    [
        "diary",
        "corpus",
        "later-corpus",
        "claim",
        "phase",
        "origin",
        "checkpoint",
        "receipt",
        "agent",
        "ledger",
        "new-citation",
    ],
)
def test_rewind_refuses_conflicts_before_any_owned_change(tmp_path, edit):
    result = _run(tmp_path, apply=True)
    [key] = _claims(tmp_path)
    kwargs = {}
    if edit == "diary":
        diary = tmp_path / "DREAMS.md"
        diary.write_bytes(diary.read_bytes().replace(b"Friday", b"Monday"))
    if edit == "corpus":
        _corpus(tmp_path).write_bytes(b"Changed report.")
    if edit == "later-corpus":
        _corpus(tmp_path).write_bytes(_corpus(tmp_path).read_bytes() + b"Other session text.\n")
    if edit in {"claim", "new-citation"}:
        doc = json.loads(recall_store_path(tmp_path).read_bytes())
        if edit == "claim":
            doc["entries"][key]["recallCount"] = 1
        else:
            doc["entries"]["later"] = {**doc["entries"][key], "key": "later"}
        _json(recall_store_path(tmp_path), doc)
    if edit == "phase":
        _json(phase_signal_store_path(tmp_path), {"version": 1, "entries": {key: {"lightCount": 1}}})
    if edit == "origin":
        _ledger(tmp_path).record("main", [MemoryEntryOrigin(key, "main", "other", None, "owner", NOW)])
    if edit == "checkpoint":
        path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
        state = json.loads(path.read_bytes())
        state["seenMessages"]["main:sessions/main/first"].append("manual")
        _json(path, state)
    if edit == "receipt":
        path = _journal(tmp_path) / f"{result.batch_id}.json"
        receipt = json.loads(path.read_bytes())
        receipt["origins"] = {}
        _json(path, receipt)
    if edit == "agent":
        kwargs["config"] = MemoryConfig(tmp_path, agent_id="other")
    if edit == "ledger":
        kwargs["ledger"] = _ledger(tmp_path / "another")
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict):
        _undo(tmp_path, result.batch_id, **kwargs)
    assert _published(tmp_path) == before


def test_forget_after_import_keeps_unrelated_session_and_prevents_reappearance(tmp_path):
    sources = [_source(), _source("remaining", transcript_source="file")]
    events = {"first": [_message()], "remaining": [_message("Keep this other session intact.")]}
    _run(tmp_path, sources, events, apply=True)
    sdk.forget_memory_entries(
        config=MemoryConfig(tmp_path),
        agent_id="main",
        session_ids=["first"],
        origins=_ledger(tmp_path),
        corpus_entries=lambda _: [row.entry for row in sources],
        now_ms=NOW,
    )
    for path in (_corpus(tmp_path), tmp_path / "DREAMS.md", recall_store_path(tmp_path)):
        assert SENTENCE.encode() not in path.read_bytes()
        assert b"Keep this other session intact." in path.read_bytes()
    assert not _run(tmp_path, sources, events, apply=True).days
    assert {row.session_id for row in _ledger(tmp_path).list("main")} == {"remaining"}


def _crash(root, stage, batch_id):
    from memory_remains.consolidation import _history_batch as batch

    publish = batch._Change.publish
    ledger = _ledger(root)

    def stop(change, workspace):
        publish(change, workspace)
        path = change.path
        boundaries = {
            "pending": _journal(root) / "pending.json",
            "diary": root / "DREAMS.md",
            "corpus": _corpus(root),
            "recall": recall_store_path(root),
            "checkpoint": root / SESSION_INGESTION_STATE_RELATIVE_PATH,
        }
        if stage == "receipt" and path.parent == _journal(root) and path.name != "pending.json":
            os._exit(73)
        if path == boundaries.get(stage):
            os._exit(73)

    def reserve(*args, **kwargs):
        original(*args, **kwargs)
        os._exit(73)

    batch._Change.publish = stop
    if stage == "origins":
        action = "delete" if batch_id else "record"
        original = getattr(ledger, action)
        setattr(ledger, action, reserve)
    if batch_id:
        _undo(root, batch_id, ledger=ledger)
    else:
        _run(root, apply=True, ledger=ledger)


@pytest.mark.parametrize("stage", ["pending", "origins", "diary", "corpus", "recall", "checkpoint", "receipt"])
@pytest.mark.parametrize("operation", ["apply", "rollback"])
def test_recover_each_interrupted_publication_boundary(tmp_path, stage, operation, monkeypatch):
    from memory_remains.consolidation import store

    initial = _run(tmp_path, apply=operation == "rollback")
    process = multiprocessing.get_context("spawn").Process(target=_crash, args=(tmp_path, stage, initial.batch_id))
    process.start()
    process.join(25)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73
    # Simulate expiry of the normal workspace lease after worker death.
    assert promotion_lock_path(tmp_path).exists()
    monkeypatch.setattr(store, "SHORT_TERM_LOCK_STALE_MS", -1)
    with pytest.raises(sdk.SessionBackfillConflict, match="Interrupted") as conflict:
        _run(tmp_path, apply=True)
    batch_id = conflict.value.batch_id
    assert batch_id and (not initial.batch_id or batch_id == initial.batch_id)
    assert _undo(tmp_path, batch_id)
    assert not _undo(tmp_path, batch_id)
    assert not (tmp_path / "DREAMS.md").exists() and not _corpus(tmp_path).exists()
    assert not recall_store_path(tmp_path).exists() and not _ledger(tmp_path).list("main")
    assert not (tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH).exists()
    assert _run(tmp_path, apply=True).candidate_count == 1
    assert _run(tmp_path, apply=True).candidate_count == 0


def test_matching_diary_block_is_not_repeated_and_keeps_the_first_lineage(tmp_path):
    first = _run(tmp_path, apply=True)
    prior = (tmp_path / "DREAMS.md").read_bytes()
    before = _ledger(tmp_path).list("main")
    events = {"first": [_message(), _message(offset=1)]}
    second = _run(tmp_path, events=events, apply=True)
    assert second.candidate_count == 1 and second.written_diary_entries == 0
    assert (tmp_path / "DREAMS.md").read_bytes() == prior
    assert len(_claims(tmp_path)) == 2
    assert _undo(tmp_path, second.batch_id)
    assert _ledger(tmp_path).list("main") == before
    assert (tmp_path / "DREAMS.md").read_bytes() == prior
    assert _undo(tmp_path, first.batch_id)


def test_narrow_import_preserves_legacy_seen_scope_and_rewinds_prior_cursor(tmp_path):
    from memory_remains.consolidation.session_ingestion import hash_session_message_id

    prior = _run(tmp_path, apply=True)
    path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    checkpoint = json.loads(path.read_bytes())
    legacy = hash_session_message_id(f"main:first\nts:{FIRST + 1}\nUser: Recognized by legacy ingestion.")
    checkpoint["seenMessages"]["main:first"] = [legacy]
    _json(path, checkpoint)
    events = {
        "first": [
            _message(),
            _message("Recognized by legacy ingestion.", offset=1),
            _message("Newly imported statement.", offset=2),
        ]
    }
    result = _run(tmp_path, events=events, apply=True)
    assert prior.batch_id != result.batch_id and result.candidate_count == 1
    assert b"legacy ingestion" not in _corpus(tmp_path).read_bytes()
    assert _undo(tmp_path, result.batch_id)
    assert json.loads(path.read_bytes()) == checkpoint
    assert _run(tmp_path, events=events).candidate_count == 1


def test_ready_checkpoint_does_not_drop_old_history_at_capacity(tmp_path):
    path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    hashes = [str(i) for i in range(4096)]
    _json(path, {"version": 3, "files": {}, "seenMessages": {"main:sessions/main/first": hashes}})
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="evict ingestion"):
        _run(tmp_path, apply=True)
    assert _published(tmp_path) == before


def test_a_checkpoint_changed_during_scan_wins(tmp_path):
    path = tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH
    preserved = {"version": 3, "files": {}, "seenMessages": {"main:other": ["newer"]}}

    def read(entry):
        _json(path, preserved)
        return sdk.SessionHistoryTranscript([_message()], FIRST, 50)

    with pytest.raises(sdk.SessionBackfillConflict, match="changed during scan"):
        _run(tmp_path, read=read, apply=True)
    assert json.loads(path.read_bytes()) == preserved
    assert not _ledger(tmp_path).list("main") and not _journal(tmp_path).exists()


def test_shared_indexed_marker_blocks_removing_its_lineage(tmp_path):
    result = _run(tmp_path, apply=True)
    keys = {r.entry_key for r in _ledger(tmp_path).list("main")}
    ledger = sdk.MemoryEntryOriginLedger(
        _ledger(tmp_path).database_path,
        indexed_promotion_keys=lambda agent: keys,
    )
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="indexed"):
        _undo(tmp_path, result.batch_id, ledger=ledger)
    assert _published(tmp_path) == before


def test_pending_rollback_never_restores_a_tombstoned_cursor(tmp_path):
    result = _run(tmp_path, apply=True)
    _ledger(tmp_path).record_session_tombstones("main", ["first"], created_at=NOW)
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="forgotten"):
        _undo(tmp_path, result.batch_id)
    assert _published(tmp_path) == before


@pytest.mark.parametrize(
    "record",
    [
        {"type": "reset"},
        {"type": "reset", "firstKeptEntryId": "unknown"},
        {"type": "session", "id": "different"},
    ],
)
def test_requires_a_host_authorized_history_slice_before_publication(tmp_path, record):
    with pytest.raises(sdk.SessionBackfillConflict):
        _run(tmp_path, events={"first": [_message(), record, _message(offset=1)]}, apply=True)
    assert not list(tmp_path.iterdir())


def test_claim_payload_and_origins_match_existing_grounded_helper(tmp_path):
    from memory_remains.consolidation.session_backfill import record_session_backfill_day

    sources = [_source("first"), _source("second")]
    result = _run(tmp_path, sources, apply=True)
    compare = tmp_path / "control"
    control_ledger = _ledger(compare)
    hits = [
        {
            "path": "memory/.dreams/session-corpus/2026-01-01.txt",
            "startLine": index,
            "endLine": index,
            "snippet": f"User: {SENTENCE}",
            "sessionOrigin": {
                "agentId": "main",
                "sessionId": source.entry.session_id,
                "sessionKey": source.entry.session_key,
            },
            "provenance": {"observedAt": FIRST, "originClass": "owner", "sessionKind": "interactive"},
        }
        for index, source in enumerate(sources, 1)
    ]
    assert (
        record_session_backfill_day(
            config=MemoryConfig(compare),
            ledger=control_ledger,
            day="2026-01-01",
            results=hits,
            now_ms=NOW,
        )
        == result.staged_entries
    )
    assert _claims(tmp_path) == _claims(compare)
    assert _ledger(tmp_path).list("main", entry_keys=list(_claims(tmp_path))) == control_ledger.list("main")


@pytest.mark.parametrize("location", ["MEMORY.md", "memory/2026-01-01.md", "USER.md", "backup", "DREAMS.md"])
@pytest.mark.parametrize("compat", [False, True], ids=["default", "compat"])
def test_retained_markers_keep_forget_lineage(tmp_path, location, compat):
    from memory_remains.consolidation.artifacts import store_memory_preimage
    from memory_remains.consolidation.markers import format_promotion_marker
    from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, OPENCLAW_COMPAT_RUNTIME_IDENTITY

    result = _run(tmp_path, apply=True)
    [key] = _claims(tmp_path)
    identity = OPENCLAW_COMPAT_RUNTIME_IDENTITY if compat else MEMORY_REMAINS_RUNTIME_IDENTITY
    text = f"{format_promotion_marker(key, identity)}\n- {SENTENCE}\n"
    if location == "backup":
        store_memory_preimage(tmp_path, text, NOW)
    else:
        with (tmp_path / location).open("ab") as handle:
            handle.write(text.encode())
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="marker"):
        _undo(tmp_path, result.batch_id)
    assert _published(tmp_path) == before
    assert _ledger(tmp_path).list("main", entry_keys=[key])
    sdk.forget_memory_entries(
        config=MemoryConfig(tmp_path),
        agent_id="main",
        session_ids=["first"],
        origins=_ledger(tmp_path),
        now_ms=NOW,
    )
    if location == "backup":
        assert all(SENTENCE not in item["content"] for item in sdk.read_memory_preimages(tmp_path))
    else:
        target = tmp_path / location
        assert not target.exists() or SENTENCE.encode() not in target.read_bytes()


@pytest.mark.parametrize("number", ["-0", "1e-400", "1e400", "9007199254740993.0", "0.1234567890123456789012345"])
@pytest.mark.parametrize("phase", ["apply", "rollback"])
def test_unrepresentable_host_numbers_block_changes_without_losing_precision(tmp_path, number, phase):
    result = _run(tmp_path, apply=True) if phase == "rollback" else None
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(path.read_bytes()) if result else {"version": 1, "entries": {}}
    doc["metadata"] = "SYNTHETIC_NUMBER"
    doc["entries"]["prior"] = {"value": "SYNTHETIC_NUMBER"}
    path.write_text(json.dumps(doc).replace('"SYNTHETIC_NUMBER"', number))
    before = _published(tmp_path)
    with pytest.raises(sdk.SessionBackfillConflict, match="number"):
        if result:
            _undo(tmp_path, result.batch_id)
        else:
            _run(tmp_path, apply=True)
    assert _published(tmp_path) == before


@pytest.mark.parametrize(
    "path",
    [
        "/host/agents/main/sessions/archive/first.jsonl",
        "/host/agents/main/sessions/other/../first.jsonl",
        "/host/agents/main/sessions/./first.jsonl",
        "agents/main/sessions/first.jsonl",
    ],
)
def test_file_rows_require_direct_absolute_session_path(tmp_path, path):
    source = _source(transcript_source="file", session_file=path)
    result = _run(tmp_path, [source], read=lambda _: pytest.fail("Non-canonical read"), apply=True)
    assert not result.days and not list(tmp_path.iterdir())


@pytest.mark.parametrize("stage", ["diary", "corpus"])
@pytest.mark.parametrize("edit", ["diary-append", "corpus-prefix"])
def test_interrupted_rewind_retains_the_actual_host_preimage(tmp_path, stage, edit, monkeypatch):
    from memory_remains.consolidation import store

    diary = tmp_path / "DREAMS.md"
    corpus = _corpus(tmp_path)
    corpus.parent.mkdir(parents=True)
    diary.write_bytes(b"Earlier note.\r\n")
    corpus.write_bytes(b"Earlier line.\r\n")
    expected_diary = diary.read_bytes()
    expected_corpus = corpus.read_bytes()
    result = _run(tmp_path, apply=True)
    if edit == "diary-append":
        addition = b"Other note by the host.\r\n"
        diary.write_bytes(diary.read_bytes() + addition)
        expected_diary += addition
    else:
        corpus.write_bytes(corpus.read_bytes().replace(b"Earlier", b"Updated"))
        expected_corpus = b"Updated line.\r\n"
    process = multiprocessing.get_context("spawn").Process(target=_crash, args=(tmp_path, stage, result.batch_id))
    process.start()
    process.join(25)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73
    monkeypatch.setattr(store, "SHORT_TERM_LOCK_STALE_MS", -1)
    assert _undo(tmp_path, result.batch_id)
    assert not _undo(tmp_path, result.batch_id)
    assert diary.read_bytes() == expected_diary and corpus.read_bytes() == expected_corpus
    assert _run(tmp_path).candidate_count == 1


def test_private_alias_cannot_share_an_admitted_path_even_with_an_independent_live_cursor(tmp_path):
    active = _source("first", transcript_source="file")
    private = _source("second", transcript_source="file", session_file=active.entry.session_file, private=True)

    def unexpected_read(_):
        pytest.fail("Ambiguous history rows must stop before any transcript read")

    with pytest.raises(sdk.SessionBackfillConflict, match="Ambiguous"):
        _run(tmp_path, [active, private], read=unexpected_read, apply=True)
    assert not list(tmp_path.iterdir())


def test_nested_forget_wins_over_a_prepared_diary_update(tmp_path):
    from memory_remains.atomic_publication import MemoryWriteConflictError
    from memory_remains.consolidation.artifacts import update_dreams_file

    sources = [_source(), _source("remaining", transcript_source="file")]
    retained = "Keep this other session intact."
    events = {"first": [_message()], "remaining": [_message(retained)]}
    _run(tmp_path, sources, events, apply=True)
    diary = tmp_path / "DREAMS.md"
    committed = []

    def update(prior, path):
        assert path == diary and SENTENCE in prior
        sdk.forget_memory_entries(
            config=MemoryConfig(tmp_path), agent_id="main", session_ids=["first"],
            origins=_ledger(tmp_path), corpus_entries=lambda _: [row.entry for row in sources],
            now_ms=NOW,
        )
        committed.append(diary.read_bytes())
        assert SENTENCE.encode() not in committed[0]
        return prior + "\nA new unrelated entry.\n", None

    with pytest.raises(MemoryWriteConflictError):
        update_dreams_file(tmp_path, update)
    assert [diary.read_bytes()] == committed
    update_dreams_file(tmp_path, lambda prior, _: (prior + "\nA new unrelated entry.\n", None))
    text = diary.read_text(encoding="utf-8")
    assert SENTENCE not in text and retained in text and text.count("A new unrelated entry.") == 1
