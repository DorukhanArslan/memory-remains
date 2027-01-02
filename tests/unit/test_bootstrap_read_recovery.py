"""Filesystem fault controls for guarded instruction and optional context reads."""

import errno
import os
import time
from pathlib import Path

import pytest

from memory_remains.bootstrap import (
    EXTENDED_WORKSPACE_LAYOUT,
    load_workspace_bootstrap_files,
    read_workspace_bootstrap_file,
)
from memory_remains.bootstrap.files import exact_workspace_entry_exists
from memory_remains.bootstrap.lifecycle import has_workspace_user_content_evidence


def assert_closed(fd, fstat=os.fstat):
    with pytest.raises(OSError) as error:
        fstat(fd)
    assert error.value.errno == errno.EBADF


@pytest.mark.parametrize("operation", ["lstat", "open", "fstat", "read"])
@pytest.mark.parametrize("failures", range(4))
def test_retry_reopens_and_closes_every_attempt(tmp_path, monkeypatch, operation, failures):
    path = tmp_path / "AGENTS.md"
    path.write_bytes(b"Keep these instructions.\r\nInvalid \xff byte.\n")
    original = getattr(os, operation)
    attempts = []
    delays = []
    descriptors = []
    real_open = os.open

    def track_open(*args, **kwargs):
        fd = real_open(*args, **kwargs)
        descriptors.append(fd)
        return fd

    def inject(first, *args, **kwargs):
        if operation == "lstat" and Path(first) != path:
            return original(first, *args, **kwargs)
        if operation != "read" or not attempts or len(attempts) <= failures:
            attempts.append(first)
            if len(attempts) <= failures:
                raise BlockingIOError(errno.EAGAIN, "Try again")
        return original(first, *args, **kwargs)

    def pause(delay):
        if descriptors:
            assert_closed(descriptors[-1])
        delays.append(delay)

    with monkeypatch.context() as patch:
        patch.setattr(time, "sleep", pause)
        patch.setattr(os, "open", track_open)
        if operation == "open":
            original = track_open
        patch.setattr(os, operation, inject)
        result = read_workspace_bootstrap_file(path, tmp_path)

    count = min(failures + 1, 3)
    assert len(attempts) == count
    assert delays == [0.05] * (count - 1)
    assert len(descriptors) == (count if operation in ("read", "fstat") else int(failures < 3))
    for fd in descriptors:
        assert_closed(fd)
    if failures == 3:
        assert result.status == "unreadable" and result.reason and result.content is None
    else:
        assert result.status == "ok"
        assert result.content == "Keep these instructions.\r\nInvalid \ufffd byte.\n"


@pytest.mark.parametrize(
    "number, message, retries",
    [
        (errno.EINTR, "Interrupted", 1),
        (errno.EWOULDBLOCK, "Blocked", 1),
        ("EAGAIN", "Blocked", 1),
        ("EWOULDBLOCK", "Blocked", 1),
        ("EINTR", "Interrupted", 1),
        (-11, "Transient", 1),
        (-4, "Transient", 1),
        (None, "Unknown system error -11", 1),
        (None, "UNKNOWN SYSTEM ERROR -4", 1),
        (None, "Unknown system error -411", 0),
        (errno.EACCES, "Permission denied", 0),
        (errno.EIO, "Input/output error", 0),
        (errno.EMFILE, "Too many open files", 0),
    ],
)
def test_only_transient_failures_retry(tmp_path, monkeypatch, number, message, retries):
    path = tmp_path / "AGENTS.md"
    path.write_text("rules", encoding="utf-8")
    real_read = os.read
    delays = []

    def inject(fd, size):
        if not delays:
            if isinstance(number, str):
                error = OSError(message)
                error.code = number
                raise error
            raise OSError(number, message)
        return real_read(fd, size)

    with monkeypatch.context() as patch:
        patch.setattr(os, "read", inject)
        patch.setattr(time, "sleep", delays.append)
        result = read_workspace_bootstrap_file(path, tmp_path)
    assert len(delays) == retries
    assert result.content == ("rules" if retries else None)
    assert result.status == ("ok" if retries else "unreadable")


