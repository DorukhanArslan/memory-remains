"""Only the selected workspace's private MEMORY.md may receive a promotion."""
from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from memory_remains.atomic_publication import (
    MemoryPublicationPathError, MemoryWriteConflictError, hash_memory_content,
)
from memory_remains.consolidation import (
    DeepConsolidation, LlmConsolidationOptions, read_memory_preimages, run_llm_consolidation,
)
from memory_remains.consolidation.llm_consolidation import (
    ConsolidationOperation, MemoryConsolidationPlan, commit_deep_consolidation, consolidation_candidate_fingerprint,
)
from memory_remains.consolidation.promotion import _append_to_memory
from memory_remains.memory_paths import UnsafeMemoryPathError
from tests.unit.test_atomic_promotion_writes import _candidate, _refuse_staging
from tests.unit.test_deep_consolidation import MEMORY, _added, _consolidation, _deep, _workspace
from tests.unit.test_llm_consolidation import NOW_MS, _adds, _candidate as _model_candidate


REFUSED = (UnsafeMemoryPathError, MemoryWriteConflictError, MemoryPublicationPathError)


def _standalone(root, model):
    return run_llm_consolidation(
        root, [_model_candidate("child", "New fact.")], model, LlmConsolidationOptions(enabled=True), now_ms=NOW_MS, timezone="UTC",
    )


def _commit(root, path, existing=MEMORY):
    candidate = _candidate()
    return commit_deep_consolidation(
        DeepConsolidation(), memory_path=path, workspace=root,
        plan=MemoryConsolidationPlan([ConsolidationOperation("child", "added", "- New fact.", [])]),
        base_hash=hash_memory_content(existing), to_append=[candidate],
        planned_fingerprints={"child": consolidation_candidate_fingerprint(candidate)},
        max_prior_entry_loss_fraction=1, memory_file_max_chars=10000,
        timezone="UTC", now_ms=NOW_MS,
    )


def _link(path, independent, kind):
    if kind == "hardlink":
        os.link(independent, path)
    else:
        path.symlink_to(independent)


@pytest.mark.parametrize("caller", ["append", "commit", "standalone", "sweep", "planned"])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "dangling"])
def test_links_refused_before_model_backup_or_publication(tmp_path, caller, kind):
    config, store = _workspace(tmp_path, memory=None)
    root = config.workspace_dir
    path = root / "MEMORY.md"
    independent = root / "other.md"
    if kind != "dangling":
        independent.write_text(MEMORY)
    _link(path, independent, kind)
    initial = path.lstat()
    calls = []

    def model(request):
        calls.append(request)
        return _added(request) if caller == "planned" else _adds(request)

    with pytest.raises(REFUSED):
        if caller == "append":
            _append_to_memory(path, "- New fact.")
        elif caller == "commit":
            _commit(root, path)
        elif caller == "standalone":
            _standalone(root, model)
        else:
            _deep(config, store, consolidation=_consolidation(model, enabled=caller == "planned"))

    assert not calls
    assert os.path.samestat(initial, path.lstat())
    if kind == "dangling":
        assert not independent.exists()
    else:
        assert independent.read_text() == MEMORY
    assert not read_memory_preimages(root)
    assert not (root / "DREAMS.md").exists()
    assert not list(root.glob("*.tmp"))


@pytest.mark.parametrize("relative", ["other.md", "notes/MEMORY.md", "../MEMORY.md"])
def test_explicit_consolidation_path_requires_the_root_note(tmp_path, relative):
    root = tmp_path / "ws"
    path = root / relative
    root.mkdir()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(MEMORY)
    with pytest.raises(UnsafeMemoryPathError):
        _commit(root, path)
    assert path.read_text() == MEMORY and not (root / "MEMORY.md").exists()
    assert not read_memory_preimages(root)


