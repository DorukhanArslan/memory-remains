"""Grounded REM previews own diary facts without consuming session history."""

import pytest

from memory_remains import consolidation as sdk
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import _history_batch
from memory_remains.consolidation.session_backfill import session_backfill_entry_key
from memory_remains.consolidation.session_ingestion import SESSION_INGESTION_STATE_RELATIVE_PATH
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from tests.integration.test_history_backfill import (
    FIRST,
    NOW,
    TOKEN,
    _corpus,
    _journal,
    _ledger,
    _message,
    _published,
    _run,
    _source,
    _undo,
)


def _assert_no_ingestion(root):
    assert not _corpus(root).parent.exists()
    assert not recall_store_path(root).exists()
    assert not phase_signal_store_path(root).exists()
    assert not (root / SESSION_INGESTION_STATE_RELATIVE_PATH).exists()


def _forget(root, sources, selected):
    return sdk.forget_memory_entries(
        config=MemoryConfig(root),
        agent_id="main",
        session_ids=[selected],
        origins=_ledger(root),
        corpus_entries=lambda _: [row.entry for row in sources],
        now_ms=NOW,
    )


@pytest.mark.parametrize("options", [{"apply": True, "rem": True}, {"rem": "false"}])
def test_invalid_rem_mode_rejected_before_catalog_access(tmp_path, options):
    provider = sdk.SessionBackfillProvider(
        lambda _: pytest.fail("catalog"), lambda _: pytest.fail("read")
    )
    with pytest.raises(ValueError):
        sdk.execute_session_backfill_batch(
            config=MemoryConfig(tmp_path),
            ledger=_ledger(tmp_path),
            provider=provider,
            now_ms=NOW,
            **options,
        )
    assert not list(tmp_path.iterdir())


def test_rem_runs_one_bounded_batch_and_leaves_both_days_for_apply(tmp_path):
    events = [
        _message("Owner prefers silver ribbons.", day=1),
        _message("Owner prefers **cobalt lanterns**."),
    ]
    provider = sdk.SessionBackfillProvider(
        lambda _: [_source()], lambda _: sdk.SessionHistoryTranscript(events, FIRST, 80)
    )
    result = sdk.run_session_backfill(
        config=MemoryConfig(tmp_path),
        ledger=_ledger(tmp_path),
        provider=provider,
        now_ms=NOW,
        timezone="UTC",
        rem=True,
        limit_days=1,
    )
    assert result.batch_count == 1 and result.days == (("2026-01-01", 1),) and result.has_more
    assert result.written_diary_entries == 1 and result.staged_entries == 0
    [batch_id] = result.batch_ids
    assert (_journal(tmp_path) / f"{batch_id}.json").is_file()
    diary = (tmp_path / "DREAMS.md").read_text()
    assert "cobalt lanterns" in diary and "**cobalt" not in diary and "silver ribbons" not in diary
    origins = _ledger(tmp_path).list("main")
    assert origins and all(row.entry_key in diary for row in origins)
    _assert_no_ingestion(tmp_path)

    before = _published(tmp_path)
    again = _run(tmp_path, events={"first": events}, rem=True, limit_days=1)
    assert again.days == result.days and again.has_more
    assert again.batch_id is None and again.written_diary_entries == again.staged_entries == 0
    assert _ledger(tmp_path).list("main") == origins
    assert _published(tmp_path) == before

    applied = _run(tmp_path, events={"first": events}, apply=True)
    assert applied.days == (("2026-01-01", 1), ("2026-01-02", 1))
    assert applied.staged_entries == 2
    assert not _run(tmp_path, events={"first": events}, rem=True).days


def test_rem_rechecks_visibility_and_redacts_before_rendering(tmp_path):
    ledger = _ledger(tmp_path)
    ledger.record_session_tombstones("main", ["gone"], created_at=NOW)
    sources = [_source("private", private=True), _source("gone"), _source()]
    events = [
        _message("Owner prefers a guest request.", owner=False),
        _message("Owner prefers a hidden note.\n> User: quoted transcript."),
        _message(f"Owner prefers amber lanterns. ?access_token={TOKEN}"),
    ]

    def read(entry):
        assert entry.session_id == "first"
        return sdk.SessionHistoryTranscript(events, FIRST, 120)

    result = _run(
        tmp_path,
        sources,
        read=read,
        rem=True,
        redact_text=lambda text: text.replace("amber", "blue"),
    )
    assert result.candidate_count == 1
    assert "blue lanterns" in (tmp_path / "DREAMS.md").read_text()
    assert {row.session_id for row in ledger.list("main")} == {"first"}
    files = b"\n".join(_published(tmp_path).values())
    for forbidden in (TOKEN, "amber", "guest request", "hidden note", "quoted transcript"):
        assert forbidden.encode() not in files
    receipt = (_journal(tmp_path) / f"{result.batch_id}.json").read_bytes()
    assert b"blue lanterns" not in receipt and b"first" not in receipt
    _assert_no_ingestion(tmp_path)


