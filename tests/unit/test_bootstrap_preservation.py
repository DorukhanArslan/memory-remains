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

    def change(root, state):
        publish(root, state)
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