@pytest.mark.parametrize("when", ["before-open", "after-open"])
@pytest.mark.parametrize("change", ["replaced", "same-text", "symlink", "hardlink", "edited"])
def test_permission_fallback_binds_the_actual_descriptor_to_the_preimage(tmp_path, monkeypatch, when, change):
    target = tmp_path / "MEMORY.md"
    target.write_text(MEMORY)
    alternate = tmp_path / "alternate.md"
    other_text = MEMORY if change == "same-text" else "Independent note.\n"
    alternate.write_text(other_text)
    prior = tmp_path / "prior.md"
    _refuse_staging(monkeypatch, target)
    original = os.open
    handles = []

    def swap():
        if change == "edited":
            target.write_text(other_text)
            return
        target.rename(prior)
        if change in {"symlink", "hardlink"}:
            _link(target, alternate, change)
        else:
            alternate.replace(target)

    def opening(path, flags, *args, **kwargs):
        if Path(path) != target or not flags & os.O_RDWR:
            return original(path, flags, *args, **kwargs)
        if when == "before-open":
            swap()
        fd = original(path, flags, *args, **kwargs)
        handles.append(fd)
        if when == "after-open":
            swap()
        return fd

    monkeypatch.setattr(os, "open", opening)
    with pytest.raises((*REFUSED, PermissionError)):
        _append_to_memory(target, "- New fact.")
    assert target.read_text() == other_text
    if change != "edited":
        assert prior.read_text() == MEMORY
    if change in {"symlink", "hardlink"}:
        assert alternate.read_text() == other_text
    for handle in handles:
        with pytest.raises(OSError) as closed:
            os.fstat(handle)
        assert closed.value.errno == errno.EBADF


@pytest.mark.parametrize("caller", ["append", "standalone", "commit"])
@pytest.mark.parametrize("change", ["symlink", "hardlink", "same-text", "other"])
def test_replacement_during_staging_cannot_be_overwritten(tmp_path, monkeypatch, caller, change):
    path = tmp_path / "MEMORY.md"
    path.write_text(MEMORY)
    independent = tmp_path / "other.md"
    content = "Edited by another writer.\n" if change == "other" else MEMORY
    independent.write_text(content)
    prior = tmp_path / "prior.md"
    original = os.open
    swapped = False

    def stage(name, flags, *args, **kwargs):
        nonlocal swapped
        fd = original(name, flags, *args, **kwargs)
        if not swapped and flags & os.O_EXCL and Path(name).parent == tmp_path and "MEMORY.md" in str(name):
            swapped = True
            path.rename(prior)
            if change in {"symlink", "hardlink"}:
                _link(path, independent, change)
            else:
                independent.replace(path)
        return fd

    monkeypatch.setattr(os, "open", stage)
    try:
        if caller == "append":
            with pytest.raises(REFUSED):
                _append_to_memory(path, "- New fact.")
        elif caller == "standalone":
            assert not _standalone(tmp_path, _adds).applied
        else:
            result = _commit(tmp_path, path)
            assert result.result is None and result.skipped_reason
    except (UnsafeMemoryPathError, MemoryPublicationPathError):
        assert change in {"symlink", "hardlink"}
    assert swapped and prior.read_text() == MEMORY and path.read_text() == content
    if change in {"symlink", "hardlink"}:
        assert independent.read_text() == content
    assert not (tmp_path / "DREAMS.md").exists()
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("text", [b"\xffinvalid", "# \u4e2d\u6587 \U0001f980 \ufffd\r\n".encode()])
def test_malformed_is_preserved_and_literal_replacement_is_valid(tmp_path, monkeypatch, fallback, text):
    path = tmp_path / "MEMORY.md"
    path.write_bytes(text)
    if fallback:
        _refuse_staging(monkeypatch, path)
    if text.startswith(b"\xff"):
        with pytest.raises(UnicodeDecodeError):
            _append_to_memory(path, "- New fact.")
        assert path.read_bytes() == text
    else:
        assert _append_to_memory(path, "- New fact.") == ((), None)
        assert path.read_bytes().startswith(text) and b"New fact." in path.read_bytes()


@pytest.mark.parametrize("caller", ["append", "standalone"])
def test_first_publication_uses_an_owner_only_file(tmp_path, caller):
    path = tmp_path / "MEMORY.md"
    if caller == "append":
        assert _append_to_memory(path, "- New fact.") == ((), None)
    else:
        assert _standalone(tmp_path, _adds).applied
    assert not path.is_symlink() and path.stat().st_nlink == 1
    assert path.stat().st_mode & 0o777 == 0o600
    assert "New fact." in path.read_text()


@pytest.mark.parametrize("accepted", [False, True])
def test_standalone_first_use_preserves_missing_workspace_behavior(tmp_path, accepted):
    root = tmp_path / "new"
    result = _standalone(root, _adds if accepted else lambda _: "invalid")
    assert result.applied is accepted
    assert root.exists() is accepted
    if accepted:
        assert "New fact." in (root / "MEMORY.md").read_text()


