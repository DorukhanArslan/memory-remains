"""Curated edits retain the admitted file and distinguish conflicts from a committed write."""

import errno
import multiprocessing
import os
import sys

import pytest

from memory_remains import curation
from memory_remains.bootstrap import EXTENDED_WORKSPACE_LAYOUT
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.curation import CurationConflictError, CurationPolicy, MemoryCurator
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver
from memory_remains.tools.common import MemoryToolInputError


BASE = b"# Keep\r\n\r\n## Work\r\n- amber \xe2\x98\x83\r\n"
OTHER = b"Concurrent author.\r\n"
OPERATIONS = [
    ("MEMORY.md", "add_memory_entry", {"section": "Work", "text": "violet"}),
    ("USER.md", "upsert_user_directive", {"text": "Use long dates.", "observed": "2026-02-06"}),
    ("PROACTIVE_PREFERENCES.md", "set_proactive_preferences", {"text": "Weekdays."}),
]


def _observer(root, ledger, authorize=lambda: "untrusted"):
    return MemoryWriteProvenanceObserver(
        store=ledger, mutation_root=root, workspace_dir=root,
        resolve_origin_class=authorize, session_id="edit", now=lambda: 1234567,
    )


def _assert_no_write(root, hooks, ledger):
    assert not hooks
    assert not MemoryArtifactProvenanceStore(ledger.path).list(root)
    assert not list(root.glob(".*.tmp"))


@pytest.mark.parametrize(("name", "tool", "arguments"), OPERATIONS)
@pytest.mark.parametrize("change", ["same", "other", "invalid", "symlink", "hardlink", "in-place", "deleted"])
def test_final_preimage_read_cannot_authorize_overwriting_a_concurrent_change(
    tmp_path, monkeypatch, name, tool, arguments, change,
):
    root = tmp_path / "workspace"
    root.mkdir()
    note, prior, neighbor = root / name, root / "prior.md", root / "neighbor.md"
    note.write_bytes(BASE)
    neighbor.write_bytes(OTHER)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    hooks = []
    curator = MemoryCurator(root, after_write=hooks.append, layout=EXTENDED_WORKSPACE_LAYOUT)
    commit, consume = curation.commit_memory_content, os.read
    final = changed = False

    def stage(path, **options):
        admitted = options["before_publish"]

        def prepared():
            nonlocal final
            admitted()
            final = True

        return commit(path, **{**options, "before_publish": prepared})

    replacement = {"same": BASE, "invalid": b"\xff"}.get(change, OTHER)

    def replace_at_eof(fd, size):
        nonlocal changed
        part = consume(fd, size)
        if final and not part and not changed and os.path.samestat(os.fstat(fd), note.stat()):
            changed = True
            if change == "in-place":
                note.write_bytes(replacement)
            else:
                note.rename(prior)
                if change == "symlink":
                    note.symlink_to(neighbor)
                elif change == "hardlink":
                    note.hardlink_to(neighbor)
                elif change != "deleted":
                    note.write_bytes(replacement)
        return part

    monkeypatch.setattr(curation, "commit_memory_content", stage)
    monkeypatch.setattr(os, "read", replace_at_eof)
    with pytest.raises(MemoryToolInputError, match="changed during the write"):
        curator.dispatch(tool, arguments, write_provenance=_observer(root, ledger))
    assert changed and neighbor.read_bytes() == OTHER
    if change != "in-place":
        assert prior.read_bytes() == BASE
    if change == "deleted":
        assert not note.exists()
    else:
        assert note.read_bytes() == replacement
    if change in {"symlink", "hardlink"}:
        assert note.samefile(neighbor) and note.is_symlink() == (change == "symlink")
    _assert_no_write(root, hooks, ledger)


# The observer tracks the root memory and user files. Proactive preferences have no receipt.
@pytest.mark.parametrize(("name", "tool", "arguments"), OPERATIONS[:2])
@pytest.mark.parametrize("creating", [True, False])
def test_byte_identical_substitution_during_provenance_reservation_is_a_conflict(
    tmp_path, name, tool, arguments, creating,
):
    root = tmp_path / "workspace"
    root.mkdir()
    path, prior = root / name, root / "prior.md"
    if not creating:
        path.write_bytes(BASE)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    hooks = []
    curator = MemoryCurator(root, after_write=hooks.append, layout=EXTENDED_WORKSPACE_LAYOUT)

    def save():
        if not creating:
            path.rename(prior)
        path.write_bytes(b"" if creating else BASE)
        return "untrusted"

    with pytest.raises(MemoryToolInputError, match="changed during the write"):
        curator.dispatch(tool, arguments, write_provenance=_observer(root, ledger, save))
    assert path.read_bytes() == (b"" if creating else BASE)
    if not creating:
        assert prior.read_bytes() == BASE
    _assert_no_write(root, hooks, ledger)