def test_partial_read_with_real_delay_starts_at_zero(tmp_path, monkeypatch):
    path = tmp_path / "AGENTS.md"
    text = "beginning\r\n" + "x" * 65536 + "end"
    path.write_bytes(text.encode())
    real_read = os.read
    reads = []

    def interrupted(fd, size):
        reads.append(fd)
        if len(reads) == 2:
            raise InterruptedError(errno.EINTR, "Interrupted after the first chunk")
        return real_read(fd, size)

    with monkeypatch.context() as patch:
        patch.setattr(os, "read", interrupted)
        result = read_workspace_bootstrap_file(path, tmp_path)
    assert result.content == text
    assert len(reads) == 5
    for fd in reads:
        assert_closed(fd)


@pytest.mark.parametrize(
    "replacement, status, content",
    [
        ("regular", "ok", "replacement"),
        ("gone", "missing", None),
        ("inside-link", "unreadable", None),
        ("outside-link", "unreadable", None),
        ("hardlink", "unreadable", None),
        ("too-large", "unreadable", None),
        ("directory", "unreadable", None),
    ],
)
def test_retry_validates_replacement(tmp_path, monkeypatch, replacement, status, content):
    root = tmp_path / "workspace"
    root.mkdir()
    path = root / "AGENTS.md"
    path.write_bytes(b"old text")
    new = root / "new"
    new.write_bytes(b"replacement")
    outside = tmp_path / "outside"
    outside.write_bytes(b"private")
    real_read = os.read
    reads = []

    def interrupted(fd, size):
        reads.append(fd)
        if len(reads) == 1:
            return real_read(fd, 3)
        if len(reads) == 2:
            raise BlockingIOError(errno.EAGAIN, "Read stalled")
        return real_read(fd, size)

    def replace(_delay):
        assert_closed(reads[-1])
        path.unlink()
        if replacement == "regular":
            new.replace(path)
        elif replacement in ("inside-link", "outside-link"):
            path.symlink_to(new if replacement == "inside-link" else outside)
        elif replacement == "hardlink":
            path.hardlink_to(new)
        elif replacement == "too-large":
            path.write_bytes(b"x" * 13)
        elif replacement == "directory":
            path.mkdir()

    with monkeypatch.context() as patch:
        patch.setattr(time, "sleep", replace)
        patch.setattr(os, "read", interrupted)
        result = read_workspace_bootstrap_file(path, root, max_bytes=12)
    assert result.status == status
    assert result.content == content
    assert len(reads) == (4 if replacement == "regular" else 2)
    if status == "unreadable":
        assert result.reason and result.reason != "workspace file could not be read (io)"


