"""The host chooses the USER.md storage format and its write budget."""

import json

import pytest

from memory_remains.curation import (
    APPEND_DAILY_NOTE,
    UPSERT_USER_DIRECTIVE,
    CurationError,
    CurationPolicy,
    CurationUnavailableError,
    MemoryCurator,
)
from memory_remains.flags import FeatureFlags
from memory_remains.tools.common import MemoryToolInputError

OLD = "Prefer short answers."
NEW = "Prefer detailed summaries."
DAY = "2026-09-25"
NOW_MS = 1_790_375_400_000
ACTIVE = f"<!-- observed: {DAY} | status: active -->\n\n"
SUPERSEDED = f"<!-- observed: {DAY} | status: superseded -->\n\n"


@pytest.mark.parametrize("mode", [None, False, 1, "", "current ", "CURRENT", "archive"])
def test_unknown_storage_modes_never_fall_back_to_a_write_policy(mode):
    with pytest.raises(ValueError):
        CurationPolicy.for_layout(user_directive_mode=mode)


@pytest.mark.parametrize("mode", ["history", "current"])
def test_dispatch_uses_host_mode_even_if_model_requests_the_opposite(tmp_path, mode):
    assert CurationPolicy.for_layout().user_directive_mode == "history"
    policy = CurationPolicy.for_layout(user_directive_mode=mode).without(APPEND_DAILY_NOTE)
    assert policy.user_directive_mode == mode
    curator = MemoryCurator(tmp_path, policy=policy, now_ms=lambda: NOW_MS)
    specs = {spec["name"]: spec for spec in curator.tool_definitions()}
    assert APPEND_DAILY_NOTE not in specs
    upsert = specs[UPSERT_USER_DIRECTIVE]
    schema = upsert["parameters"]
    assert set(schema["properties"]) == {"text", "supersede"}
    assert schema["required"] == ["text"] and schema["additionalProperties"] is False
    description = upsert["description"].lower()
    assert "4000" in description
    if mode == "current":
        assert "in place" in description and "marked superseded" not in description
    else:
        assert "marked superseded" in description

    opposite = "history" if mode == "current" else "current"
    arguments = {"text": NEW, "supersede": OLD, "user_directive_mode": opposite}
    assert curator.dispatch(UPSERT_USER_DIRECTIVE, {"text": OLD})["action"] == "added"
    result = curator.dispatch(UPSERT_USER_DIRECTIVE, json.dumps(arguments))
    expected = f"- {NEW}\n"
    if mode == "history":
        expected = f"{SUPERSEDED}- {OLD}\n\n{ACTIVE}" + expected
    assert result["action"] == "superseded" and result["chars"] == len(expected.rstrip())
    assert (tmp_path / "USER.md").read_bytes() == expected.encode()


@pytest.mark.parametrize("disabled", ["policy", "flag", "flush"])
def test_current_mode_does_not_grant_permission_to_edit(tmp_path, disabled):
    policy = CurationPolicy.for_layout(user_directive_mode="current")
    if disabled == "policy":
        policy = policy.without(UPSERT_USER_DIRECTIVE)
    curator = MemoryCurator(
        tmp_path, policy=policy, flags=FeatureFlags(curated_memory_writes=disabled != "flag")
    )
    flush = disabled == "flush"
    assert UPSERT_USER_DIRECTIVE not in curator.available_operations(memory_flush=flush)
    with pytest.raises(CurationUnavailableError):
        curator.dispatch(UPSERT_USER_DIRECTIVE, {"text": NEW}, memory_flush=flush)
    with pytest.raises(CurationUnavailableError):
        curator.upsert_user_directive(NEW, memory_flush=flush)
    assert not (tmp_path / "USER.md").exists()


@pytest.mark.parametrize("marked", [True, False])
def test_current_mode_replaces_in_place_without_writing_history_elsewhere(tmp_path, marked):
    unrelated = ["MEMORY.md", f"memory/{DAY}.md", "users/alice/USER.md"]
    for name in unrelated:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"- Independent note.\n")
    profile = tmp_path / "USER.md"
    start, end = "# Profile\n\n", "\n\n## Contact\n\nKeep this section.\n"
    profile.write_text(start + (ACTIVE if marked else "") + f"- {OLD}" + end)
    policy = CurationPolicy.for_layout(user_directive_mode="current")
    writes = []
    curator = MemoryCurator(
        tmp_path, policy=policy, now_ms=lambda: NOW_MS, after_write=writes.append
    )
    result = curator.upsert_user_directive(NEW, supersede=OLD)
    assert result.action == "superseded" and result.changed
    assert curator.upsert_user_directive(NEW).action == "unchanged"
    assert writes == [result]
    assert profile.read_text() == start + f"- {NEW}" + end
    assert {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.md")} == {
        "USER.md",
        *unrelated,
    }
    assert all((tmp_path / name).read_bytes() == b"- Independent note.\n" for name in unrelated)


@pytest.mark.parametrize("units", [3999, 4000, 4001])
def test_current_replacement_counts_all_stored_utf16_units(tmp_path, units):
    # A historical entry stays stored even though automatic views hide it.
    prior = f"{SUPERSEDED}- Prefer receipts.\n\n"
    fixed = prior + "- Prefer 📚"
    text = "Prefer 📚" + "x" * (units - len(fixed.encode("utf-16-le")) // 2)
    path = tmp_path / "USER.md"
    raw = f"{prior}- {OLD}\n"
    path.write_text(raw)
    curator = MemoryCurator(
        tmp_path, policy=CurationPolicy.for_layout(user_directive_mode="current")
    )
    if units > 4000:
        with pytest.raises(CurationError, match="4000-char cap"):
            curator.upsert_user_directive(text, supersede=OLD)
        assert path.read_text() == raw
    else:
        result = curator.upsert_user_directive(text, supersede=OLD)
        assert result.chars == units
        assert path.read_text() == f"{prior}- {text}\n"


def test_converting_one_marked_entry_reclaims_its_metadata_budget(tmp_path):
    profile = tmp_path / "USER.md"
    prefix = "x" * (4000 - len(f"\n\n{ACTIVE}- {OLD}")) + "\n\n"
    profile.write_text(f"{prefix}{ACTIVE}- {OLD}\n")
    with pytest.raises(CurationError, match="4000-char cap"):
        MemoryCurator(tmp_path).upsert_user_directive(NEW, supersede=OLD)

    policy = CurationPolicy.for_layout(user_directive_mode="current")
    result = MemoryCurator(tmp_path, policy=policy).upsert_user_directive(NEW, supersede=OLD)
    assert result.chars == 4000 - len(ACTIVE) + len(NEW) - len(OLD)
    assert profile.read_text() == f"{prefix}- {NEW}\n"


def test_current_mode_allows_shrinking_over_budget_and_refuses_renewed_growth(tmp_path):
    policy = CurationPolicy.for_layout(
        user_directive_mode="current", file_caps={"USER.md": 128}
    ).without(APPEND_DAILY_NOTE)
    curator = MemoryCurator(tmp_path, policy=policy)
    path = tmp_path / "USER.md"
    prefix = "x" * 130 + "\n\n"
    path.write_text(f"{prefix}- {NEW}\n")
    result = curator.upsert_user_directive(OLD, supersede=NEW)
    assert result.changed and result.chars > 128
    with pytest.raises(MemoryToolInputError, match="128-char cap"):
        curator.dispatch(UPSERT_USER_DIRECTIVE, {"text": NEW, "supersede": OLD})
    assert path.read_text() == f"{prefix}- {OLD}\n"