def _other_writer(root, pipe):
    with pipe:
        pipe.send("ready")
        assert pipe.poll(30) and pipe.recv() == "edit"
        try:
            result = MemoryCurator(root).add_memory_entry("Work", "ash")
        except CurationConflictError:
            pipe.send("conflict")
        else:
            pipe.send(result.action)


@pytest.mark.parametrize("creating", [False, True])
def test_two_processes_cannot_both_report_success_and_lose_one_edit(tmp_path, monkeypatch, creating):
    pytest.importorskip("fcntl")
    target = tmp_path / "MEMORY.md"
    if not creating:
        target.write_bytes(BASE)
    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    worker = ctx.Process(target=_other_writer, args=(tmp_path, child))
    worker.start()
    child.close()
    replace = os.replace
    outcomes = []

    def concurrent_writer(source, destination):
        if destination == target:
            pipe.send("edit")
            assert pipe.poll(30)
            outcomes.append(pipe.recv())
        replace(source, destination)

    try:
        assert pipe.poll(30) and pipe.recv() == "ready"
        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", concurrent_writer)
            assert MemoryCurator(tmp_path).add_memory_entry("Work", "oak").action == "added"
    finally:
        pipe.close()
        worker.join(30)
        if worker.is_alive():
            worker.terminate()
            worker.join()
    assert worker.exitcode == 0
    if outcomes == ["conflict"]:
        assert MemoryCurator(tmp_path).add_memory_entry("Work", "ash").action == "added"
    else:
        assert outcomes == ["added"]
    content = target.read_bytes()
    assert content.count(b"- oak") == content.count(b"- ash") == 1
    if not creating:
        assert content.startswith(BASE)
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("case", ["refused", "uncertain", "committed", "hook"])
def test_curated_outcome_does_not_repeat_or_revert_an_accepted_write(tmp_path, monkeypatch, case):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "MEMORY.md"
    target.write_bytes(BASE)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    calls = []

    def after(result):
        calls.append(result.action)
        raise RuntimeError("refresh failed")

    curator = MemoryCurator(root, after_write=after)
    replace = os.replace

    def publish(src, dst):
        if dst != target:
            return replace(src, dst)
        if case == "refused":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        replace(src, dst)
        if case == "uncertain":
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        if case == "committed":
            target.rename(root / "accepted")
            target.write_bytes(OTHER)

    monkeypatch.setattr(os, "replace", publish)

    def edit():
        return curator.dispatch("add_memory_entry", {"section": "Work", "text": "violet"},
                                write_provenance=_observer(root, ledger))

    if case == "hook":
        outcome = edit()
        assert outcome["status"] == "ok" and outcome["afterWriteError"] == "refresh failed"
        assert calls == ["added"]
    else:
        with pytest.raises(MemoryToolInputError if case == "refused" else curation.CurationPublicationError) as error:
            edit()
        assert getattr(error.value, "publication", None) == (None if case == "refused" else case)
        assert not calls
    if case == "refused":
        assert target.read_bytes() == BASE
        _assert_no_write(root, calls, ledger)
    else:
        if case == "committed":
            assert target.read_bytes() == OTHER
            target = root / "accepted"
        assert target.read_bytes() == BASE + b"- violet\r\n"
        records = dict(MemoryArtifactProvenanceStore(ledger.path).list(root))
        assert records["MEMORY.md"].origin_class == "untrusted"


def test_growth_checks_utf16_but_an_exact_shrink_can_restore_crlf(tmp_path):
    note = tmp_path / "MEMORY.md"
    note.write_bytes(BASE)
    entry = "\U0001f33f"
    exact = len((BASE.decode() + "- " + entry).encode("utf-16-le")) // 2

    def curator(cap):
        return MemoryCurator(tmp_path, policy=CurationPolicy.for_layout(file_caps={"MEMORY.md": cap}))

    with pytest.raises(curation.CurationError, match="over its"):
        curator(exact - 1).add_memory_entry("Work", entry)
    assert note.read_bytes() == BASE
    assert curator(exact).add_memory_entry("Work", entry).chars == exact
    assert curator(1).remove_memory_entry(entry).changed and note.read_bytes() == BASE


