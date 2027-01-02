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


def test_both_runner_signatures_support_runtime_inspection():
    from typing import get_type_hints
    from memory_remains.host import HostSessionRunner
    from memory_remains.host.managed_session import ManagedHostSessionRunner

    for runner in (HostSessionRunner, ManagedHostSessionRunner):
        assert get_type_hints(runner.run_turn)["active_memory"] == ActiveMemory | None


@pytest.mark.parametrize("publication", ["on-search", "on-write"])
@pytest.mark.parametrize("remember", [False, True])
def test_first_helper_search_can_initialize_a_managed_index(
    tmp_path, remember, publication, monkeypatch
):
    from memory_remains.session_visibility import resolve_memory_search_source_policy

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Cobalt from a file.\n")
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    for name in ("current", "previous"):
        catalog.upsert_session(
            f"agent:main:dm:{name}",
            {"chatType": "direct", "sessionId": name, "updatedAt": 1790000000000},
        )
        catalog.append_events(
            name,
            [
                {
                    "type": "message",
                    "id": name,
                    "message": {
                        "role": "user",
                        "content": f"Cobalt from {name}.",
                        "__openclaw": {"senderIsOwner": True},
                    },
                }
            ],
            updated_at_ms=1790000000000,
        )
    managed = ManagedHostSession.open(
        root,
        catalog=catalog,
        memory_publication=publication,
        seed_bootstrap=False,
        config=MemoryConfig(root, flags=FeatureFlags(vector_search=False)),
        source_policy=resolve_memory_search_source_policy(remember_across_conversations=remember),
    )
    sent = []
    searches = []
    search = managed.store.search

    def count_search(query, **kwargs):
        searches.append(query)
        return search(query, **kwargs)

    monkeypatch.setattr(managed.store, "search", count_search)

    async def helper(request):
        found = await request.call_tool("memory_search", {"query": "Cobalt", "minScore": 0})
        sent.extend(item["path"] for item in found["results"])
        return "Selected Cobalt."

    async def main(turn):
        assert "Selected Cobalt." in str(turn.model_request()["messages"])
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})

    try:
        assert managed.store.index_revision() == 0
        plugin = ActiveMemory(
            managed.kit,
            config=ActiveMemoryConfig() if remember else CONFIG,
            recall_agent=helper,
            remember_across_conversations=remember,
        )
        session = SessionState.new(session_key="agent:main:dm:current", session_id="current")
        result = asyncio.run(
            managed.runner(session).run_turn(
                "What did we decide last time?",
                execute=main,
                active_memory=plugin,
            )
        )
        assert not result.failures
        assert searches == ["Cobalt"]
        assert sent == (["sessions/main/previous.jsonl"] if remember else ["MEMORY.md"])
    finally:
        managed.close()


def test_helper_deadline_runs_while_waiting_for_initial_publication(tmp_path, monkeypatch):
    import threading
    from dataclasses import replace

    root = tmp_path / "workspace"
    root.mkdir()
    managed = ManagedHostSession.open(
        root,
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"),
        config=MemoryConfig(root, flags=FeatureFlags(vector_search=False), session_search=False),
        seed_bootstrap=False,
    )
    release = threading.Event()
    entered = threading.Event()
    queries = []

    def blocked():
        entered.set()
        release.wait(timeout=2)

    async def helper(request):
        await request.call_tool("memory_search", {"query": "aisle"})
        return "NONE"

    async def check():
        plugin = ActiveMemory(
            managed.kit, config=replace(CONFIG, timeout_ms=250), recall_agent=helper
        )
        try:
            result = await plugin.prepare_turn("What did we decide last time?", session=SESSION)
            assert entered.is_set()
            assert result.status == "timeout"
            assert not queries
        finally:
            release.set()

    monkeypatch.setattr(managed.store, "_prepare_first_read", blocked)
    monkeypatch.setattr(
        managed.store, "search", lambda query, **kwargs: queries.append(query) or []
    )
    try:
        asyncio.run(check())
        assert not queries
    finally:
        managed.close()
