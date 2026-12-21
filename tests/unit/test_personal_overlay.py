"""Host-authorized personal instructions are per turn and never replace the shared profile."""

from contextlib import contextmanager
import os

import pytest

from memory_remains import bootstrap
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

SHARED = "Answer in plain language."
PERSONAL = "Use the blue project template."


class Catalog:
    def __init__(self, identity="alice"):
        self.identity = identity
        self.shared = True
        self.entered = self.released = self.lookups = 0
        self.on_recheck = None

    @contextmanager
    def open(self):
        self.entered += 1
        try:
            yield self
        finally:
            self.released += 1

    def has_multiple_session_sharing_identities(self):
        return self.shared

    def resolve_profile_id(self, profile_id):
        assert profile_id == "alice"
        self.lookups += 1
        if self.lookups == 2 and self.on_recheck:
            self.on_recheck()
        return self.identity


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "USER.md").write_text(SHARED)
    for name, text in (("alice", PERSONAL), ("bob", "Bob preferences")):
        folder = tmp_path / "users" / name
        folder.mkdir(parents=True)
        (folder / "USER.md").write_text(text)
    return tmp_path


def build(root, catalog, profile="alice", **kwargs):
    selection = bootstrap.PersonalUserProfile(profile, catalog.open)
    return bootstrap.build_workspace_context(root, personal_user=selection, **kwargs)


def users(context):
    return [f for f in context.bootstrap_files if f.name == "USER.md"]


@pytest.mark.parametrize("kind", ["main", "direct"])
def test_current_profile_is_refreshed_in_context_and_released(workspace, kind):
    catalog = Catalog()
    ctx = build(workspace, catalog, session_kind=kind)
    shared, private = users(ctx)
    assert shared.content == SHARED and not shared.personal_user
    assert private.content == PERSONAL and private.personal_user
    assert [f.content for f in ctx.files if f.personal_user] == [PERSONAL]
    assert private.origin == {"kind": "personal", "rootPath": str(workspace / "users/alice")}
    assert ctx.prompt_text.index(SHARED) < ctx.prompt_text.index(PERSONAL)
    assert catalog.entered == catalog.released == 1 and catalog.lookups == 3
    (workspace / "users/alice/USER.md").write_text("New personal preference")
    assert "New personal preference" in build(workspace, catalog).prompt_text
    catalog.identity = "bob"
    second = build(workspace, catalog)
    assert "Bob preferences" in second.prompt_text and PERSONAL not in second.prompt_text
    catalog.identity = None
    assert [f.content for f in users(build(workspace, catalog))] == [SHARED]
    assert PERSONAL not in bootstrap.build_workspace_context(workspace).prompt_text
    assert catalog.entered == catalog.released == 4


@pytest.mark.parametrize("params", [
    *({"session_kind": k} for k in ("group", "channel", "cron", "subagent", "heartbeat")),
    {"run_kind": "cron"}, {"run_kind": "heartbeat"}, {"context_mode": "lightweight"},
    {"exclude_files": ["USER.md"]}, {"context_injection": "never"},
    {"is_interactive_user_facing": False}, {"is_canonical_workspace": False},
    {"has_bootstrap_file_access": False},
    {"context_injection": "continuation-skip", "has_completed_bootstrap_turn": True, "bootstrap_mode": "none"},
])
def test_context_policy_precedes_catalog_access(workspace, params):
    catalog = Catalog()
    ctx = build(workspace, catalog, **params)
    assert PERSONAL not in ctx.prompt_text
    assert not any(f.personal_user for f in ctx.bootstrap_files)
    assert catalog.entered == 0


@pytest.mark.parametrize("bad", [
    None, "", ".", "..", "bob/", "../bob", "alice/../bob", "/bob", "a\\b", "a.b",
    " alice", "alice ", "alice\n", "a" * 129, "_alice", "-alice", 1, True, object(),
])
@pytest.mark.parametrize("selected", [True, False])
def test_invalid_selected_or_resolved_id_does_not_select_a_profile(workspace, bad, selected):
    catalog = Catalog("alice" if selected else bad)
    ctx = build(workspace, catalog, bad if selected else "alice")
    assert [f.content for f in users(ctx)] == [SHARED]
    assert catalog.entered == catalog.released == (0 if selected else 1)