@pytest.mark.parametrize("creating", [True, False])
def test_preferences_respect_same_content_save_during_staging(tmp_path, monkeypatch, creating):
    target = tmp_path / "PROACTIVE_PREFERENCES.md"
    prior = tmp_path / "prior.md"
    if not creating:
        target.write_bytes(BASE)
    opener = os.open

    def open_file(name, flags, *args, **kwargs):
        fd = opener(name, flags, *args, **kwargs)
        if flags & os.O_EXCL and ".PROACTIVE_PREFERENCES.md." in str(name):
            if not creating:
                target.rename(prior)
            target.write_bytes(b"" if creating else BASE)
        return fd

    monkeypatch.setattr(os, "open", open_file)
    curator = MemoryCurator(tmp_path, layout=EXTENDED_WORKSPACE_LAYOUT)
    with pytest.raises(CurationConflictError, match="changed during the write"):
        curator.set_proactive_preferences("Weekdays.")
    assert target.read_bytes() == (b"" if creating else BASE)
    if not creating:
        assert prior.read_bytes() == BASE
    assert not list(tmp_path.glob(".*.tmp"))


def test_portable_lock_and_hook_release_preserve_non_target_bytes(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "fcntl", None)
    target = tmp_path / "MEMORY.md"
    original = BASE + b"- old\r\n\r\n## Independent\r\n- other\r\n"
    target.write_bytes(original)
    hooks = []

    def hook(result):
        hooks.append(result.action)
        MemoryCurator(tmp_path).replace_memory_entry("new", "old")

    curator = MemoryCurator(tmp_path, after_write=hook)
    assert curator.replace_memory_entry("old", "new").changed
    assert hooks == ["replaced"] and target.read_bytes() == original


def test_failed_reservation_keeps_existing_receipt_and_does_not_hold_the_lock(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "MEMORY.md"
    target.write_bytes(BASE)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    observer = _observer(root, ledger)
    curator = MemoryCurator(root)
    tool = "add_memory_entry"
    curator.dispatch(tool, {"section": "Work", "text": "first"}, write_provenance=observer)
    receipt = ledger.list(root)

    def fail():
        raise RuntimeError("synthetic observer failure")

    with pytest.raises(RuntimeError, match="synthetic observer failure"):
        curator.dispatch(tool, {"section": "Work", "text": "lost"}, write_provenance=_observer(root, ledger, fail))
    assert MemoryArtifactProvenanceStore(ledger.path).list(root) == receipt
    assert target.read_bytes() == BASE + b"- first\r\n"
    assert curator.remove_memory_entry("first").changed
    assert target.read_bytes() == BASE


@pytest.mark.parametrize("change", ["symlink", "hardlink", "directory", "workspace"])
def test_reservation_cannot_redirect_the_commit_before_staging(tmp_path, change):
    root = tmp_path / "workspace"
    root.mkdir()
    target, previous = root / "MEMORY.md", tmp_path / "previous.md"
    neighbor = tmp_path / "independent.md"
    target.write_bytes(BASE)
    neighbor.write_bytes(OTHER)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    hooks = []
    curator = MemoryCurator(root, after_write=hooks.append)

    def substitute():
        if change == "workspace":
            root.rename(tmp_path / "prior")
            root.mkdir()
            target.write_bytes(BASE)
        else:
            target.rename(previous)
            if change == "symlink":
                target.symlink_to(neighbor)
            elif change == "hardlink":
                target.hardlink_to(neighbor)
            else:
                target.mkdir()
        return "untrusted"

    with pytest.raises(MemoryToolInputError, match="changed during the write"):
        curator.dispatch("add_memory_entry", {"section": "Work", "text": "violet"},
                         write_provenance=_observer(root, ledger, substitute))
    assert neighbor.read_bytes() == OTHER
    if change == "workspace":
        assert target.read_bytes() == (tmp_path / "prior" / "MEMORY.md").read_bytes() == BASE
    else:
        assert previous.read_bytes() == BASE
        assert target.is_dir() if change == "directory" else target.samefile(neighbor)
    _assert_no_write(root, hooks, ledger)
