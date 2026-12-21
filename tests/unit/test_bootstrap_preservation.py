"""Configuring a workspace must not consume a customized first-run checklist."""

from dataclasses import replace
import os

import pytest

from memory_remains.bootstrap import (
    DEFAULT_WORKSPACE_LAYOUT,
    bootstrap_status,
    build_workspace_context,
    initialize_agent_workspace,
    read_workspace_setup_state,
)
from memory_remains.bootstrap import lifecycle


NAME = "BOOTSTRAP.md"
TEMPLATES = {NAME: "Standard checklist.\n"}
CUSTOM = b"Custom checklist.\r\n1. Read the journal first.\n"


def _configure(root, evidence):
    if evidence == "memory":
        (root / "memory").mkdir()
    elif evidence == "skill":
        skill = root / "skills" / "setup"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_bytes(b"Run on startup")
    else:
        (root / evidence).write_bytes(b"Configured\n")


@pytest.mark.parametrize("existing", [True, False], ids=["preexisting", "edited-seed"])
@pytest.mark.parametrize(
    "evidence", ["memory", "USER.md", "MEMORY.md", "SOUL.md", "IDENTITY.md", "skill"]
)
def test_configured_profile_keeps_custom_first_run_instructions(tmp_path, existing, evidence):
    if not existing:
        initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=1000)
    path = tmp_path / NAME
    path.write_bytes(CUSTOM)
    original = path.stat()
    _configure(tmp_path, evidence)
    for now in (2000, 3000):
        init = initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=now)
        assert not init.bootstrap_removed and init.bootstrap_pending
        assert not init.state.setup_completed and init.bootstrap_status == "pending"
        assert init.state == read_workspace_setup_state(tmp_path)
        assert init.state.bootstrap_seeded_at == (
            "1970-01-01T00:00:02.000Z" if existing else "1970-01-01T00:00:01.000Z"
        )
        assert path.read_bytes() == CUSTOM
        assert os.path.samestat(original, path.stat())
        assert path.stat().st_mtime_ns == original.st_mtime_ns
        assert (
            "Read the journal first."
            in build_workspace_context(tmp_path, bootstrap_mode="full").prompt_text
        )
    path.unlink()
    result = initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=4000)
    assert result.state.setup_completed and result.bootstrap_status == "complete"
    assert not result.bootstrap_removed and not path.exists()


@pytest.mark.parametrize(
    "actual,template",
    [
        (b"first\r\n", "first\n"),
        (b"first\n", "first"),
        (b"first ", "first"),
        (b"\xef\xbb\xbftext", "text"),
        (b"\xff", "\ufffd"),
        (b"\x00", ""),
        (b"", "was not empty"),
        (b"not the template", "old template"),
        (b"original seed", None),
    ],
)
def test_only_exact_template_bytes_authorize_cleanup(tmp_path, actual, template):
    (tmp_path / NAME).write_bytes(actual)
    _configure(tmp_path, "memory")
    result = initialize_agent_workspace(
        tmp_path, templates={NAME: template} if template is not None else None
    )
    assert not result.bootstrap_removed and result.bootstrap_pending
    assert (tmp_path / NAME).read_bytes() == actual


