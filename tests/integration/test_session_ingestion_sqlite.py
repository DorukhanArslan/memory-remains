"""Live session checkpoints over real SQLite transcripts, without an export."""

from contextlib import closing
from dataclasses import replace
import json
import os
import sqlite3

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.session_catalog import MemorySessionCatalog

NOW = 1_797_076_800_000
KEY = "agent:main:direct:room"
SCOPE = "main:sessions/main/s1"


@pytest.fixture
def entry(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=lambda: NOW)
    catalog.upsert_session(KEY, {"sessionId": "s1", "updatedAt": NOW - 100})
    return ingestion.SessionCorpusEntry(
        "main", "s1", KEY, session_key=KEY, transcript_source="sqlite",
        store_path=str(catalog.store_path), catalog=catalog,
    )


def _events(*colors):
    return [
        {"type": "message", "id": color, "message": {
            "role": "user", "content": f"Meet in the {color} room.", "timestamp": NOW,
        }}
        for color in colors
    ]


def _ledger(root):
    return MemoryEntryOriginLedger(lambda _: root / "origins.sqlite")


def _ingest(root, entry, *, redact=None):
    return ingestion.ingest_session_transcript_signals(
        config=MemoryConfig(root), agent_ids=["main"], now_ms=NOW, timezone="UTC", lookback_days=7,
        corpus_entries=lambda _: [entry], origins=_ledger(root), redact_text=redact,
    )


def _snippets(result):
    return [row["snippet"] for batch in result.batches for row in batch.results]


def _scan(entry, previous=None, **options):
    return ingestion.scan_session_ingestion_source(
        source=ingestion.session_ingestion_source_from_corpus(entry), previous=previous,
        seen_messages={}, classify_day=lambda _: "include", **options,
    )


def test_explicit_logical_snapshot_builder_does_not_require_a_file(entry):
    entry = replace(entry, catalog=None)
    snapshot = ingestion.SessionFileEntry(
        ingestion.build_session_entry(events=_events("blue"), session_kind="interactive"), NOW, 120,
    )
    first = _scan(entry, build_entry=lambda _: snapshot)
    assert first.status == "scanned" and first.candidates[0].snippet == "User: Meet in the blue room."
    retry = _scan(entry, first.file_state, build_entry=lambda _: None)
    assert retry.status == "unavailable" and retry.file_state is first.file_state


def test_absent_window_discards_only_its_checkpoint(tmp_path, entry):
    entry.catalog.replace_events("s1", _events("blue"))
    saved = _ingest(tmp_path, entry).next_state
    entry.catalog.upsert_session(KEY, {"sessionId": "s2"})
    assert _scan(entry, saved.files[SCOPE]).status == "absent"
    retry = _ingest(tmp_path, entry)
    assert not retry.batches and not retry.next_state.files
    assert retry.next_state.seen_messages == saved.seen_messages


@pytest.mark.parametrize("failure", ["missing-db", "invalid-db", "invalid-event"])
def test_unavailable_catalog_preserves_cursor_and_never_reads_stale_export(tmp_path, entry, failure):
    catalog = entry.catalog
    catalog.replace_events("s1", _events("blue"))
    saved = _ingest(tmp_path, entry).next_state
    catalog.append_events("s1", _events("gold"))
    export = tmp_path / "stale.jsonl"
    export.write_text(json.dumps(_events("gray")[0]), encoding="utf-8")
    entry = replace(entry, session_file=str(export))
    backup = tmp_path / "backup"
    if failure == "invalid-event":
        with closing(sqlite3.connect(catalog.path)) as db, db:
            db.execute("UPDATE memory_session_events SET event_json='{' WHERE seq=2")
    else:
        catalog.path.rename(backup)
        if failure == "invalid-db":
            catalog.path.write_bytes(b"unreadable")
    assert _scan(entry, saved.files[SCOPE]).status == "unavailable"
    retry = _ingest(tmp_path, entry)
    assert not retry.batches and not retry.changed and retry.next_state == saved
    if failure == "invalid-event":
        catalog.replace_events("s1", _events("blue", "gold"))
    else:
        assert catalog.path.exists() == (failure == "invalid-db")
        backup.replace(catalog.path)
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the gold room."]