@pytest.mark.parametrize("change", ["retire", "merge", "single", "unavailable", "replace", "move"])
def test_changed_catalog_or_filesystem_cannot_publish_a_stale_profile(workspace, change):
    catalog = Catalog()

    def recheck():
        if change == "single":
            catalog.shared = False
        elif change == "unavailable":
            raise RuntimeError(PERSONAL)
        elif change == "replace":
            directory = workspace / "users/alice"
            directory.rename(workspace / "retired")
            directory.mkdir()
            (directory / "USER.md").write_text("replacement")
        elif change == "move":
            workspace.rename(workspace.with_name("retired"))
            workspace.mkdir()
        else:
            catalog.identity = "bob" if change == "merge" else None

    catalog.on_recheck = recheck
    result = build(workspace, catalog)
    assert [f.content for f in users(result)] == [SHARED]
    assert PERSONAL not in result.prompt_text and PERSONAL not in str(result.warnings)
    assert catalog.entered == catalog.released == 1


@pytest.mark.parametrize("case", ["users", "profile", "leaf", "hard", "directory", "missing", "too-large"])
def test_personal_aliases_and_unusable_sources_leave_shared_defaults(workspace, case):
    leaf = workspace / "users/alice/USER.md"
    bob = workspace / "users/bob/USER.md"
    if case in ("users", "profile"):
        directory = leaf.parents[1] if case == "users" else leaf.parent
        directory.rename(workspace / "physical")
        directory.symlink_to(workspace / "physical", target_is_directory=True)
    else:
        leaf.unlink()
        if case == "leaf":
            leaf.symlink_to(bob)
        elif case == "hard":
            os.link(bob, leaf)
        elif case == "directory":
            leaf.mkdir()
        elif case == "too-large":
            leaf.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    catalog = Catalog()
    result = build(workspace, catalog)
    assert [f.content for f in users(result)] == [SHARED]
    assert "Bob preferences" not in result.prompt_text
    assert catalog.entered == catalog.released == 1


def test_single_user_requires_no_identity_lookup(workspace):
    catalog = Catalog()
    catalog.shared = False
    assert [f.content for f in users(build(workspace, catalog))] == [SHARED]
    assert catalog.lookups == 0 and catalog.released == 1


def test_personal_budget_is_all_or_nothing(workspace):
    leaf = workspace / "users/alice/USER.md"
    leaf.write_text("\U0001f4cc" * 2000 + "x")
    ctx = build(workspace, Catalog())
    assert SHARED in ctx.prompt_text and "\U0001f4cc" not in ctx.prompt_text
    assert any("Personal USER.md" in warning for warning in ctx.warnings)
    leaf.write_text("\U0001f4cc" * 2000)
    assert "\U0001f4cc" * 2000 in build(workspace, Catalog()).prompt_text


@pytest.mark.parametrize("stage", ["prepare", "release", "swap"])
def test_catalog_failures_do_not_fall_back_to_a_retired_selection(workspace, stage):
    @contextmanager
    def open_catalog():
        if stage == "prepare":
            raise RuntimeError("secret-on-entry")
        if stage == "swap":
            workspace.rename(workspace.with_name("first"))
            leaf = workspace / "users/alice/USER.md"
            leaf.parent.mkdir(parents=True)
            leaf.write_text("other agent")
        yield Catalog()
        if stage == "release":
            raise RuntimeError("secret-on-exit")

    selection = bootstrap.PersonalUserProfile("alice", open_catalog)
    result = bootstrap.build_workspace_context(workspace, personal_user=selection)
    assert [f.content for f in users(result)] == [SHARED]
    assert "secret-on-" not in str(result.warnings)
    assert "other agent" not in result.prompt_text


@pytest.mark.parametrize("value", ["a", "0", "a-1_2", "B" * 128])
def test_canonical_user_without_shared_profile_joins_last(workspace, value):
    (workspace / "USER.md").unlink()
    path = workspace / "users" / value / "USER.md"
    path.parent.mkdir()
    path.write_text("current profile")
    result = build(workspace, Catalog(value), path_style="relative")
    assert result.bootstrap_files[-1].personal_user
    assert "current profile" in result.prompt_text


@pytest.mark.parametrize("mode", ["edit", "link", "remove", "rewrite"])
def test_late_file_change_is_not_accepted(workspace, mode):
    leaf = workspace / "users/alice/USER.md"
    catalog = Catalog()

    def change():
        if mode == "edit":
            leaf.write_text("modified")
        elif mode == "link":
            os.link(leaf, workspace / "also-user")
        elif mode == "remove":
            leaf.unlink()
        else:
            tmp = leaf.with_suffix(".new")
            tmp.write_text(PERSONAL)
            tmp.replace(leaf)

    catalog.on_recheck = change
    assert [f.content for f in users(build(workspace, catalog))] == [SHARED]
    assert catalog.released == 1


