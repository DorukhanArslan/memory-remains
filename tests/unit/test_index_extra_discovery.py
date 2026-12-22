"""Explicit Markdown index grants across discovery, guarded reads and live result checks."""
from __future__ import annotations

import errno
import os

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.index.sqlite_store import MemoryIndexSourceChangedError
from memory_remains.project_name import LEGACY_SLUG, STATE_DIRNAME
from memory_remains.workspace import (
    MemorySourceScanError,
    MemoryWorkspace,
    extra_index_parent,
    is_live_extra_index_path,
    list_extra_index_files,
    matches_extra_index_path,
    read_extra_index_file,
)


def _write(path, text=b"Indigo.\r\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text)
    return path


def _roots(workspace, *grants):
    return MemoryConfig(workspace, index_extra_paths=grants).index_extra_paths


def test_distinct_files_with_overlapping_grants_keep_source_selection(tmp_path):
    workspace, shared = tmp_path / "workspace", tmp_path / "shared"
    _write(workspace / "MEMORY.md")
    _write(workspace / "memory/local.md")
    for note in ["a.md", "b.md", "deep/x.md", "deep/y.md", "omit.md", "x.png", ".private.md"]:
        _write(shared / note)
    roots = _roots(
        workspace, {"path": shared / "b.md", "pattern": "unrelated*"},
        {"path": "../shared", "pattern": "a.md"},
        {"path": "../shared/.", "pattern": "deep/*.md"},
        {"path": shared / "deep", "pattern": "x.md"}, "memory", "MEMORY.md",
    )
    sdk = MemoryWorkspace(workspace)
    expected = ["MEMORY.md", "memory/local.md", "../shared/b.md", "../shared/a.md",
                "../shared/deep/x.md", "../shared/deep/y.md"]
    found = sdk.discover_indexable_files(index_extra_paths=roots)
    assert [x.rel_path for x in found] == expected
    assert [x.extra_index_source for x in found] == [False, False, True, True, True, True]
    assert all(x.source == "memory" for x in found)
    assert sdk.discover_indexable_files() == found[:2]
    assert sdk.discover_indexable_files(index_extra_paths=roots, sources={"sessions"}) == []
    assert sdk.discover_indexable_files(index_extra_paths=roots, paths={expected[-1]}) == found[-1:]
    assert MemoryWorkspace(workspace, index_sources=["sessions"]).discover_indexable_files(
        index_extra_paths=roots
    ) == []
    for file in found[2:]:
        assert is_live_extra_index_path(workspace, roots, file.rel_path)
    for name in ["../shared/omit.md", "../shared/x.png", "../shared/.private.md", "../shared/deep/../a.md",
                 "../shared/./a.md", str(shared / "b.md"), "memory/local.md", "MEMORY.md"]:
        assert not is_live_extra_index_path(workspace, roots, name)


def test_workspace_private_and_default_sources_cannot_be_admitted_as_extras(tmp_path):
    workspace = tmp_path / "workspace"
    reserved = [
        "USER.md", "memory.md", "MEMORY.md", "DREAMS.md", "dreams.md",
        "users/one/USER.md", "sessions/other.md", "memory/local.md",
        ".openclaw/old.md", ".openclaw-repair/root-memory/old.md", ".git/notes.md",
        f"{STATE_DIRNAME}/record.md", f".{LEGACY_SLUG}/record.md",
        "projects/node_modules/package/README.md", "projects/.openclaw-repair/old.md",
    ]
    for path in reserved:
        _write(workspace / path)
    allowed = _write(workspace / "projects/README.md")
    sibling = _write(tmp_path / "external/MEMORY.md")
    roots = _roots(workspace, ".", *reserved, "../external")
    assert list_extra_index_files(workspace, roots) == [allowed, sibling]
    for path in reserved:
        assert not is_live_extra_index_path(workspace, roots, path)


@pytest.mark.parametrize("kind", ["parent", "root", "child", "file", "hardlink", "fifo"])
def test_discovery_and_live_admission_skip_links_and_special_files(tmp_path, kind):
    workspace, parent = tmp_path / "workspace", tmp_path / "outside"
    target = _write(parent / "notes/sub/note.md")
    roots = _roots(workspace, parent / "notes", target)
    relative = "../outside/notes/sub/note.md"
    assert is_live_extra_index_path(workspace, roots, relative)
    assert list_extra_index_files(workspace, roots) == [target]
    if kind in ("parent", "root", "child", "file"):
        link = {"parent": parent, "root": parent / "notes", "child": target.parent, "file": target}[kind]
        original = tmp_path / "private"
        link.rename(original)
        link.symlink_to(original, target_is_directory=kind != "file")
        assert extra_index_parent(target) == link.parent
    elif kind == "hardlink":
        (parent / "other").hardlink_to(target)
    else:
        target.unlink()
        os.mkfifo(target)
    assert not is_live_extra_index_path(workspace, roots, relative)
    assert list_extra_index_files(workspace, roots) == []
    assert read_extra_index_file(target) is None


def test_inventory_callback_and_missing_root_are_consistent(tmp_path):
    workspace = tmp_path / "workspace"
    directory = tmp_path / "other/docs"
    roots = _roots(workspace, {"path": directory, "pattern": "included/*.md"})
    assert list_extra_index_files(workspace, roots) == []
    assert extra_index_parent(directory) == tmp_path
    target = _write(directory / "included/a.md")
    _write(directory / "excluded/hidden.md")
    dirs, files = {}, {}
    found = list_extra_index_files(workspace, roots, on_directory=dirs.__setitem__, on_file=files.__setitem__)
    assert found == [target]
    assert set(dirs) == {directory, target.parent}
    assert list(files) == found
    assert os.path.samestat(files[target], target.stat())
    raw, info = read_extra_index_file(target)
    assert raw == b"Indigo.\r\n" and os.path.samestat(info, files[target])
    target.unlink()
    assert matches_extra_index_path(workspace, roots, target)
    assert not is_live_extra_index_path(workspace, roots, "../other/docs/included/a.md")
    assert read_extra_index_file(target) is None


@pytest.mark.parametrize("operation", ["lstat", "scandir"])
def test_operational_failures_abort_the_whole_scan(tmp_path, operation, monkeypatch):
    workspace, directory = tmp_path / "workspace", tmp_path / "notes"
    _write(directory / "earlier.md")
    target = _write(directory / "sub/later.md")
    blocked = target if operation == "lstat" else target.parent
    roots = _roots(workspace, directory)
    original = getattr(os, operation)

    def denied(path, *args, **kwargs):
        if path == blocked:
            raise PermissionError(errno.EACCES, "refused", str(blocked))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, operation, denied)
    with pytest.raises(MemorySourceScanError) as error:
        list_extra_index_files(workspace, roots)
    assert error.value.code == "EACCES" and error.value.path == blocked
    if operation == "lstat":
        assert not is_live_extra_index_path(workspace, roots, "../notes/sub/later.md")