@pytest.mark.parametrize("kind", ["external", "dangling", "hardlink", "directory", "unreadable"])
def test_ambiguous_template_identity_keeps_setup_pending(tmp_path, kind, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    path = root / NAME
    other = tmp_path / "other"
    other.write_text(TEMPLATES[NAME])
    if kind in {"external", "dangling"}:
        path.symlink_to(other if kind == "external" else tmp_path / "missing")
    elif kind == "hardlink":
        os.link(other, path)
    elif kind == "directory":
        path.mkdir()
    else:
        path.write_bytes(other.read_bytes())
        original_open = os.open

        def refuse(candidate, *args, **kwargs):
            if os.fspath(candidate) == str(path):
                raise PermissionError("not readable")
            return original_open(candidate, *args, **kwargs)

        monkeypatch.setattr(os, "open", refuse)
    info = path.lstat()
    _configure(root, "USER.md")
    result = initialize_agent_workspace(root, templates=TEMPLATES)
    assert not result.state.setup_completed and bootstrap_status(root) == "pending"
    assert result.bootstrap_pending and not result.bootstrap_removed
    assert os.path.samestat(info, path.lstat())
    assert other.read_text() == TEMPLATES[NAME]


@pytest.mark.parametrize("edit", ["overwrite", "replace", "relink", "same-bytes", "removed"])
def test_recheck_the_original_after_setup_publication(tmp_path, edit, monkeypatch):
    initialize_agent_workspace(tmp_path, templates=TEMPLATES)
    _configure(tmp_path, "memory")
    path = tmp_path / NAME
    publish = lifecycle._write_state

    def change(root, state, **kwargs):
        publish(root, state, **kwargs)
        if not state.setup_completed:
            return
        if edit == "overwrite":
            path.write_bytes(CUSTOM)
        elif edit == "removed":
            path.unlink()
        else:
            replacement = tmp_path / "replacement"
            if edit == "relink":
                replacement.symlink_to("USER.md")
            else:
                replacement.write_bytes(path.read_bytes() if edit == "same-bytes" else CUSTOM)
            replacement.replace(path)

    monkeypatch.setattr(lifecycle, "_write_state", change)
    result = initialize_agent_workspace(tmp_path, templates=TEMPLATES)
    assert result.state == read_workspace_setup_state(tmp_path)
    if edit == "removed":
        assert result.state.setup_completed and not path.exists()
        return
    assert (
        result.bootstrap_pending
        and not result.bootstrap_removed
        and not result.state.setup_completed
    )
    if edit == "relink":
        assert path.is_symlink()
    else:
        assert path.read_bytes() == (TEMPLATES[NAME].encode() if edit == "same-bytes" else CUSTOM)


@pytest.mark.parametrize("template", ["", "Seed\n", "---\ntitle: Bootstrap\n---\n\nSeed\n"])
def test_unchanged_resolved_template_still_completes(tmp_path, template):
    templates = {NAME: template}
    initialize_agent_workspace(tmp_path, templates=templates)
    _configure(tmp_path, "USER.md")
    result = initialize_agent_workspace(tmp_path, templates=templates)
    assert (
        result.bootstrap_removed and result.state.setup_completed and not result.bootstrap_pending
    )
    assert not (tmp_path / NAME).exists()


def test_host_layout_protects_its_own_checklist(tmp_path):
    layout = replace(DEFAULT_WORKSPACE_LAYOUT, bootstrap_file="START.md")
    (tmp_path / "START.md").write_bytes(CUSTOM)
    _configure(tmp_path, "memory")
    result = initialize_agent_workspace(tmp_path, layout=layout)
    assert result.bootstrap_pending and not result.bootstrap_removed
    assert (tmp_path / "START.md").read_bytes() == CUSTOM


@pytest.mark.parametrize("edit", ["write", "replace", "identical-replacement"])
def test_a_new_checklist_at_the_final_unlink_is_not_removed(tmp_path, monkeypatch, edit):
    initialize_agent_workspace(tmp_path, templates=TEMPLATES)
    _configure(tmp_path, "memory")
    path = tmp_path / NAME
    unlink = os.unlink
    replacement = tmp_path / "replacement"
    replacement.write_bytes(CUSTOM if edit == "replace" else path.read_bytes())
    changed = False

    def intervene(candidate, *args, **kwargs):
        nonlocal changed
        if not changed and os.path.basename(candidate) == NAME:
            changed = True
            if edit == "write":
                path.write_bytes(CUSTOM)
            else:
                replacement.replace(path)
        return unlink(candidate, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", intervene)
    result = initialize_agent_workspace(tmp_path, templates=TEMPLATES)
    assert changed
    assert path.read_bytes() == (TEMPLATES[NAME].encode() if edit == "identical-replacement" else CUSTOM)
    assert result.bootstrap_pending and not result.bootstrap_removed
    assert not read_workspace_setup_state(tmp_path).setup_completed


@pytest.mark.parametrize("stage", ["profile", "save", "saved", "cleanup"])
@pytest.mark.parametrize("alias", [True, False])
def test_swapping_the_workspace_never_touches_the_replacement(tmp_path, monkeypatch, stage, alias):
    root, moved, other = [tmp_path / name for name in ("workspace", "moved", "other")]
    initialize_agent_workspace(root, templates=TEMPLATES, now_ms=1000)
    initialize_agent_workspace(other, templates=TEMPLATES, now_ms=3000)
    _configure(root, "memory")
    foreign = read_workspace_setup_state(other)
    profile, save, unlink = lifecycle.workspace_profile_looks_configured, lifecycle._write_state, os.unlink
    swapped = False

    def swap(at):
        nonlocal swapped
        if stage == at and not swapped:
            swapped = True
            root.rename(moved)
            if alias:
                root.symlink_to(other, target_is_directory=True)
            else:
                other.rename(root)

    def configured(*args, **kwargs):
        result = profile(*args, **kwargs)
        swap("profile")
        return result

    def publish(*args, **kwargs):
        swap("save")
        save(*args, **kwargs)
        swap("saved")

    def discard(path, *args, **kwargs):
        if os.path.basename(path) == NAME:
            swap("cleanup")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(lifecycle, "workspace_profile_looks_configured", configured)
    monkeypatch.setattr(lifecycle, "_write_state", publish)
    monkeypatch.setattr(os, "unlink", discard)
    with pytest.raises(lifecycle.WorkspaceBootstrapSeedConflictError, match="workspace"):
        initialize_agent_workspace(root, templates=TEMPLATES, now_ms=4000)
    assert swapped
    assert read_workspace_setup_state(root) == foreign
    assert (root / NAME).read_bytes() == TEMPLATES[NAME].encode()


@pytest.mark.parametrize(
    "failure",
    [
        "mkdir", "mkdir-edit", "rename", "rename-edit", "before-rename",
        "unlink", "unlink-retry", "unlink-edit", "restore-occupied",
        "restore-denied", "publish", "newer-state",
    ],
)
def test_publication_and_retirement_failures_preserve_the_owner(tmp_path, monkeypatch, failure):
    initial = initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=1000).state
    _configure(tmp_path, "memory")
    path = tmp_path / NAME
    seed = path.read_bytes()
    newer = replace(initial, bootstrap_seeded_at="2026-10-01T01:02:03.000Z")
    second = b"Later instructions.\n"
    save, create = lifecycle._write_state, lifecycle.tempfile.mkdtemp
    rename, unlink = os.rename, os.unlink
    injected = False

    def publish(*args, **kwargs):
        nonlocal injected
        if failure == "publish":
            injected = True
            raise PermissionError("state")
        save(*args, **kwargs)
        if failure == "newer-state" and not injected:
            injected = True
            path.write_bytes(CUSTOM)
            save(tmp_path, newer)

    def allocate(*args, **kwargs):
        nonlocal injected
        if failure.startswith("mkdir") and kwargs.get("prefix", "").startswith(".bootstrap-cleanup-"):
            injected = True
            if failure == "mkdir-edit":
                path.write_bytes(CUSTOM)
            raise PermissionError("stage")
        return create(*args, **kwargs)

    def move(src, dst, *args, **kwargs):
        nonlocal injected
        if src == path:
            if failure in ("rename", "rename-edit"):
                injected = True
                if failure == "rename-edit":
                    path.write_bytes(CUSTOM)
                raise PermissionError("retire")
            if failure in ("before-rename", "restore-occupied", "restore-denied"):
                injected = True
                path.write_bytes(CUSTOM)
        result = rename(src, dst, *args, **kwargs)
        if src == path and failure == "restore-occupied":
            path.write_bytes(second)
        return result

    def discard(candidate, *args, **kwargs):
        nonlocal injected
        if failure.startswith("unlink") and os.path.basename(candidate) == NAME:
            if not injected or failure == "unlink":
                injected = True
                if failure == "unlink-edit":
                    path.write_bytes(CUSTOM)
                raise PermissionError("cleanup")
        return unlink(candidate, *args, **kwargs)

    def refuse_restore(*args):
        raise PermissionError("restore")

    monkeypatch.setattr(lifecycle, "_write_state", publish)
    monkeypatch.setattr(lifecycle.tempfile, "mkdtemp", allocate)
    monkeypatch.setattr(os, "rename", move)
    monkeypatch.setattr(os, "unlink", discard)
    if failure == "restore-denied":
        monkeypatch.setattr(lifecycle, "_restore_checklist", refuse_restore, raising=False)

    def retry():
        return initialize_agent_workspace(tmp_path, templates=TEMPLATES, now_ms=2000)

    if failure == "publish":
        with pytest.raises(PermissionError, match="state"):
            retry()
        assert injected and path.read_bytes() == seed
        assert read_workspace_setup_state(tmp_path) == initial
        return
    if failure.startswith("restore"):
        with pytest.raises(lifecycle.WorkspaceBootstrapSeedConflictError, match="Preserved") as exc:
            retry()
        (copy,) = tmp_path.glob(".bootstrap-cleanup-*/" + NAME)
        assert str(copy) in str(exc.value) and copy.read_bytes() == CUSTOM
        if failure == "restore-occupied":
            assert path.read_bytes() == second
        else:
            assert not path.exists()
        assert injected and read_workspace_setup_state(tmp_path) == initial
        return

    result = retry()
    assert injected and not result.bootstrap_removed
    assert path.stat().st_nlink == 1
    assert result.state == read_workspace_setup_state(tmp_path)
    if failure in ("mkdir", "rename", "unlink", "unlink-retry"):
        assert result.state.setup_completed and path.read_bytes() == seed
    else:
        assert result.bootstrap_pending and path.read_bytes() == CUSTOM
        assert result.state == (newer if failure == "newer-state" else initial)
