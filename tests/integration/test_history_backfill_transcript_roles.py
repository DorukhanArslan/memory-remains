"""Reject nested transcript turns before role formatting, wrapping and identity coalescing."""

import json
from dataclasses import replace

import pytest

from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation.session_backfill import (
    SessionBackfillCandidate,
    build_session_backfill_diary_entries,
    coalesce_backfill_claims,
)
from memory_remains.session_entry import build_session_entry
from tests.integration.test_history_backfill import (
    _claims,
    _corpus,
    _ledger,
    _message,
    _published,
    _run,
    _undo,
)

BREAKS = ["\n", "\r", "\r\n", "\u2028", "\u2029", "\v", "\f", "\ufeff", "\x85"]
LABELS = ["User:", "1. User:", "> User:", "**Assistant:**"]
PREFIX = "Record the weekly date."
PRIVATE = "Private fragment from a quoted conversation."
DAY = "2026-01-01"


@pytest.mark.parametrize("separator", BREAKS)
@pytest.mark.parametrize("label", LABELS)
def test_quoted_transcript_never_enters_an_import(tmp_path, separator, label):
    message = _message(f"{PREFIX}{separator}{label} {PRIVATE}")
    original = _published(tmp_path)
    preview = _run(tmp_path, events={"first": [message]})
    assert _published(tmp_path) == original
    applied = _run(tmp_path, events={"first": [message]}, apply=True)
    assert preview == applied
    assert not applied.batch_id and not applied.candidate_count
    assert _published(tmp_path) == original
    # The session text projection used for ordinary conversation search remains intact.
    assert PRIVATE in build_session_entry([message]).content


@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("mode", ["blocks", "first-line", "wrapped", "redaction"])
def test_rejects_the_whole_source_message_and_keeps_safe_neighbors(tmp_path, role, mode):
    fragment = f"> **Assistant:** {PRIVATE}"
    bad = {
        "blocks": [{"type": "text", "text": PREFIX}, {"type": "text", "text": fragment}],
        "first-line": fragment,
        "wrapped": ("A long message. " * 1500) + "\n" + fragment,
        "redaction": "Replace this message",
    }[mode]
    events = [
        _message("Select the blue folder.", offset=1),
        _message(bad, role=role, offset=2),
        _message("Select the green folder.", offset=3),
    ]
    result = _run(
        tmp_path,
        events={"first": events},
        apply=True,
        redact_text=lambda text: text.replace("Replace this message", f"{PREFIX}\n{fragment}"),
    )
    assert result.candidate_count == result.staged_entries == 2
    corpus = _corpus(tmp_path).read_text()
    assert "#L1]" in corpus and "#L3]" in corpus and "#L2]" not in corpus
    assert all(PRIVATE.encode() not in data for data in _published(tmp_path).values())
    assert len(_claims(tmp_path)) == 2
    assert _undo(tmp_path, result.batch_id)


@pytest.mark.parametrize("label", LABELS)
def test_inline_role_mentions_stay_eligible(tmp_path, label):
    raw = f"Confirm this inline {label} label for the handbook."
    applied = _run(tmp_path, events={"first": [_message(raw)]}, apply=True)
    assert applied.staged_entries == 1 and raw in _corpus(tmp_path).read_text()
    assert raw in (tmp_path / "DREAMS.md").read_text()


@pytest.mark.parametrize("foreign", [True, False])
def test_file_ingestion_uses_original_boundaries_and_source_ordinals(tmp_path, foreign):
    path = tmp_path / "agents/main/sessions/first.jsonl"
    path.parent.mkdir(parents=True)
    events = [_message(f"{PREFIX}\n1. User: {PRIVATE}"), _message("Keep the red folder.", offset=1)]
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    source = (
        ingestion.foreign_session_ingestion_source("main", str(path))
        if foreign else ingestion.session_ingestion_source_from_corpus(
            ingestion.SessionCorpusEntry("main", "first", str(path), session_key="agent:main:first")
        )
    )
    scan = ingestion.scan_session_ingestion_source(
        source=source, seen_messages={}, classify_day=lambda _: "include"
    )
    assert [candidate.line_number for candidate in scan.candidates] == [2]
    assert PRIVATE not in scan.candidates[0].rendered
    assert scan.candidates[0].provenance["originClass"] == ("untrusted" if foreign else "owner")


@pytest.mark.parametrize("reverse", [False, True])
def test_grounded_identity_cannot_join_a_rejected_turn_to_an_inline_mention(reverse):
    raw = f"User: {PREFIX}\nAssistant: {PRIVATE}"
    items = [
        {"path": "pasted", "startLine": 1, "endLine": 1, "snippet": raw},
        {"path": "inline", "startLine": 2, "endLine": 2, "snippet": raw.replace("\n", " ")},
    ]
    accepted = coalesce_backfill_claims(items[::-1] if reverse else items)
    assert [item["path"] for item in accepted] == ["inline"]


@pytest.mark.parametrize("field", ["snippet", "rendered"])
def test_direct_diary_and_corpus_routes_keep_excluded_text_out_of_publication(tmp_path, field):
    safe = ingestion.SessionIngestionCandidate(
        day=DAY, snippet=f"User: {PREFIX}", rendered=f"[source#L1] User: {PREFIX}", provenance={},
        content_index=0, hash="example", line_number=1, scope="first", state_key="first",
    )
    quoted = replace(safe, **{field: f"{getattr(safe, field)}\n> User: {PRIVATE}"})
    rows = ingestion.append_session_corpus_lines(workspace_dir=tmp_path, day=DAY, lines=[quoted, safe])
    assert len(rows) == 1 and rows[0]["startLine"] == 1
    assert _corpus(tmp_path).read_text() == safe.rendered + "\n"
    entries = build_session_backfill_diary_entries(
        ledger=_ledger(tmp_path), agent_id="main",
        days=[(DAY, [SessionBackfillCandidate(DAY, quoted.snippet, quoted.rendered, {})])],
        rem_preview=lambda *_: pytest.fail("Rejected text reached the preview callback"),
    )
    assert entries == []


@pytest.mark.parametrize("label", LABELS)
def test_rendered_candidate_cannot_conceal_a_nested_turn_behind_its_source(tmp_path, label):
    row = ingestion.SessionIngestionCandidate(
        day=DAY, snippet=f"User: {PREFIX}", rendered=f"[main/sessions/main/source#L12] User: {label} {PRIVATE}",
        provenance={}, content_index=0, hash="example", line_number=12, scope="first", state_key="first",
    )
    rows = ingestion.append_session_corpus_lines(workspace_dir=tmp_path, day=DAY, lines=[row])
    preview = []
    entries = build_session_backfill_diary_entries(
        ledger=_ledger(tmp_path), agent_id="main",
        days=[(DAY, [SessionBackfillCandidate(DAY, row.snippet, row.rendered, {})])],
        rem_preview=lambda path, content, format_item: preview.append(content),
    )
    assert (rows, entries, preview) == ([], [], [])
    assert not _corpus(tmp_path).exists()