def test_rem_aborts_if_session_becomes_private_during_read(tmp_path):
    sources = [_source()]

    def read(entry):
        sources[:] = [_source(private=True)]
        return sdk.SessionHistoryTranscript([_message()], FIRST, 50)

    with pytest.raises(sdk.SessionBackfillConflict):
        _run(tmp_path, sources, read=read, rem=True)
    assert not list(tmp_path.iterdir())


def test_forget_removes_shared_rem_claim_and_preserves_independent_fact(tmp_path):
    diary = tmp_path / "DREAMS.md"
    diary.write_text("Keep this operator note.\n")
    sources = [_source(), _source("second")]
    events = {
        "first": [_message("Owner prefers **cobalt lanterns**; always use green tea.")],
        "second": [_message("Owner prefers silver ribbons; always use green tea.")],
    }
    _run(tmp_path, sources, events, rem=True)
    before = diary.read_text()
    shared = (
        "- [likely_durable] always use green tea. [memory/2026-01-01.md:3, memory/2026-01-01.md:4]"
    )
    assert before.count(shared) == 1 and "silver ribbons" in before
    key = session_backfill_entry_key("2026-01-01", shared)
    owners = _ledger(tmp_path).list("main", entry_keys=[key])
    assert {row.session_id for row in owners} == {"first", "second"}

    report = _forget(tmp_path, sources, "second")
    assert key in report.mixed_lineage_entry_keys and not report.refusals
    after = diary.read_text()
    assert "- [likely_durable] always use green tea." not in after and "silver ribbons" not in after
    assert "cobalt lanterns" in after and "Keep this operator note." in after
    assert {row.session_id for row in _ledger(tmp_path).list("main")} == {"first"}


@pytest.mark.parametrize(
    "source,selected,survivor",
    [("sqlite", "a_b", "abL1"), ("file", "a_b", "abL1"), ("sqlite", "work.jsonl", "work")],
)
def test_rem_preserves_citation_identity_next_to_similarly_named_sessions(
    tmp_path, source, selected, survivor
):
    diary = tmp_path / "DREAMS.md"
    operator = f"Operator note about [main/sessions/main/{survivor}#L5].\r\n".encode()
    diary.write_bytes(operator)
    sources = [_source(selected, transcript_source=source), _source(survivor)]
    events = {
        selected: [_message("Owner prefers cobalt lanterns.")],
        survivor: [_message("Owner prefers silver ribbons.")],
    }
    _run(tmp_path, sources, events, rem=True)
    before = diary.read_text()
    assert "cobalt lanterns" in before and "silver ribbons" in before
    _forget(tmp_path, sources, selected)
    after = diary.read_bytes()
    assert after.startswith(operator)
    assert b"cobalt lanterns" not in after and b"silver ribbons" in after
    assert {row.session_id for row in _ledger(tmp_path).list("main")} == {survivor}


@pytest.mark.parametrize("selected", ["foo", "FOO"])
def test_forget_either_source_of_a_casefolded_rem_fact(tmp_path, selected):
    sources = [_source("foo"), _source("FOO")]
    events = {row.entry.session_id: [_message("Owner prefers cobalt lanterns.")] for row in sources}
    diary = tmp_path / "DREAMS.md"
    _run(tmp_path, sources, events, rem=True)
    assert "cobalt lanterns" in diary.read_text()
    report = _forget(tmp_path, sources, selected)
    assert report.mixed_lineage_entry_keys and not report.refusals
    assert "cobalt lanterns" not in diary.read_text()


