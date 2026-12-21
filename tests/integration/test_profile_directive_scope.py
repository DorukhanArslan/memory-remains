"""A general USER.md edit must not silently reinterpret a project-specific preference."""

from __future__ import annotations


import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.bootstrap import build_workspace_context
from memory_remains.curation import CurationError, upsert_user_directive_text

DAY = "2026-09-25"
OLD = "Prefer rubyquartz."
NEW = "Prefer jadeclover."
KEY = "example.org/Private"
PRIVATE = f"<!-- project: {KEY} -->"
MARKER = f"<!-- observed: {DAY} | status: active -->\n\n"
OTHER = "<!-- project: example.org/Other -->"


def _prompt(root, *keys):
    return build_workspace_context(root, active_project_keys=keys).prompt_text


@pytest.mark.parametrize("annotation", [
    PRIVATE, "<!-- project: -->", "<!-- project: missing", "<!-- project: a>b -->",
    "<!-- PROJECT: Example.ORG/Private -->",
    "<!-- project: example.org/Private; example.org/Other -->",
])
@pytest.mark.parametrize("layout", ["plain", "managed", "supersede"])
def test_unscoped_requests_cannot_match_restricted_or_malformed_entries(tmp_path, layout, annotation):
    prefix = "" if layout == "plain" else MARKER
    raw = f"{prefix}- {OLD} {annotation}\r\n"
    path = tmp_path / "USER.md"
    path.write_bytes(raw.encode())
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    with Memory.from_workspace(tmp_path, config=config, initialize=False) as memory:
        curator = memory.curator()
        before = memory.store.read_published_index()
        assert OLD not in _prompt(tmp_path)
        with pytest.raises(CurationError, match="project scope"):
            if layout == "supersede":
                curator.upsert_user_directive(NEW, supersede=OLD, observed=DAY)
            else:
                curator.upsert_user_directive(OLD, observed=DAY)
        assert memory.store.read_published_index() == before
        assert path.read_bytes() == raw.encode()
        assert NEW not in _prompt(tmp_path)


@pytest.mark.parametrize("annotation", [PRIVATE, "<!-- project: -->", "<!-- project: missing"])
@pytest.mark.parametrize("prefix", ["", MARKER])
def test_project_comment_on_a_following_line_still_belongs_to_the_entry(prefix, annotation):
    raw = f"{prefix}- {OLD}\n\n{annotation}\n"
    with pytest.raises(CurationError, match="project scope"):
        upsert_user_directive_text(raw, OLD, observed=DAY)


@pytest.mark.parametrize("annotation", [PRIVATE, "<!-- project: -->", "<!-- project: missing"])
def test_insertion_cannot_transfer_a_following_project_comment_to_another_entry(tmp_path, annotation):
    path = tmp_path / "USER.md"
    raw = f"{MARKER}- {OLD}\n{annotation}\n"
    path.write_text(raw)
    assert OLD not in _prompt(tmp_path)
    with pytest.raises(CurationError, match="project scope"):
        upsert_user_directive_text(raw, NEW, observed=DAY)
    assert path.read_text() == raw and OLD not in _prompt(tmp_path)


@pytest.mark.parametrize("marker", ["", MARKER])
def test_explicit_same_scope_repeat_keeps_the_original_bytes(marker):
    raw = f"{marker}- {OLD} {PRIVATE}\n"
    assert upsert_user_directive_text(raw, f"{OLD} {PRIVATE}", observed=DAY) == (raw, "unchanged")


def test_explicit_replacement_preserves_current_project_access(tmp_path):
    raw = f"{MARKER}- {OLD} {PRIVATE}\n"
    updated, action = upsert_user_directive_text(
        raw, f"{NEW} <!-- PROJECT: Example.ORG/Private -->", supersede=OLD, observed=DAY,
    )
    assert action == "superseded" and f"- {OLD} {PRIVATE}" in updated
    (tmp_path / "USER.md").write_text(updated)
    assert OLD not in _prompt(tmp_path, KEY)
    assert NEW in _prompt(tmp_path, KEY)
    assert NEW not in _prompt(tmp_path)
    assert NEW not in _prompt(tmp_path, "example.org/Other")


@pytest.mark.parametrize("annotation", [OTHER, "<!-- project: -->", "<!-- project: missing"])
def test_a_replacement_cannot_change_project_or_use_an_invalid_scope(annotation):
    raw = f"{MARKER}- {OLD} {PRIVATE}\n"
    with pytest.raises(CurationError, match="project scope"):
        upsert_user_directive_text(raw, f"{NEW} {annotation}", supersede=OLD, observed=DAY)


def test_repeating_an_unscoped_manual_or_annotated_preference_preserves_it():
    for prefix in ("", MARKER):
        for annotation in ("", " <!-- see MEMORY.md -->"):
            raw = f"{prefix}- {OLD}{annotation}\n"
            assert upsert_user_directive_text(raw, OLD, observed=DAY) == (raw, "unchanged")


def test_unrelated_preference_beside_private_entry_stays_global(tmp_path):
    raw = f"{MARKER}- {OLD} {PRIVATE}\n"
    updated, action = upsert_user_directive_text(raw, NEW, observed=DAY)
    (tmp_path / "USER.md").write_text(updated)
    assert action == "added"
    assert NEW in _prompt(tmp_path) and OLD not in _prompt(tmp_path)
    assert OLD in _prompt(tmp_path, KEY)


@pytest.mark.parametrize("prefix", ["", MARKER])
def test_equivalent_project_key_with_different_host_case_preserves_bytes(prefix):
    raw = f"{prefix}- {OLD} {PRIVATE}\n"
    assert upsert_user_directive_text(
        raw, f"{OLD} <!-- PROJECT: Example.ORG/Private -->", observed=DAY,
    ) == (raw, "unchanged")


def test_explicit_old_project_name_must_agree_with_the_target():
    raw = f"{MARKER}- {OLD} {PRIVATE}\n"
    with pytest.raises(CurationError, match="project scope"):
        upsert_user_directive_text(
            raw, f"{NEW} {PRIVATE}", supersede=f"{OLD} {OTHER}", observed=DAY,
        )


@pytest.mark.parametrize("carrier", [PRIVATE, "<!-- project: -->"])
def test_new_directive_cannot_inherit_a_second_project_annotation(carrier):
    # The old item independently retains its first scope even after the split.
    raw = f"{MARKER}- {OLD} {carrier}\n{carrier}\n"
    with pytest.raises(CurationError, match="project scope"):
        upsert_user_directive_text(raw, NEW, observed=DAY)
