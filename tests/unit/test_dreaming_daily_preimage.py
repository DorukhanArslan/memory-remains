"""An inline phase block shares a daily note with independent human edits."""

import json
import os
import stat

import pytest

from memory_remains.atomic_publication import MemoryWriteConflictError
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import light_phase as light
from memory_remains.consolidation import rem_phase as rem
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from memory_remains.memory_paths import UnsafeMemoryPathError
from memory_remains.workspace import workspace_file_lock

DAY = "2026-04-05"
STAMP = DAY + "T10:00:00.000Z"
NOW = 1_775_383_200_000
NOTE = f"memory/{DAY}.md"
PRIOR = "# Daily\r\n- Keep my original note.\r\n- Literal � stays.".encode()


@pytest.fixture(params=["light", "rem"])
def phase(request):
    return request.param


def _write(root, phase, events, *, mode="both", content=True):
    return light.publish_daily_dreaming_phase_block(
        workspace=root, phase=phase, day=DAY, now_iso=STAMP, storage_mode=mode,
        separate_reports=False, lines=["- New topic."] if content else [], has_content=content,
        on_event=events.append,
    )


@pytest.mark.parametrize("mode", ["inline", "both"])
@pytest.mark.parametrize("content", [False, True])
@pytest.mark.parametrize("bad", [b"\xff", b"\xc2", b"\xed\xa0\x80"])
def test_bad_daily_bytes_block_every_inline_write(tmp_path, phase, mode, content, bad):
    note = tmp_path / NOTE
    note.parent.mkdir()
    before = PRIOR + bad
    note.write_bytes(before)
    events = []
    with pytest.raises(UnicodeDecodeError):
        _write(tmp_path, phase, events, mode=mode, content=content)
    assert note.read_bytes() == before
    assert list(note.parent.iterdir()) == [note]
    assert events == []


@pytest.mark.parametrize("stage", ["commit", "staged"])
@pytest.mark.parametrize("change", [
    "edit", "edit-old-atime", "delete", "replace", "replace-old-atime", "create", "empty", "delete-empty", "malformed",
])
def test_daily_target_change_refuses_the_stale_block(tmp_path, monkeypatch, phase, stage, change):
    note = tmp_path / NOTE
    note.parent.mkdir()
    if change not in ("create", "empty"):
        note.write_bytes(b"" if change == "delete-empty" else PRIOR)
    edited = b"Later handwritten content."
    commit = light.commit_memory_content
    captured = []

    def snapshot():
        try:
            info = note.stat()
        except FileNotFoundError:
            return None
        # Reading the note can advance atime even when the stale write is refused.
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_nlink,
            info.st_uid,
            info.st_gid,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
            note.read_bytes(),
        )

    def intervene():
        if change in ("delete", "delete-empty"):
            note.unlink()
        elif change in ("replace", "replace-old-atime"):
            other = tmp_path / "fresh"
            other.write_bytes(PRIOR)
            other.replace(note)
        else:
            note.write_bytes({"empty": b"", "malformed": b"\xff"}.get(change, edited))
        if change.endswith("-old-atime"):
            # Let the first read advance atime across a whole second without sleeping.
            os.utime(note, ns=(0, note.stat().st_mtime_ns))
        captured.append(snapshot())

    def concurrent(path, **kwargs):
        if path == note:
            if stage == "commit":
                intervene()
            else:
                check = kwargs.get("before_publish")

                def staged():
                    intervene()
                    if check:
                        check()

                kwargs["before_publish"] = staged
        return commit(path, **kwargs)

    monkeypatch.setattr(light, "commit_memory_content", concurrent)
    events = []
    with pytest.raises(MemoryWriteConflictError):
        _write(tmp_path, phase, events)
    assert captured == [snapshot()]
    assert events == []
    assert list(note.parent.iterdir()) == ([note] if note.exists() else [])


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_daily_write_refuses_links(tmp_path, phase, link):
    note = tmp_path / NOTE
    note.parent.mkdir()
    other = tmp_path / "other"
    other.write_bytes(PRIOR)
    if link == "symlink":
        note.symlink_to(other)
    else:
        os.link(other, note)
    with pytest.raises(UnsafeMemoryPathError):
        _write(tmp_path, phase, [])
    assert other.read_bytes() == PRIOR
    assert note.samefile(other)


def test_busy_daily_append_cannot_deadlock_or_get_overwritten(tmp_path, phase):
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes(PRIOR)
    with workspace_file_lock(tmp_path.resolve(), NOTE):
        with pytest.raises(MemoryWriteConflictError):
            _write(tmp_path, phase, [])
        note.write_bytes(PRIOR + b"\n- Finished append.")
    _write(tmp_path, phase, [])
    assert note.read_bytes().startswith(PRIOR + b"\n- Finished append.")


