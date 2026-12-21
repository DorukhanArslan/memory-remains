"""An unreadable workspace instruction must get another chance on a later turn."""

import asyncio
import errno
import os

import pytest

from memory_remains import HostModelResult, HostSessionRunner, SessionState, TurnUsage
from memory_remains.bootstrap import build_workspace_context
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.session_catalog import MemorySessionCatalog


@pytest.mark.parametrize("name", ["AGENTS.md", "SOUL.md", "USER.md"])
@pytest.mark.parametrize("failures", [0, 2, 3])
def test_continuation_after_setup_and_catalog_reopen(tmp_path, monkeypatch, name, failures):
    key = "agent:main:main"
    instruction = "Use short paragraphs in the weekly update."
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    attempts = 0
    original = os.open

    def open_file(path, *args, **kwargs):
        nonlocal attempts
        if path == str(tmp_path / name) and attempts < failures:
            attempts += 1
            raise BlockingIOError(errno.EAGAIN, "Try again")
        return original(path, *args, **kwargs)

    async def turn():
        catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
        runner = HostSessionRunner.open(
            tmp_path, catalog=catalog, config=config,
            session=SessionState.new(session_key=key, session_id="one"),
            seed_bootstrap=True, context_injection="continuation-skip",
            templates={name: instruction, "BOOTSTRAP.md": "Complete setup now."},
        )
        prompts = []

        async def execute(request):
            prompts.append(request.model_request()["systemPrompt"])
            request.record_message({"role": "assistant", "content": [{"type": "text", "text": "OK"}]})
            return HostModelResult(TurnUsage(20, 3))

        try:
            result = await runner.run_turn("Next message", execute=execute)
            assert result.ready, result.failures
            saved = catalog.get_session_entry(key)["sdkHostLifecycle"]["completedBootstrapTurn"]
            return prompts[0], saved
        finally:
            runner.kit.close()

    async def run():
        with monkeypatch.context() as patch:
            patch.setattr(os, "open", open_file)
            first, saved = await turn()
        # Completing setup removes BOOTSTRAP.md. A fresh runner now reads the saved marker.
        (tmp_path / "BOOTSTRAP.md").unlink()
        second, _ = await turn()

        assert attempts == failures
        assert ("[UNREADABLE: " in first) == (failures == 3)
        assert (instruction in first) == (failures < 3)
        assert (instruction in second) == (failures == 3)
        assert saved is (failures < 3)

    asyncio.run(run())


@pytest.mark.parametrize("injection", ["always", "continuation-skip"])
def test_denied_reads_remain_retryable_until_success(tmp_path, monkeypatch, injection):
    target = tmp_path / "SOUL.md"
    target.write_text("Keep answers concise.")
    original = os.open

    def deny(path, *args, **kwargs):
        if path == str(target):
            raise PermissionError(errno.EACCES, "Permission denied")
        return original(path, *args, **kwargs)

    def prepare():
        return build_workspace_context(tmp_path, bootstrap_mode="full", context_injection=injection)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", deny)
        for _ in range(2):
            context = prepare()
            assert "[UNREADABLE: EACCES:" in context.prompt_text
            assert context.record_completed_bootstrap_turn is False
    recovered = prepare()
    assert "Keep answers concise." in recovered.prompt_text
    assert recovered.record_completed_bootstrap_turn is True


@pytest.mark.parametrize("cap", [200, 60_000])
def test_selected_refusal_blocks_completion_even_if_omitted_by_budget(tmp_path, cap):
    (tmp_path / "AGENTS.md").write_text("A" * 300)
    (tmp_path / "note.txt").write_text("Ordinary note")
    (tmp_path / "USER.md").symlink_to("note.txt")

    def prepare(**kwargs):
        return build_workspace_context(tmp_path, bootstrap_mode="full", **kwargs)

    selected = prepare(total_max_chars=cap)
    user = next(file for file in selected.bootstrap_files if file.name == "USER.md")
    assert user.unreadable_reason == "symlink path component not allowed"
    assert not user.missing
    diagnostic = "[UNREADABLE: symlink path component not allowed]"
    assert (diagnostic in selected.prompt_text) == (cap > 200)
    assert not selected.record_completed_bootstrap_turn

    excluded = prepare(total_max_chars=cap, exclude_files=["USER.md"])
    assert all(file.name != "USER.md" for file in excluded.bootstrap_files)
    assert excluded.record_completed_bootstrap_turn


def test_missing_files_and_literal_diagnostic_text_are_not_read_failures(tmp_path):
    (tmp_path / "SOUL.md").write_text("[UNREADABLE: sample text]")
    context = build_workspace_context(tmp_path, bootstrap_mode="full")
    assert "[MISSING] Expected at:" in context.prompt_text
    assert "[UNREADABLE: sample text]" in context.prompt_text
    assert context.record_completed_bootstrap_turn


@pytest.mark.parametrize("options", [
    {"bootstrap_mode": "none"},
    {"bootstrap_mode": "limited"},
    {"bootstrap_mode": "full", "context_injection": "never"},
    {"bootstrap_mode": "full", "context_mode": "lightweight"},
    {"bootstrap_mode": "full", "run_kind": "heartbeat"},
])
def test_readable_files_do_not_override_the_injection_decision(tmp_path, options):
    (tmp_path / "AGENTS.md").write_text("Review the request.")
    assert not build_workspace_context(tmp_path, **options).record_completed_bootstrap_turn