def test_unknown_stat_attempts_export_and_failed_export_keeps_cursor(tmp_path, entry, monkeypatch):
    from memory_remains.session_catalog import _LiveTranscriptReader

    entry.catalog.replace_events("s1", _events("blue"))
    previous = _scan(entry).file_state

    def unavailable(reader):
        raise sqlite3.OperationalError("temporary failure")

    monkeypatch.setattr(_LiveTranscriptReader, "size_bytes", unavailable)
    visited = []
    retry = _scan(entry, previous, redact_text=lambda text: visited.append(text) or text)
    assert retry.status == "unchanged" and visited == ["Meet in the blue room."]
    monkeypatch.setattr(_LiveTranscriptReader, "export", unavailable)
    failed = _scan(entry, previous)
    assert failed.status == "unavailable" and failed.file_state is previous and not failed.candidates


@pytest.mark.parametrize("restore_in_place", [False, True])
def test_same_stat_in_different_catalog_does_not_inherit_cursor(tmp_path, entry, restore_in_place):
    entry.catalog.replace_events("s1", _events("blue"))
    first = _ingest(tmp_path, entry).next_state.files[SCOPE]
    other = MemorySessionCatalog(tmp_path / "other.sqlite", clock_ms=lambda: NOW)
    other.upsert_session(KEY, {"sessionId": "s1", "updatedAt": NOW - 100})
    other.replace_events("s1", _events("gold"))
    if restore_in_place:
        inode = entry.catalog.path.stat().st_ino
        with closing(sqlite3.connect(other.path)) as src, closing(sqlite3.connect(entry.catalog.path)) as dest:
            src.backup(dest)
        assert entry.catalog.path.stat().st_ino == inode
    else:
        entry = replace(entry, catalog=other)
    result = _ingest(tmp_path, entry)
    second = result.next_state.files[SCOPE]
    assert (first.size, first.mtime_ms) == (second.size, second.mtime_ms)
    assert _snippets(result) == ["User: Meet in the gold room."]


def test_revision_change_during_redaction_defers_publication_without_advancing(tmp_path, entry):
    entry.catalog.replace_events("s1", _events("blue"))
    saved = _ingest(tmp_path, entry).next_state
    entry.catalog.append_events("s1", _events("gray"))

    def redact(text):
        if "gray" in text:
            entry.catalog.replace_events("s1", _events("blue", "gold"))
        return text

    deferred = _ingest(tmp_path, entry, redact=redact)
    assert not deferred.batches and deferred.next_state == saved
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the gold room."]


def test_logical_transcript_records_origin_and_skips_redaction_on_retry(tmp_path, entry):
    entry.catalog.replace_events("s1", _events("blue"))
    visited = []

    def redact(text):
        visited.append(text)
        return text.replace("blue", "red")

    first = _ingest(tmp_path, entry, redact=redact)
    assert _snippets(first) == ["User: Meet in the red room."]
    assert [(row.session_id, row.session_key) for row in _ledger(tmp_path).list("main")] == [("s1", KEY)]
    corpus = tmp_path / first.batches[0].results[0]["path"]
    assert corpus.read_text("utf-8") == "[main/sessions/main/s1#L1] User: Meet in the red room.\n"
    saved = ingestion.read_session_ingestion_state(tmp_path)
    assert saved == first.next_state and saved.files[SCOPE].last_content_line == 1
    assert saved.files[SCOPE].catalog_revision and str(tmp_path) not in json.dumps(saved.to_json())
    retry = _ingest(tmp_path, entry, redact=redact)
    assert not retry.batches and not retry.changed
    assert visited == ["Meet in the blue room."]


def test_revision_detects_same_time_same_size_replacement_despite_stale_export(tmp_path, entry):
    catalog = entry.catalog
    catalog.replace_events("s1", _events("blue"))
    before = catalog.read_transcript("s1")
    export = tmp_path / "s1.jsonl"
    export.write_bytes(json.dumps(_events("gray")[0], separators=(",", ":")).encode())
    os.utime(export, ns=(NOW * 1_000_000, NOW * 1_000_000))
    assert export.stat().st_size == before.size_bytes
    assert export.stat().st_mtime_ns // 1_000_000 == before.updated_at_ms
    entry = replace(entry, session_file=str(export))
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the blue room."]

    catalog.replace_events("s1", _events("gold"))
    # The catalog normally advances its activity clock even on same-tick writes.
    # Simulate a store preserving the timestamp across a content replacement.
    with closing(sqlite3.connect(catalog.path)) as db, db:
        db.execute("UPDATE memory_session_windows SET transcript_updated_at=? "
                   "WHERE agent='main' AND session_id='s1'", (before.updated_at_ms,))
    after = catalog.read_transcript("s1")
    assert (after.updated_at_ms, after.size_bytes) == (before.updated_at_ms, before.size_bytes)
    assert after.revision > before.revision
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the gold room."]
    assert not _ingest(tmp_path, entry).changed