def test_inline_success_preserves_handwritten_bytes_and_permissions(tmp_path, phase):
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes(PRIOR)
    note.chmod(0o640)
    events = []
    for _ in range(2):
        assert _write(tmp_path, phase, events) == [NOTE, f"memory/dreaming/{phase}/{DAY}.md"]
    assert note.read_bytes().startswith(PRIOR)
    assert note.read_bytes().count(b"- New topic.") == 1
    assert stat.S_IMODE(note.stat().st_mode) == 0o640
    assert [event["phase"] for event in events] == [phase, phase]


def test_separate_report_never_requires_readable_daily_bytes(tmp_path, phase):
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes(b"\xff")
    assert _write(tmp_path, phase, [], mode="separate") == [f"memory/dreaming/{phase}/{DAY}.md"]
    assert note.read_bytes() == b"\xff"


def test_absent_daily_note_created_only_for_actual_updates(tmp_path, phase):
    assert not _write(tmp_path, phase, [], content=False)
    assert not (tmp_path / "memory").exists()
    assert _write(tmp_path, phase, [], mode="inline") == [NOTE]
    assert stat.S_IMODE((tmp_path / NOTE).stat().st_mode) == 0o600


def test_failed_phase_cannot_advance_signals_and_recovers_after_restore(tmp_path, phase):
    note = tmp_path / NOTE
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True)
    text = "Use metric units for every journey."
    row = dict(key="topic", source="memory", path=NOTE, startLine=1, endLine=1, snippet=text,
               recallCount=3, totalScore=2.8, maxScore=.99, recallDays=[DAY], lastRecalledAt=STAMP)
    path.write_text(json.dumps(dict(version=1, entries={"topic": row})), encoding="utf-8")
    preimage = path.read_bytes()
    signal = phase_signal_store_path(tmp_path)
    events = []
    version = text.encode() + b"\n"
    note.write_bytes(version + b"\xff")

    def run():
        kwargs = dict(config=MemoryConfig(tmp_path), now_ms=NOW, timezone="UTC", limit=2,
                      lookback_days=7, on_event=events.append)
        if phase == "light":
            return light.prepare_light_phase(**kwargs, options=light.LightDreamingOptions(storage_mode="both"))
        return rem.prepare_rem_phase(**kwargs, options=rem.RemDreamingOptions(storage_mode="both"))

    with pytest.raises(UnicodeDecodeError):
        run()
    assert not events and not signal.exists()
    assert path.read_bytes() == preimage and note.read_bytes() == version + b"\xff"
    note.write_bytes(version)
    run()
    assert note.read_bytes().startswith(version)
    assert [event["phase"] for event in events] == [phase]
    assert json.loads(signal.read_bytes())["entries"]["topic"][phase + "Hits"] == 1


@pytest.mark.parametrize("mode", ["inline", "both"])
@pytest.mark.parametrize("content", [False, True])
def test_concurrent_daily_edit_is_preserved_even_for_empty_reports(tmp_path, monkeypatch, phase, mode, content):
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes(PRIOR)
    events = []
    commit = light.commit_memory_content
    incoming = b"# Daily\n- Newer handwritten note.\n"

    def edit(path, **kwargs):
        if path == note:
            note.write_bytes(incoming)
        return commit(path, **kwargs)

    monkeypatch.setattr(light, "commit_memory_content", edit)
    with pytest.raises(MemoryWriteConflictError):
        _write(tmp_path, phase, events, mode=mode, content=content)
    assert note.read_bytes() == incoming
    assert list(note.parent.iterdir()) == [note]
    assert events == []


@pytest.mark.parametrize("new_bytes", [PRIOR, b"Latest note", b"\xff"])
def test_replacement_at_end_of_final_preimage_read_survives(tmp_path, monkeypatch, phase, new_bytes):
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes(PRIOR)
    commit, read = light.commit_memory_content, os.read
    final = replaced = False
    events = []

    def stage(path, **kwargs):
        nonlocal final
        final = True
        return commit(path, **kwargs)

    def replace_at_eof(fd, size):
        nonlocal replaced
        part = read(fd, size)
        if final and not part and not replaced and os.path.samestat(os.fstat(fd), note.stat()):
            replaced = True
            fresh = tmp_path / "fresh"
            fresh.write_bytes(new_bytes)
            fresh.replace(note)
        return part

    monkeypatch.setattr(light, "commit_memory_content", stage)
    monkeypatch.setattr(os, "read", replace_at_eof)
    with pytest.raises(MemoryWriteConflictError):
        _write(tmp_path, phase, events)
    assert replaced and note.read_bytes() == new_bytes
    assert not events and list(note.parent.iterdir()) == [note]
