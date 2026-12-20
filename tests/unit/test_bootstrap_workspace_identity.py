"""A bootstrap call must not combine context from different workspaces."""

import errno
import os
import time

import pytest

from memory_remains.bootstrap import load_workspace_bootstrap_files, read_workspace_bootstrap_file


def workspace_pair(tmp_path, linked):
    first = tmp_path / "first"
    second = tmp_path / "second"
    for root in (first, second):
        root.mkdir()
        for name in ("AGENTS.md", "USER.md", "MEMORY.md"):
            (root / name).write_text(f"{root.name} {name}", encoding="utf-8")
    selected = tmp_path / "current"
    if linked:
        selected.symlink_to(first)
    else:
        first.rename(selected)

    def rotate():
        if linked:
            selected.unlink()
            selected.symlink_to(second)
        else:
            selected.rename(first)
            second.rename(selected)

    return selected, rotate


@pytest.mark.parametrize("linked", [True, False], ids=["link", "directory"])
@pytest.mark.parametrize("phase", ["retry", "read", "close"])
@pytest.mark.parametrize("direct", [True, False], ids=["single", "loader"])
def test_changed_root_is_unavailable(tmp_path, monkeypatch, linked, phase, direct):
    root, rotate = workspace_pair(tmp_path, linked)
    real_read, real_close = os.read, os.close
    descriptors = []
    delays = []

    def read(fd, size):
        descriptors.append(fd)
        if len(descriptors) == 1:
            if phase == "retry":
                raise BlockingIOError(errno.EAGAIN, "Temporary failure")
            if phase == "read":
                rotate()
        return real_read(fd, size)

    def close(fd):
        real_close(fd)
        if phase == "close":
            rotate()

    def pause(delay):
        delays.append(delay)
        rotate()

    with monkeypatch.context() as patch:
        patch.setattr(os, "read", read)
        patch.setattr(os, "close", close)
        patch.setattr(time, "sleep", pause)
        if direct:
            result = read_workspace_bootstrap_file(root / "USER.md", root)
            assert result.status == "unreadable" and result.content is None
        else:
            (result,) = load_workspace_bootstrap_files(root, names=["USER.md"])
            assert result.unreadable_reason
            assert result.content == f"[UNREADABLE: {result.unreadable_reason}]"
    assert delays == ([0.05] if phase == "retry" else [])
    assert len(descriptors) == (1 if phase == "retry" else 2)
    for fd in descriptors:
        with pytest.raises(OSError) as error:
            os.fstat(fd)
        assert error.value.errno == errno.EBADF
    # A new, independent call can select the new workspace.
    assert read_workspace_bootstrap_file(root / "USER.md", root).content == "second USER.md"


@pytest.mark.parametrize("linked", [True, False], ids=["link", "directory"])
@pytest.mark.parametrize("after", [0, 1, 2])
def test_rotation_during_listing_discards_the_whole_batch(tmp_path, monkeypatch, linked, after):
    root, rotate = workspace_pair(tmp_path, linked)
    names = ["AGENTS.md", "USER.md", "MEMORY.md"] if after else ["USER.md", "MEMORY.md"]
    real_listdir = os.listdir
    calls = []

    def rotate_during_lookup(path):
        names = real_listdir(path)
        calls.append(path)
        if len(calls) == max(after, 1):
            rotate()
        return names

    with monkeypatch.context() as patch:
        patch.setattr(os, "listdir", rotate_during_lookup)
        files = load_workspace_bootstrap_files(root, names=names)
    assert calls
    assert [item.name for item in files] == names
    assert all(item.unreadable_reason for item in files)
    assert not any("first " in item.content or "second " in item.content for item in files)


@pytest.mark.parametrize("move", ["alternate", "same", "replace-file"])
def test_retry_keeps_nested_parent_identity(tmp_path, monkeypatch, move):
    selected, rotate = workspace_pair(tmp_path, linked=True)
    real_read = os.read
    calls = []

    def read(fd, size):
        calls.append(fd)
        if len(calls) == 1:
            raise InterruptedError(errno.EINTR, "Interrupted")
        return real_read(fd, size)

    def pause(delay):
        if move == "alternate":
            rotate()
        elif move == "same":
            selected.unlink()
            selected.symlink_to(tmp_path / "first")
        else:
            replacement = selected / "replacement"
            replacement.write_bytes(b"updated")
            replacement.replace(selected / "USER.md")

    with monkeypatch.context() as patch:
        patch.setattr(os, "read", read)
        patch.setattr(time, "sleep", pause)
        result = read_workspace_bootstrap_file(selected / "USER.md", tmp_path)
    if move == "alternate":
        assert result.status == "unreadable" and result.content is None
        assert len(calls) == 1
    else:
        assert result.content == ("updated" if move == "replace-file" else "first USER.md")
        assert len(calls) == 3


def test_parent_rotation_after_transient_resolution_is_rejected(tmp_path, monkeypatch):
    selected, rotate = workspace_pair(tmp_path, linked=True)
    real_lstat = os.lstat
    calls = []

    def fail_resolution(path, *args, **kwargs):
        if os.fspath(path) == str(selected) and not calls:
            calls.append(path)
            raise OSError(errno.EAGAIN, "Transient resolution failure")
        return real_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", fail_resolution)
        patch.setattr(time, "sleep", lambda _delay: rotate())
        result = read_workspace_bootstrap_file(selected / "USER.md", tmp_path)
    assert calls and selected.resolve() == tmp_path / "second"
    assert result.status == "unreadable" and result.content is None


@pytest.mark.parametrize("linked", [True, False], ids=["link", "directory"])
def test_root_unverified_before_first_attempt_cannot_switch_profile(tmp_path, monkeypatch, linked):
    root, rotate = workspace_pair(tmp_path, linked)
    stat = os.stat
    calls = []

    def unavailable(path, *args, **kwargs):
        if os.fspath(path) == str(root) and not calls:
            calls.append(path)
            rotate()
            raise OSError(errno.EAGAIN, "Unknown initial directory")
        return stat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", unavailable)
        result = read_workspace_bootstrap_file(root / "USER.md", root)
    assert result.status == "unreadable" and result.content is None


def test_same_workspace_can_refresh_a_file_without_dropping_other_context(tmp_path, monkeypatch):
    root, _ = workspace_pair(tmp_path, linked=True)
    real_open = os.open
    interrupted = []

    def busy(path, flags):
        if os.path.basename(path) == "USER.md" and not interrupted:
            interrupted.append(path)
            raise OSError(errno.EAGAIN, "Temporary failure")
        return real_open(path, flags)

    def refresh(delay):
        updated = root / "replacement"
        updated.write_bytes(b"revised")
        updated.replace(root / "USER.md")

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", busy)
        patch.setattr(time, "sleep", refresh)
        files = load_workspace_bootstrap_files(root, names=["AGENTS.md", "USER.md", "MEMORY.md"])
    assert [item.content for item in files] == ["first AGENTS.md", "revised", "first MEMORY.md"]
