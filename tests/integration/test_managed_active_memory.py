"""Managed sessions use the ordinary Active Memory hook for foreground turns."""

import asyncio

import pytest

from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostKit, HostModelResult, RuntimePromptInput, SessionState
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog

SESSION = SessionState.new(session_key="agent:main:main", session_id="managed-recall")
CONFIG = ActiveMemoryConfig(agents=("main",))


@pytest.fixture
def owner(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Choose an aisle seat. <!-- trigger: boarding -->\n")
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False), session_search=False)
    managed = ManagedHostSession.open(
        root,
        config=config,
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"),
        seed_bootstrap=False,
    )
    try:
        managed.reindex(force=True)
        yield managed
    finally:
        managed.close()


def test_managed_recall_only_reaches_the_enabled_turn(owner):
    runner = owner.runner(SESSION)
    plugin = ActiveMemory(owner.kit, config=CONFIG)
    requests = []

    async def capture(turn):
        requests.append(turn.model_request())
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
        return HostModelResult()

    for options in (
        dict(active_memory=plugin),
        {},
        dict(active_memory=plugin, prompt_context=RuntimePromptInput(offered_tool_names=[])),
        dict(active_memory=plugin, sender_is_owner=False),
    ):
        outcome = asyncio.run(runner.run_turn("boarding", execute=capture, **options))
        assert not outcome.failures

    views = [str(req["messages"]) for req in requests]
    assert "Choose an aisle seat." in views[0]
    assert [text.count("<active_memory_plugin>") for text in views] == [1, 0, 0, 0]
    assert not requests[2]["tools"]
    history = owner.catalog.read_continuation(SESSION.session_id, session_key=SESSION.session_key)
    assert "<active_memory_plugin>" not in str(history)


def test_managed_runner_rejects_foreign_plugin_before_model_or_history(owner, tmp_path):
    runner = owner.runner(SESSION)
    before = owner.catalog.snapshot()

    async def unexpected(turn):
        pytest.fail("A foreign plugin must never reach model execution")

    with HostKit.open(tmp_path / "other", seed_bootstrap=False) as foreign:
        plugin = ActiveMemory(foreign, config=CONFIG)
        with pytest.raises(ValueError, match="same HostKit"):
            asyncio.run(runner.run_turn("boarding", execute=unexpected, active_memory=plugin))
    assert owner.catalog.snapshot() == before