def test_parent_swap_before_open_never_consumes_link_target(tmp_path, monkeypatch):
    target = _write(tmp_path / "notes/topic.md")
    private = _write(tmp_path / "private/topic.md", b"Private\n")
    original = os.open

    def swap(name, *args, **kwargs):
        if name == "notes" or name == target:
            target.parent.rename(tmp_path / "old-notes")
            target.parent.symlink_to(private.parent, target_is_directory=True)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap)
    monkeypatch.setattr(os, "fdopen", lambda *a, **kw: pytest.fail("attempted a read"))
    assert read_extra_index_file(target) is None


@pytest.mark.parametrize("change", ["edit", "symlink", "hardlink"])
def test_changed_source_cannot_be_published_after_a_successful_open(tmp_path, change, monkeypatch):
    target = _write(tmp_path / "notes/topic.md")
    original = os.fdopen

    def swap(*args, **kwargs):
        if change == "edit":
            target.write_text("Edited", encoding="utf-8")
        elif change == "symlink":
            target.parent.rename(tmp_path / "other")
            target.parent.symlink_to(tmp_path / "other", target_is_directory=True)
        else:
            (tmp_path / "alias").hardlink_to(target)
        return original(*args, **kwargs)

    monkeypatch.setattr(os, "fdopen", swap)
    with pytest.raises(MemoryIndexSourceChangedError):
        read_extra_index_file(target)
