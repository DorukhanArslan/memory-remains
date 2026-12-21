"""Corpus rows and their source line numbers must belong to one regular file."""

import os
from pathlib import Path

import pytest

from memory_remains.consolidation.session_ingestion import (
    SESSION_CORPUS_RELATIVE_DIR,
    SessionIngestionCandidate,
    append_session_corpus_lines,
    append_session_corpus_text,
)

DAY = "2026-12-12"
ORIGINAL = b"existing row\n"


def _append(root, method):
    target = root / SESSION_CORPUS_RELATIVE_DIR / f"{DAY}.txt"
    if method == "day":
        entry = SessionIngestionCandidate(
            DAY, "sample", "sample", {}, 0, "digest", 1, "main:sample", "sample",
            session_origin={"agentId": "main", "sessionId": "sample"},
        )
        return append_session_corpus_lines(workspace_dir=root, day=DAY, lines=[entry])
    return append_session_corpus_text(
        target, "sample\n", workspace_dir=root if method == "workspace" else None,
    )


@pytest.mark.parametrize("method", ["standalone", "workspace", "day"])
@pytest.mark.parametrize("kind", ["hardlink", "symlink", "parent", "ancestor"])
def test_alias_never_changes_the_original_or_creates_missing_directories(tmp_path, method, kind):
    root = tmp_path / "workspace"
    directory = root / SESSION_CORPUS_RELATIVE_DIR
    target = directory / f"{DAY}.txt"
    sibling = tmp_path / "other"
    sibling.mkdir()
    original = sibling / target.name
    original.write_bytes(ORIGINAL)
    if kind in {"parent", "ancestor"}:
        link = directory if kind == "parent" else directory.parent
        link.parent.mkdir(parents=True)
        link.symlink_to(sibling, target_is_directory=True)
    else:
        directory.mkdir(parents=True)
        if kind == "hardlink":
            target.hardlink_to(original)
        else:
            target.symlink_to(original)

    with pytest.raises(OSError):
        _append(root, method)
    assert original.read_bytes() == ORIGINAL
    assert list(sibling.iterdir()) == [original]


@pytest.mark.parametrize("change", ["replace", "rename-parent", "alias-parent", "new-link", "edit"])
def test_owner_changes_while_counting_lines_abort_the_append(tmp_path, monkeypatch, change):
    directory = tmp_path / SESSION_CORPUS_RELATIVE_DIR
    directory.mkdir(parents=True)
    target = directory / f"{DAY}.txt"
    target.write_bytes(ORIGINAL)
    owner = target.stat()
    read = os.read
    changed = False

    def change_file():
        nonlocal changed
        changed = True
        if change in {"rename-parent", "alias-parent"}:
            directory.rename(tmp_path / "moved")
            if change == "alias-parent":
                directory.symlink_to(tmp_path / "moved", target_is_directory=True)
            else:
                directory.mkdir()
                target.write_bytes(b"replacement\n")
        elif change == "replace":
            target.rename(tmp_path / "old.txt")
            target.write_bytes(b"replacement\n")
        elif change == "new-link":
            (tmp_path / "shared.txt").hardlink_to(target)
        else:
            target.write_bytes(b"edited row\n")

    # Exercise the same edit after a descriptor read or a whole-path read.
    read_bytes = Path.read_bytes

    def read_path(path):
        data = read_bytes(path)
        if not changed and path == target:
            change_file()
        return data

    def read_descriptor(fd, size):
        data = read(fd, size)
        if not changed and os.path.samestat(owner, os.fstat(fd)):
            change_file()
        return data

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", read_path)
        patch.setattr(os, "read", read_descriptor)
        with pytest.raises(OSError):
            _append(tmp_path, "day")
    assert changed
    if change == "alias-parent":
        assert directory.is_symlink() and target.read_bytes() == ORIGINAL
    elif change == "rename-parent":
        assert (tmp_path / "moved" / target.name).read_bytes() == ORIGINAL
        assert target.read_bytes() == b"replacement\n"
    elif change == "replace":
        assert (tmp_path / "old.txt").read_bytes() == ORIGINAL
        assert target.read_bytes() == b"replacement\n"
    elif change == "new-link":
        assert (tmp_path / "shared.txt").read_bytes() == ORIGINAL
        assert target.samefile(tmp_path / "shared.txt")
    else:
        assert target.read_bytes() == b"edited row\n"


@pytest.mark.parametrize("present", [False, True])
def test_new_owner_wins_between_selection_and_open(tmp_path, monkeypatch, present):
    target = tmp_path / "corpus.txt"
    if present:
        target.write_bytes(ORIGINAL)
    previous_open = os.open
    changed = False

    def replace_on_open(name, flags, *args, **kwargs):
        nonlocal changed
        if name == target.name and flags & os.O_APPEND:
            changed = True
            if present:
                target.rename(tmp_path / "old.txt")
            target.write_bytes(b"new owner\n")
        return previous_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replace_on_open)
    with pytest.raises(OSError):
        append_session_corpus_text(target, "sample\n")
    assert changed and target.read_bytes() == b"new owner\n"
    if present:
        assert (tmp_path / "old.txt").read_bytes() == ORIGINAL


@pytest.mark.parametrize("before, lines", [
    (b"", 0), (b"a\r\nb", 2), (b"bad\xff\n", 1), (b"x\n\n", 2),
    (b"z" * 65535 + b"\r\ny\n", 2),
])
def test_normal_append_preserves_file_and_previous_bytes(tmp_path, before, lines):
    target = tmp_path / "corpus.txt"
    target.write_bytes(before)
    target.chmod(0o640)
    original = target.stat()
    count = append_session_corpus_text(target, "sample\n")
    assert count == lines
    assert os.path.samestat(target.stat(), original)
    assert target.stat().st_mode == original.st_mode
    assert target.read_bytes() == before + b"sample\n"


def test_first_and_later_rows_keep_their_source(tmp_path):
    target = tmp_path / SESSION_CORPUS_RELATIVE_DIR / f"{DAY}.txt"
    for expected in (1, 2):
        row, = _append(tmp_path, "day")
        assert row["path"] == target.relative_to(tmp_path).as_posix()
        assert row["startLine"] == row["endLine"] == expected
        assert row["sessionOrigin"] == {"agentId": "main", "sessionId": "sample"}
    assert target.read_bytes() == b"sample\nsample\n"


def test_workspace_does_not_accept_a_path_outside_it(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    with pytest.raises(ValueError):
        append_session_corpus_text(tmp_path / "other.txt", "sample\n", workspace_dir=root)
    with pytest.raises(ValueError):
        append_session_corpus_text(root / ".." / "other.txt", "sample\n", workspace_dir=root)
    assert not (tmp_path / "other.txt").exists()
