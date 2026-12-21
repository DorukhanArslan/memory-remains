"""Mixed-case plugin policy keys affect availability, never the active runtime identity."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from memory_remains.bootstrap import (
    OPENCLAW_COMPAT_LAYOUT,
    UnsupportedBootstrapMemoryRuntimeError,
    build_workspace_context,
    classification,
)


def context(root, plugins, **options):
    return build_workspace_context(
        root,
        config={"plugins": plugins},
        layout=OPENCLAW_COMPAT_LAYOUT,
        **options,
    )


@pytest.mark.parametrize("slot", ["memory-core", "MeMoRy-CoRe", "memory-fixture", "MeMoRy-Fixture"])
@pytest.mark.parametrize("restriction", ["deny", "disabled", "deny-with-enabled-entry"])
def test_disabled_slot_never_classifies_and_keeps_channel_filter(
    tmp_path, monkeypatch, slot, restriction
):
    (tmp_path / "MEMORY.md").write_text("Local private summary")
    (tmp_path / "SOUL.md").write_text("Local persona")
    classify = Mock(side_effect=AssertionError("A disabled runtime cannot classify"))
    monkeypatch.setattr(classification, "classify_workspace_memory_paths", classify)
    policy_key = " " + slot.upper() + " "
    plugins = {"slots": {"memory": " " + slot + " "}}
    if restriction == "disabled":
        plugins["entries"] = {slot.lower(): {"enabled": False}}
    else:
        plugins["deny"] = [slot.lower() if restriction == "deny" else policy_key]
        if restriction == "deny-with-enabled-entry":
            plugins["entries"] = {slot: {"enabled": True}}
    original = deepcopy(plugins)

    for kind in ("main", "channel"):
        prompt = context(tmp_path, plugins, session_kind=kind).prompt_text
        assert "Local persona" in prompt
        assert ("Local private summary" in prompt) == (kind == "main")
    classify.assert_not_called()
    assert plugins == original


@pytest.mark.parametrize("slot", ["MeMoRy-Fixture", "MeMoRy-CoRe"])
@pytest.mark.parametrize(
    "entries",
    [
        {},
        {"unrelated": {"enabled": False}},
        {"matched": {"enabled": True}},
        {"matched": {"enabled": 0}},
        {"matched": {"enabled": "false"}},
    ],
)
def test_policy_keys_cannot_turn_an_unsupported_runtime_into_a_builtin(tmp_path, slot, entries):
    (tmp_path / "MEMORY.md").write_text("Local private summary")
    settings = {slot.lower() if k == "matched" else k: v for k, v in entries.items()}
    plugins = {"slots": {"memory": slot}, "deny": ["unrelated"], "entries": settings}
    with pytest.raises(UnsupportedBootstrapMemoryRuntimeError, match=slot):
        context(tmp_path, plugins)


@pytest.mark.parametrize("last_enabled", [True, False])
def test_last_boolean_for_the_same_policy_id_controls_disabled_state(tmp_path, last_enabled):
    (tmp_path / "MEMORY.md").write_text("Local private summary")
    plugins = {
        "slots": {"memory": "MeMoRy-Fixture"},
        "entries": {
            "memory-fixture": {"enabled": not last_enabled},
            " MEMORY-Fixture ": {"enabled": last_enabled},
            "memory-FIXTURE": {"config": {}},
        },
    }
    if last_enabled:
        with pytest.raises(UnsupportedBootstrapMemoryRuntimeError, match="MeMoRy-Fixture"):
            context(tmp_path, plugins)
    else:
        assert "Local private summary" in context(tmp_path, plugins).prompt_text


def test_unrelated_denial_keeps_the_exact_builtin_runtime_active(tmp_path, monkeypatch):
    (tmp_path / "MEMORY.md").write_text("Local private summary")
    classify = Mock(wraps=classification.classify_workspace_memory_paths)
    monkeypatch.setattr(classification, "classify_workspace_memory_paths", classify)
    plugins = {"slots": {"memory": "memory-core"}, "deny": ["MEMORY-CORE-OTHER"]}
    assert "Local private summary" in context(tmp_path, plugins).prompt_text
    classify.assert_called_once()