def test_partial_checkpoint_resumes_unchanged_revision_after_seen_hash_eviction(tmp_path, entry, monkeypatch):
    monkeypatch.setattr(ingestion, "SESSION_INGESTION_MAX_MESSAGES_PER_FILE", 2)
    monkeypatch.setattr(ingestion, "SESSION_INGESTION_MAX_TRACKED_MESSAGES_PER_SESSION", 1)
    entry.catalog.replace_events("s1", _events("blue", "gold", "gray"))
    first = _ingest(tmp_path, entry)
    assert first.next_state.files[SCOPE].last_content_line == 2
    assert len(first.next_state.seen_messages[SCOPE]) == 1
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the gray room."]
    assert not _ingest(tmp_path, entry).changed


def test_capped_sweep_resumes_an_append_and_rechecks_a_rewritten_prefix(tmp_path, entry, monkeypatch):
    monkeypatch.setattr(ingestion, "SESSION_INGESTION_MAX_MESSAGES_PER_FILE", 2)
    entry.catalog.replace_events("s1", _events("blue", "gold", "gray"))
    first = _ingest(tmp_path, entry)
    assert _snippets(first) == ["User: Meet in the blue room.", "User: Meet in the gold room."]
    assert first.next_state.files[SCOPE].last_content_line == 2

    entry.catalog.append_events("s1", _events("pink", "green"))
    second = _ingest(tmp_path, entry)
    assert _snippets(second) == ["User: Meet in the gray room.", "User: Meet in the pink room."]
    assert second.next_state.files[SCOPE].last_content_line == 4

    entry.catalog.replace_events("s1", _events("navy", "gold", "gray", "pink", "green"))
    third = _ingest(tmp_path, entry)
    assert _snippets(third) == ["User: Meet in the navy room.", "User: Meet in the green room."]
    assert third.next_state.files[SCOPE].last_content_line == 5
    assert len(_ledger(tmp_path).list("main")) == 6
    assert not _ingest(tmp_path, entry).changed


def test_migration_honors_legacy_seen_messages_and_reset_event_line_numbers(tmp_path, entry):
    export = tmp_path / "s1.jsonl"
    export.write_text(json.dumps(_events("blue")[0]), encoding="utf-8")
    legacy = replace(entry, transcript_source="file", session_file=str(export), store_path=None, catalog=None)
    assert _ingest(tmp_path, legacy).next_state.seen_messages.keys() == {"main:s1"}
    entry.catalog.replace_events("s1", [
        *_events("blue"), {"type": "reset", "firstKeptEntryId": "blue"}, *_events("gold"),
    ])
    migrated = _ingest(tmp_path, entry)
    assert _snippets(migrated) == ["User: Meet in the gold room."]
    corpus = tmp_path / migrated.batches[0].results[0]["path"]
    assert "[main/sessions/main/s1#L3] User: Meet in the gold room." in corpus.read_text("utf-8")
    entry.catalog.replace_events("s1", [*_events("blue"), {"type": "reset"}, *_events("gold")])
    reset = _ingest(tmp_path, entry)
    assert reset.changed and not reset.batches
    assert reset.next_state.files[SCOPE].content_hash != migrated.next_state.files[SCOPE].content_hash
    assert not _ingest(tmp_path, entry).changed


def test_reset_reusing_the_same_logical_key_does_not_inherit_the_prior_cursor(tmp_path, entry):
    entry.catalog.replace_events("s1", _events("blue"))
    assert _snippets(_ingest(tmp_path, entry)) == ["User: Meet in the blue room."]
    entry.catalog.upsert_session(KEY, {"sessionId": "s2", "previousSessionId": "s1", "updatedAt": NOW - 100})
    entry.catalog.replace_events("s2", _events("gold"))
    current = replace(entry, session_id="s2")
    result = _ingest(tmp_path, current)
    assert _snippets(result) == ["User: Meet in the gold room."]
    assert set(result.next_state.files) == {"main:sessions/main/s2"}
    assert {row.session_id for row in _ledger(tmp_path).list("main")} == {"s1", "s2"}
    assert not _ingest(tmp_path, current).changed
