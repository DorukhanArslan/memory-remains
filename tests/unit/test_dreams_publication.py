"""A diary writer may re-enter the same lease or overlap an independent editor."""

import os
import stat

import pytest

from memory_remains import atomic_publication
from memory_remains.consolidation import artifacts, managed_dreaming
from memory_remains.consolidation.dream_narrative import append_narrative_entry

NOW = 1_774_000_000_000
PRIOR = b"First diary.\r\n"
EDIT = b"Later diary.\r\n"


def _append(root, text="New entry."):
    return append_narrative_entry(workspace=root, narrative=text, now_ms=NOW, timezone="UTC")


@pytest.mark.parametrize("name", ["DREAMS.md", "dreams.md"])
@pytest.mark.parametrize("skip", [True, False])
def test_reentrant_publication_retains_inner_update(tmp_path, name, skip):
    note = tmp_path / name
    note.write_bytes(PRIOR)

    def update(old, path):
        assert old.encode() == PRIOR and path == note
        _append(tmp_path, "First publication.")
        return (None if skip else old + "Stale update."), 123

    if skip:
        assert artifacts.update_dreams_file(tmp_path, update) == 123
    else:
        with pytest.raises(atomic_publication.MemoryWriteConflictError):
            artifacts.update_dreams_file(tmp_path, update)
    assert b"First publication." in note.read_bytes()
    assert b"Stale update." not in note.read_bytes()
    _append(tmp_path)
    assert artifacts.read_recent_dream_diary_entries(tmp_path) == ["New entry.", "First publication."]


@pytest.mark.parametrize("name", ["DREAMS.md", "dreams.md"])
@pytest.mark.parametrize("writer", ["diary", "summary", "deep"])
@pytest.mark.parametrize(
    "change", ["edit", "edit-old-atime", "replace", "missing", "create", "truncate", "malformed"]
)
def test_diary_refuses_concurrent_target_changes(tmp_path, monkeypatch, name, writer, change):
    note = tmp_path / name
    if change != "create":
        note.write_bytes(PRIOR)
    write = artifacts.write_dreams_file_atomic
    captured = []
    events = []

    def snapshot():
        if not note.exists():
            return None
        # Reading the diary can advance atime even when publication is refused.
        info = note.stat()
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

    def intervene(path, content, **kwargs):
        assert path == (tmp_path / "DREAMS.md" if change == "create" else note)
        if change == "missing":
            note.unlink()
        elif change == "replace":
            other = tmp_path / "other"
            other.write_bytes(PRIOR)
            other.replace(note)
        elif change == "truncate":
            note.write_bytes(b"")
        elif change == "malformed":
            note.write_bytes(b"New owner\xff")
        elif change in ("edit", "edit-old-atime"):
            info = note.stat()
            note.write_bytes(EDIT)
            # A stale access time lets a read cross a whole second without sleeping.
            atime = 0 if change == "edit-old-atime" else info.st_atime_ns
            os.utime(note, ns=(atime, info.st_mtime_ns))
        else:
            note.write_bytes(b"")
        captured.append(snapshot())
        return write(path, content, **kwargs)

    monkeypatch.setattr(artifacts, "write_dreams_file_atomic", intervene)
    with pytest.raises(atomic_publication.MemoryWriteConflictError):
        if writer == "diary":
            _append(tmp_path)
        elif writer == "summary":
            artifacts.append_consolidation_summary(
                tmp_path, added=1, merged=0, superseded=0, highlights=[], now_ms=NOW
            )
        else:
            managed_dreaming._write_deep_report(
                tmp_path, ["- Fact."], True, managed_dreaming.ManagedDreamingOptions(), NOW, events.append
            )
    assert captured == [snapshot()]
    assert events == []
    if name == "dreams.md":
        assert not (tmp_path / "DREAMS.md").exists()
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("change", ["removed-empty", "preferred", "first-lower", "late-edit"])
def test_check_after_staging_includes_filename_selection(tmp_path, monkeypatch, change):
    upper, lower = tmp_path / "DREAMS.md", tmp_path / "dreams.md"
    if change == "preferred":
        lower.write_bytes(PRIOR)
    elif change == "removed-empty":
        upper.write_bytes(b"")
    elif change == "late-edit":
        upper.write_bytes(PRIOR)
    commit = atomic_publication.commit_memory_content
    captured = []

    def files():
        return {path.name: path.read_bytes() for path in (upper, lower) if path.exists()}

    def wrap(path, **kwargs):
        before = kwargs.get("before_publish")

        def staged():
            if change == "removed-empty":
                upper.unlink()
            elif change == "first-lower":
                lower.write_bytes(b"")
            else:
                upper.write_bytes(EDIT)
            captured.append(files())
            if before:
                before()

        kwargs["before_publish"] = staged
        commit(path, **kwargs)

    monkeypatch.setattr(atomic_publication, "commit_memory_content", wrap)
    with pytest.raises(atomic_publication.MemoryWriteConflictError):
        _append(tmp_path)
    assert captured == [files()]
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_diary_update_does_not_follow_links(tmp_path, link):
    other, note = tmp_path / "other", tmp_path / "DREAMS.md"
    other.write_bytes(PRIOR)
    if link == "symlink":
        note.symlink_to(other)
    else:
        os.link(other, note)
    with pytest.raises(OSError):
        _append(tmp_path)
    assert other.samefile(note) and other.read_bytes() == PRIOR


def test_successful_diary_write_preserves_mode_and_nonblank_owner_text(tmp_path):
    note = tmp_path / "dreams.md"
    note.write_bytes(PRIOR)
    note.chmod(0o640)
    assert _append(tmp_path) == note
    assert note.read_bytes().endswith(PRIOR)
    assert stat.S_IMODE(note.stat().st_mode) == 0o640


def test_alias_switch_does_not_move_a_diary_update(tmp_path):
    first, other = tmp_path / "first", tmp_path / "other"
    first.mkdir()
    other.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(first, target_is_directory=True)
    (first / "DREAMS.md").write_bytes(PRIOR)
    (other / "DREAMS.md").write_bytes(EDIT)

    def redirect(old, _path):
        alias.unlink()
        alias.symlink_to(other, target_is_directory=True)
        return old + "Stale.", None

    with pytest.raises(atomic_publication.MemoryWriteConflictError):
        artifacts.update_dreams_file(alias, redirect)
    assert (first / "DREAMS.md").read_bytes() == PRIOR
    assert (other / "DREAMS.md").read_bytes() == EDIT


def test_a_lost_completion_does_not_create_a_fallback_after_deletion(tmp_path, monkeypatch):
    from memory_remains.consolidation.dream_narrative import run_dream_narrative

    note = tmp_path / "DREAMS.md"
    note.write_bytes(PRIOR)
    write = artifacts.write_dreams_file_atomic
    attempts = []

    def intercept(path, content, **kwargs):
        if not attempts:
            note.unlink()
        attempts.append(path)
        return write(path, content, **kwargs)

    monkeypatch.setattr(artifacts, "write_dreams_file_atomic", intercept)
    result = run_dream_narrative(
        workspace_dir=tmp_path, agent_id="main", model=None, complete=lambda _: {"text": "Done."},
        snippets=["New topic"], source_entry_keys=[], now_ms=NOW, timezone="UTC",
    )
    assert result == "skipped"
    assert attempts == [note] and not note.exists()