def test_retry_rechecks_real_parent(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    inside = root / "inside"
    inside.mkdir()
    (inside / "AGENTS.md").write_bytes(b"original")
    (tmp_path / "AGENTS.md").write_bytes(b"private")
    parent = root / "current"
    parent.symlink_to(inside)
    real_lstat = os.lstat
    injected = []

    def interrupted(path, *args, **kwargs):
        if Path(path) == parent and not injected:
            injected.append(path)
            raise OSError(errno.EAGAIN, "Transient path lookup error")
        return real_lstat(path, *args, **kwargs)

    def swap(_delay):
        parent.unlink()
        parent.symlink_to(tmp_path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", interrupted)
        patch.setattr(time, "sleep", swap)
        result = read_workspace_bootstrap_file(parent / "AGENTS.md", root)
    assert injected and parent.resolve() == tmp_path
    assert result.status == "unreadable" and result.content is None


def test_swap_between_stat_and_open_is_terminal(tmp_path, monkeypatch):
    target = tmp_path / "AGENTS.md"
    target.write_bytes(b"original")
    other = tmp_path / "replacement"
    other.write_bytes(b"replacement")
    real_open = os.open
    descriptors = []

    def swap(path, flags):
        other.replace(target)
        fd = real_open(path, flags)
        descriptors.append(fd)
        return fd

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", swap)
        result = read_workspace_bootstrap_file(target, tmp_path)
    assert result.status == "unreadable" and result.content is None
    assert len(descriptors) == 1
    assert_closed(descriptors[0])


@pytest.mark.parametrize("failure", [errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.EIO])
@pytest.mark.parametrize("present", [True, False])
def test_optional_lookup_separates_absence_from_failure(tmp_path, monkeypatch, failure, present):
    names = ["USER.md", "PROACTIVE_PREFERENCES.md", "MEMORY.md"]
    if present:
        for name in names:
            (tmp_path / name).write_bytes(name.encode())

    def fail_listing(root):
        raise OSError(failure, "Directory lookup failed")

    missing = failure in (errno.ENOENT, errno.ENOTDIR)
    with monkeypatch.context() as patch:
        patch.setattr(os, "listdir", fail_listing)
        files = load_workspace_bootstrap_files(tmp_path, EXTENDED_WORKSPACE_LAYOUT, names=names)
        if missing:
            assert not exact_workspace_entry_exists(tmp_path, "MEMORY.md")
        else:
            with pytest.raises(OSError) as error:
                exact_workspace_entry_exists(tmp_path, "MEMORY.md")
            assert error.value.errno == failure
            with pytest.raises(OSError):
                has_workspace_user_content_evidence(tmp_path)
    expected = names if present and not missing else []
    assert [item.name for item in files] == expected
    assert [item.content for item in files] == expected


@pytest.mark.parametrize("number", [errno.EACCES, errno.EPERM, errno.EIO])
def test_listing_failure_preserves_open_diagnostic(tmp_path, monkeypatch, number):
    path = tmp_path / "USER.md"
    payload = "unreadable-user-content-9f83"
    path.write_text(payload, encoding="utf-8")
    attempts = []

    def fail_listing(root):
        raise PermissionError(errno.EACCES, "Enumeration denied")

    def deny(file, flags):
        attempts.append(file)
        raise OSError(number, "Unknown system error -11", file)

    with monkeypatch.context() as patch:
        patch.setattr(os, "listdir", fail_listing)
        patch.setattr(os, "open", deny)
        files = load_workspace_bootstrap_files(tmp_path, names=["USER.md"])
    assert attempts == [str(path.resolve())]
    (item,) = files
    assert item.unreadable_reason.startswith(errno.errorcode[number])
    assert item.content == f"[UNREADABLE: {item.unreadable_reason}]"
    assert payload not in item.content


def test_missing_after_listing_or_at_open(tmp_path, monkeypatch):
    (tmp_path / "USER.md").write_bytes(b"optional")
    (tmp_path / "MEMORY.md").write_bytes(b"optional")
    (tmp_path / "AGENTS.md").write_bytes(b"required")
    listdir = os.listdir

    def vanish_after_listing(root):
        names = listdir(root)
        if "MEMORY.md" in names and "USER.md" not in names:
            (tmp_path / "MEMORY.md").unlink()
        return names

    def vanish_at_open(file, flags):
        Path(file).unlink()
        raise FileNotFoundError(errno.ENOENT, "Deleted", file)

    with monkeypatch.context() as patch:
        patch.setattr(os, "listdir", vanish_after_listing)
        patch.setattr(os, "open", vanish_at_open)
        files = load_workspace_bootstrap_files(
            tmp_path, names=["AGENTS.md", "USER.md", "MEMORY.md"]
        )
    (required,) = files
    assert required.name == "AGENTS.md" and required.missing


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses directory permissions")
def test_real_searchable_directory_without_listing_permission(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "USER.md").write_bytes(b"readable")
    payload = "unreadable-memory-content-c3d7"
    (root / "MEMORY.md").write_text(payload, encoding="utf-8")
    (root / "MEMORY.md").chmod(0)
    (root / "PROACTIVE_PREFERENCES.md").symlink_to(root / "USER.md")
    root.chmod(0o111)
    try:
        with pytest.raises(PermissionError):
            os.listdir(root)
        files = load_workspace_bootstrap_files(
            root, EXTENDED_WORKSPACE_LAYOUT, names=EXTENDED_WORKSPACE_LAYOUT.skip_absent_files
        )
    finally:
        root.chmod(0o700)
    user, preferences, memory = files
    assert user.content == "readable"
    assert preferences.unreadable_reason == "symlink path component not allowed"
    assert memory.unreadable_reason.startswith("EACCES: permission denied")
    assert memory.content == f"[UNREADABLE: {memory.unreadable_reason}]"
    assert payload not in memory.content