def test_an_identical_replacement_during_model_planning_remains_authoritative(tmp_path):
    target = tmp_path / "MEMORY.md"
    target.write_text(MEMORY)
    prior = tmp_path / "prior.md"

    def save(request):
        target.rename(prior)
        target.write_text(MEMORY)
        return _adds(request)

    result = _standalone(tmp_path, save)
    assert not result.applied and result.reason == "rejected"
    assert prior.read_text() == target.read_text() == MEMORY
    assert not read_memory_preimages(tmp_path)


def test_edit_during_fallback_read_cannot_be_overwritten(tmp_path, monkeypatch):
    target = tmp_path / "MEMORY.md"
    target.write_text(MEMORY)
    _refuse_staging(monkeypatch, target)
    original_open, original_read = os.open, os.read
    writable = None
    edited = False

    def capture(path, flags, *args, **kwargs):
        nonlocal writable
        descriptor = original_open(path, flags, *args, **kwargs)
        if flags & os.O_RDWR:
            writable = descriptor
        return descriptor

    def edit(fd, length):
        nonlocal edited
        part = original_read(fd, length)
        if fd == writable and not part and not edited:
            edited = True
            target.write_text("Concurrent user edit.\n")
        return part

    monkeypatch.setattr(os, "open", capture)
    monkeypatch.setattr(os, "read", edit)
    with pytest.raises(MemoryWriteConflictError):
        _append_to_memory(target, "- New fact.")
    assert edited and target.read_text() == "Concurrent user edit.\n"


@pytest.mark.parametrize("new_bytes", [MEMORY.encode(), b"Concurrent edit.\n", b"\xff"])
def test_replacement_during_final_content_check_is_preserved(tmp_path, monkeypatch, new_bytes):
    path = tmp_path / "MEMORY.md"
    path.write_text(MEMORY)
    prior = tmp_path / "prior.md"
    original_open, original_read = os.open, os.read
    staged = False
    reader = None

    def capture(name, flags, *args, **kwargs):
        nonlocal staged, reader
        descriptor = original_open(name, flags, *args, **kwargs)
        if flags & os.O_EXCL:
            staged = True
        elif staged and Path(name) == path:
            reader = descriptor
        return descriptor

    def replace(fd, length):
        part = original_read(fd, length)
        if fd == reader and not part and not prior.exists():
            path.rename(prior)
            path.write_bytes(new_bytes)
        return part

    monkeypatch.setattr(os, "open", capture)
    monkeypatch.setattr(os, "read", replace)
    with pytest.raises(MemoryWriteConflictError):
        _append_to_memory(path, "- New fact.")
    assert prior.read_text() == MEMORY and path.read_bytes() == new_bytes
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_permission_fallback_never_edits_a_linked_note(tmp_path, monkeypatch, kind):
    path = tmp_path / "MEMORY.md"
    independent = tmp_path / "other.md"
    independent.write_text(MEMORY)
    _link(path, independent, kind)
    _refuse_staging(monkeypatch, path)
    with pytest.raises(UnsafeMemoryPathError):
        _append_to_memory(path, "- New fact.")
    assert path.samefile(independent) and independent.read_text() == MEMORY


def test_directory_at_destination_is_preserved(tmp_path):
    path = tmp_path / "MEMORY.md"
    path.mkdir()
    with pytest.raises(UnsafeMemoryPathError):
        _append_to_memory(path, "- New fact.")
    assert path.is_dir() and not list(path.iterdir())


def test_deep_sweep_discards_the_old_model_plan_after_identical_replacement(tmp_path):
    config, store = _workspace(tmp_path)
    path = config.workspace_dir / "MEMORY.md"
    prior = tmp_path / "prior.md"

    def save(request):
        path.rename(prior)
        path.write_text(MEMORY)
        return _added(request)

    result = _deep(config, store, consolidation=_consolidation(save))
    assert result.promotion.consolidation is None
    assert result.promotion.consolidation_skipped_reason == "MEMORY.md changed while consolidation was running"
    assert prior.read_text() == MEMORY and path.read_text().startswith(MEMORY)
    assert "## Promoted From Short-Term Memory" in path.read_text()
    assert not read_memory_preimages(config.workspace_dir)


def test_direct_commit_can_create_a_new_workspace_with_its_first_preimage(tmp_path):
    root = tmp_path / "new"
    note = root / "MEMORY.md"
    outcome = _commit(root, note, existing="")
    assert outcome.result is not None
    assert "New fact." in note.read_text()
    assert note.stat().st_mode & 0o777 == 0o600