@pytest.mark.parametrize("point", ["status", "batch", "filter"])
def test_shared_and_personal_files_cannot_come_from_different_workspaces(workspace, point, monkeypatch):
    from memory_remains.bootstrap import context

    name = {
        "status": "resolve_bootstrap_status",
        "batch": "load_workspace_bootstrap_files",
        "filter": "filter_bootstrap_files",
    }[point]
    callback = getattr(context, name)
    original = workspace.with_name(workspace.name + "-original")

    def rotate(*args, **kwargs):
        value = callback(*args, **kwargs)
        if not original.exists():
            workspace.rename(original)
            path = workspace / "users/alice/USER.md"
            path.parent.mkdir(parents=True)
            path.write_text("other agent's private text")
        return value

    monkeypatch.setattr(context, name, rotate)
    result = build(workspace, Catalog())
    assert not any(f.personal_user for f in result.bootstrap_files)
    assert "other agent" not in result.prompt_text


@pytest.mark.parametrize("replacement", ["bob", None, 1])
def test_sharing_refresh_can_retire_the_selected_identity(workspace, replacement):
    class Merged(Catalog):
        def has_multiple_session_sharing_identities(self):
            if self.lookups:
                self.identity = replacement
            return True

    catalog = Merged()
    ctx = build(workspace, catalog)
    assert [f.content for f in users(ctx)] == [SHARED]
    assert PERSONAL not in ctx.prompt_text and "Bob preferences" not in ctx.prompt_text
    assert catalog.released == 1


# Pinned system-prompt-context-files.ts, PERSONAL_USER_CONTEXT_INSTRUCTIONS.
PROFILE_GUIDANCE = (
    "The personal users/<profile-id>/USER.md belongs to this session's selected person "
    "(assigned human owner, otherwise human creator). It supplements shared USER.md and "
    "overrides conflicting shared preferences, not higher-priority rules. Other participants "
    "do not change this personal context."
)


@pytest.mark.parametrize("kind", ["main", "direct"])
@pytest.mark.parametrize("compat", [False, True])
def test_profile_guidance_precedes_the_shared_and_personal_bodies(workspace, kind, compat):
    options = {}
    if compat:
        options.update(layout=bootstrap.OPENCLAW_COMPAT_LAYOUT, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY)
    catalog = Catalog()
    ctx = build(workspace, catalog, session_kind=kind, **options)
    for prompt in (ctx.stable_text, ctx.prompt_text, bootstrap.render_project_context(ctx.files)):
        assert prompt.count(PROFILE_GUIDANCE) == 1
        assert prompt.index("USER.md: durable") < prompt.index(PROFILE_GUIDANCE)
        assert prompt.index(PROFILE_GUIDANCE) < prompt.index(SHARED) < prompt.index(PERSONAL)
    catalog.identity = None
    revoked = build(workspace, catalog, session_kind=kind, **options)
    assert SHARED in revoked.prompt_text
    assert PROFILE_GUIDANCE not in revoked.prompt_text and PERSONAL not in revoked.prompt_text


@pytest.mark.parametrize("params", [
    {"session_kind": "group"},
    {"exclude_files": ["USER.md"]},
    {"session_kind": "channel"},
    {"context_injection": "continuation-skip", "has_completed_bootstrap_turn": True, "bootstrap_mode": "none"},
])
def test_profile_guidance_is_absent_when_the_file_is_excluded(workspace, params):
    ctx = build(workspace, Catalog(), **params)
    assert PROFILE_GUIDANCE not in ctx.prompt_text and PERSONAL not in ctx.prompt_text


def test_profile_guidance_is_absent_when_the_overlay_does_not_fit(workspace):
    (workspace / "users/alice/USER.md").write_text(PERSONAL + "x" * 4001)
    ctx = build(workspace, Catalog())
    assert SHARED in ctx.prompt_text
    assert PROFILE_GUIDANCE not in ctx.prompt_text and PERSONAL not in ctx.prompt_text


def test_profile_guidance_requires_a_prepared_marker_and_appears_only_once():
    unmarked = bootstrap.ContextFile("users/alice/USER.md", "Unmarked")
    blank = bootstrap.ContextFile("  ", "Omitted", personal_user=True)
    marked = bootstrap.ContextFile("USER.md", PERSONAL, personal_user=True)
    assert PROFILE_GUIDANCE not in bootstrap.render_project_context([unmarked, blank])
    text = bootstrap.render_project_context([marked, marked])
    assert text.count(PROFILE_GUIDANCE) == 1
    assert text.index(PROFILE_GUIDANCE) < text.index("## USER.md")