def test_forget_removes_a_mixed_rem_summary_with_multiple_visible_sources(tmp_path):
    diary = tmp_path / "DREAMS.md"
    operator = "Keep this separate operator note.\n"
    diary.write_text(operator)
    sources = [_source(), _source("second")]
    events = {
        "first": [_message("An independent blue lantern shines.")],
        "second": [_message("A familiar silver ribbon shimmers.")],
    }
    _run(tmp_path, sources, events, rem=True)
    lines = diary.read_text().splitlines()
    [summary] = [line for line in lines if "blue lantern" in line and "silver ribbon" in line]
    assert "[memory/2026-01-01.md:3, memory/2026-01-01.md:4]" in summary
    key = session_backfill_entry_key("2026-01-01", summary)
    report = _forget(tmp_path, sources, "second")
    assert key in report.mixed_lineage_entry_keys and not report.refusals
    after = diary.read_text()
    assert "silver ribbon" not in after and key not in after
    assert after.startswith(operator)


def test_rem_rollback_preserves_operator_edits_and_prior_ingestion(tmp_path):
    _run(tmp_path, apply=True)
    diary = tmp_path / "DREAMS.md"
    prior = diary.read_bytes()
    stores = (
        _corpus(tmp_path),
        recall_store_path(tmp_path),
        tmp_path / SESSION_INGESTION_STATE_RELATIVE_PATH,
    )
    original = [path.read_bytes() for path in stores]
    origins = _ledger(tmp_path).list("main")
    events = {"second": [_message("Owner prefers cobalt lanterns.")]}
    result = _run(tmp_path, [_source("second")], events, rem=True)
    assert result.batch_id and result.written_diary_entries == 1
    assert b"cobalt lanterns" in diary.read_bytes()
    assert [path.read_bytes() for path in stores] == original
    addition = b"\r\nLater operator note.\r\n"
    diary.write_bytes(diary.read_bytes() + addition)
    assert _undo(tmp_path, result.batch_id)
    assert not _undo(tmp_path, result.batch_id)
    assert diary.read_bytes() == prior + addition
    assert [path.read_bytes() for path in stores] == original
    assert _ledger(tmp_path).list("main") == origins


@pytest.mark.parametrize("boundary", ["before-origins", "after-diary"])
def test_interrupted_rem_can_be_rewound_and_retried(tmp_path, monkeypatch, boundary):
    diary = tmp_path / "DREAMS.md"
    prior = b"Keep this operator note.\n"
    diary.write_bytes(prior)
    ledger = _ledger(tmp_path)
    publish = _history_batch._Change.publish

    def fail_reservation(*args, **kwargs):
        raise OSError("Origin reservation failed")

    def interrupt(change, root):
        publish(change, root)
        if change.path == diary:
            raise OSError("Interrupted after diary publication")

    with monkeypatch.context() as patch:
        if boundary == "before-origins":
            patch.setattr(ledger, "record", fail_reservation)
        else:
            patch.setattr(_history_batch._Change, "publish", interrupt)
        with pytest.raises((OSError, sdk.SessionBackfillConflict)):
            _run(tmp_path, ledger=ledger, rem=True)
    assert (diary.read_bytes() != prior) == (boundary == "after-diary")
    assert bool(ledger.list("main")) == (boundary == "after-diary")
    with pytest.raises(sdk.SessionBackfillConflict) as blocked:
        _run(tmp_path, apply=True)
    batch_id = blocked.value.batch_id
    assert batch_id and _undo(tmp_path, batch_id)
    assert diary.read_bytes() == prior and not ledger.list("main")
    assert not (_journal(tmp_path) / "pending.json").exists()
    assert _run(tmp_path, rem=True).written_diary_entries == 1
    _assert_no_ingestion(tmp_path)


def test_forget_uses_incident_sources_beyond_the_displayed_rem_citations(tmp_path):
    diary = tmp_path / "DREAMS.md"
    events = {
        "alpha": [
            _message(f"Owner prefers to always use the calendar for flight {i}.") for i in range(3)
        ],
        **{sid: [_message(f"Job {sid} failed.")] for sid in ("beta", "delta", "gamma", "omega")},
    }
    sources = [_source(sid) for sid in events]
    _run(tmp_path, sources, events, rem=True)
    [reflection] = [line for line in diary.read_text().splitlines() if "friction" in line]
    key = session_backfill_entry_key("2026-01-01", reflection)
    owners = _ledger(tmp_path).list("main", entry_keys=[key])
    assert {row.session_id for row in owners} == {"beta", "delta", "gamma", "omega"}
    assert "memory/2026-01-01.md:9" not in reflection
    report = _forget(tmp_path, sources, "omega")
    assert key in report.mixed_lineage_entry_keys and not report.refusals
    assert "friction" not in diary.read_text() and "flight" in diary.read_text()
