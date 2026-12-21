"""Dreaming must not rewrite a lossy decoding of a user's Markdown."""

from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifacts import (
    append_consolidation_skipped_summary,
    append_consolidation_summary,
    read_dreams_file,
    read_recent_dream_diary_entries,
    update_dreams_file,
)
from memory_remains.consolidation.daily_ingestion import (
    DAILY_INGESTION_STATE_RELATIVE_PATH,
    ingest_daily_memory_signals,
    seed_historical_daily_memory_signals,
)
from memory_remains.consolidation.dream_narrative import (
    append_fallback_narrative,
    append_narrative_entry,
)
from memory_remains.consolidation.light_phase import publish_daily_dreaming_phase_block
from memory_remains.consolidation.managed_dreaming import (
    ManagedDreamingOptions,
    _write_deep_report,
)
from memory_remains.consolidation.store import recall_store_path

NOW = 1770100760000
DAY = "2026-02-03"
DIARY = (
    b"# Diary\n<!-- openclaw:dreaming:diary:start -->\n---\n"
    b"*February 3*\nFirst entry\n<!-- openclaw:dreaming:diary:end -->\n"
)
BROKEN = (
    DIARY + b"owner notes \xff\n",
    DIARY.replace(b"First", b"F\x80irst"),
    DIARY + b"\xc3",
    b"\xed\xa0\x80\n" + DIARY,
)


def _write(workspace: Path, kind: str) -> None:
    if kind == "diary":
        append_narrative_entry(
            workspace=workspace, narrative="New note", now_ms=NOW, timezone="UTC"
        )
    elif kind == "summary":
        append_consolidation_summary(
            workspace, added=1, merged=0, superseded=0, highlights=[], now_ms=NOW
        )
    elif kind == "skipped":
        append_consolidation_skipped_summary(workspace, reason="No candidates", now_ms=NOW)
    else:
        assert kind == "deep"
        _write_deep_report(workspace, ["Anchor"], True, ManagedDreamingOptions(), NOW, None)


@pytest.mark.parametrize("name", ["DREAMS.md", "dreams.md"])
@pytest.mark.parametrize("raw", BROKEN, ids=["suffix", "inside", "truncated", "surrogate"])
@pytest.mark.parametrize("kind", ["diary", "summary", "skipped", "deep"])
def test_dreams_writers_preserve_malformed_input(tmp_path, name, raw, kind):
    target = tmp_path / name
    target.write_bytes(raw)
    with pytest.raises(UnicodeDecodeError):
        _write(tmp_path, kind)
    assert target.read_bytes() == raw
    if name == "dreams.md":
        assert not (tmp_path / "DREAMS.md").exists()


@pytest.mark.parametrize("raw", BROKEN, ids=["suffix", "inside", "truncated", "surrogate"])
def test_only_optional_context_omits_a_malformed_diary(tmp_path, raw):
    target = tmp_path / "DREAMS.md"
    target.write_bytes(raw)
    assert read_recent_dream_diary_entries(tmp_path) == []
    with pytest.raises(UnicodeDecodeError):
        read_dreams_file(target)
    with pytest.raises(UnicodeDecodeError):
        update_dreams_file(tmp_path, lambda *_: pytest.fail("updater saw invalid input"))
    assert target.read_bytes() == raw


def test_failed_fallback_preserves_diary_and_allows_retry_after_repair(tmp_path, caplog):
    target = tmp_path / "DREAMS.md"
    target.write_bytes(BROKEN[0])
    append_fallback_narrative(tmp_path, NOW, "UTC")
    assert target.read_bytes() == BROKEN[0]
    assert "Dream fallback diary publication failed" in caplog.text

    # U+FFFD encoded deliberately is valid text. Keep CRLF and non-BMP content, too.
    repaired = DIARY + "Manual note \ufffd 🌃\r\n".encode()
    target.write_bytes(repaired)
    _write(tmp_path, "diary")
    assert target.read_bytes().endswith("Manual note \ufffd 🌃\r\n".encode())
    assert read_recent_dream_diary_entries(tmp_path) == ["New note", "First entry"]


def test_optional_context_still_propagates_unexpected_io_errors(tmp_path, monkeypatch):
    path = tmp_path / "DREAMS.md"
    path.write_bytes(DIARY)

    def failed_read(_path):
        raise OSError("disk read failed")

    monkeypatch.setattr(Path, "read_bytes", failed_read)
    with pytest.raises(OSError, match="disk read failed"):
        read_recent_dream_diary_entries(tmp_path)


@pytest.mark.parametrize("phase", ["light", "rem"])
@pytest.mark.parametrize("has_content", [True, False])
@pytest.mark.parametrize("mode", ["inline", "both", "separate"])
def test_daily_report_preserves_malformed_notes(tmp_path, phase, has_content, mode):
    note = tmp_path / "memory" / f"{DAY}.md"
    note.parent.mkdir()
    raw = b"Manual notes\n- first\n\xff\n- retain this too\n"
    note.write_bytes(raw)
    report = tmp_path / "memory" / "dreaming" / phase / f"{DAY}.md"
    events = []

    def publish():
        return publish_daily_dreaming_phase_block(
            workspace=tmp_path,
            phase=phase,
            day=DAY,
            lines=["Note"] if has_content else [],
            has_content=has_content,
            now_iso="2026-02-03T06:39:20.000Z",
            storage_mode=mode,
            separate_reports=False,
            on_event=events.append,
        )

    if mode == "separate":
        publish()
        assert report.exists() is has_content
        assert len(events) == 1
    else:
        with pytest.raises(UnicodeDecodeError):
            publish()
        assert not events and not report.exists()
        assert note.read_bytes() == raw
        note.write_bytes("Manual note \ufffd 🌃\r\n".encode())
        publish()
        assert note.read_bytes().startswith("Manual note \ufffd 🌃".encode())
        assert len(events) == 1
        return
    assert note.read_bytes() == raw


@pytest.mark.parametrize("historical", [False, True], ids=["live", "historical"])
def test_daily_ingestion_waits_for_a_complete_utf8_source(tmp_path, historical):
    config = MemoryConfig(workspace_dir=tmp_path, store_path=tmp_path / "index.sqlite")
    note = tmp_path / "memory" / f"{DAY}.md"
    note.parent.mkdir()
    raw = b"- Ship the winter lanterns by courier to the eastern depot.\n\xff"
    note.write_bytes(raw)
    events = []

    def ingest():
        args = dict(config=config, now_ms=NOW, timezone="UTC", limit=3, on_event=events.append)
        if historical:
            seed_historical_daily_memory_signals(file_paths=[str(note)], **args)
        else:
            ingest_daily_memory_signals(lookback_days=2, **args)

    with pytest.raises(UnicodeDecodeError):
        ingest()
    assert note.read_bytes() == raw
    assert not events
    assert not recall_store_path(tmp_path).exists()
    assert not (tmp_path / DAILY_INGESTION_STATE_RELATIVE_PATH).exists()

    note.write_bytes(raw[:-1])
    ingest()
    assert recall_store_path(tmp_path).is_file()
    assert [event["type"] for event in events] == ["memory.recall.recorded"]
