"""Keep HostKit's model tools aligned with the read factories and direct Python APIs."""

import asyncio
import json
from unittest.mock import Mock, patch

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import (
    HostKit,
    HostModelResult,
    HostSessionRunner,
    RuntimePromptInput,
    SessionState,
)
from memory_remains.host import kit as host
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.standing_intents import IntentAudience
from memory_remains.tools.get_factory import create_memory_get_tool
from memory_remains.tools.search_factory import create_memory_search_tool
from memory_remains.turn_tool_dispatch import TurnTool

NOW = 1_794_182_400_000
SESSION = SessionState.new(session_key="agent:main:main", session_id="read-tools")
PATH = "memory/cedar.md"
TEXT = "Cedar archive."
READS = {"memory_search": {"query": "cedar"}, "memory_get": {"path": PATH}}
DISABLED = "Memory is disabled for this agent. Enable memory search for this agent, then retry."


def _workspace(tmp_path, enabled=False, writes=False):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / PATH).write_text(TEXT + "\n", encoding="utf-8")
    flags = FeatureFlags(vector_search=False, memory=enabled, curated_memory_writes=writes)
    return MemoryConfig(root, flags=flags, session_search=False)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("writes", [False, True])
def test_host_read_flag_leaves_intents_and_curated_writes_independent(tmp_path, enabled, writes):
    config = _workspace(tmp_path, enabled, writes)
    audience = IntentAudience("webchat", "alice")
    with HostKit.open(config.workspace_dir, config=config, now_ms=lambda: NOW) as kit:
        assert (create_memory_search_tool(config, kit.memory.store) is not None) is enabled
        assert (create_memory_get_tool(config) is not None) is enabled
        reads = list(READS) if enabled else []
        edit_names = [item["name"] for item in kit.curator.tool_definitions()]
        assert bool(edit_names) is writes
        assert [item["name"] for item in kit.tools()] == reads + edit_names
        turn = kit.before_turn(SESSION, intent_audience=audience)
        assert [item["name"] for item in turn.tools] == reads + ["intent"] + edit_names
        assert ("## Memory Recall" in turn.system_prompt) is enabled
        assert bool(turn.memory_recall) is enabled
        assert kit.before_turn(SESSION, offer_tools=False).tools == ()

        call = kit.dispatcher(SESSION, intent_audience=audience)
        assert call("intent", {"action": "list"})["intents"] == []
        note = call("append_daily_note", {"text": "Separate note."})
        if writes:
            assert note["status"] == "ok"
            assert "Separate note." in (config.workspace_dir / note["path"]).read_text("utf-8")
        else:
            assert note["error"] == "tool append_daily_note is not available"


@pytest.mark.parametrize("name", READS)
@pytest.mark.parametrize("transport", ["mapping", "json", "dispatcher", "invalid", "missing"])
def test_disabled_calls_stop_before_retrieval_and_provenance(tmp_path, name, transport):
    config = _workspace(tmp_path)
    observer = Mock()
    with HostKit.open(config.workspace_dir, config=config) as kit:
        args = READS[name]
        if transport == "invalid":
            args = {"path": False, "query": False}
        elif transport == "missing":
            args = None
        elif transport == "json":
            args = json.dumps(args)
        with (
            patch.object(host, "execute_memory_get_tool") as read,
            patch.object(kit.memory.store, "search") as search,
        ):
            if transport == "dispatcher":
                result = kit.dispatcher(SESSION, write_provenance=observer)(name, args)
            else:
                result = kit.dispatch(name, args, session=SESSION, write_provenance=observer)
            assert result == {"status": "error", "tool": name, "error": DISABLED}
            read.assert_not_called()
            search.assert_not_called()
            assert not observer.mock_calls


@pytest.mark.parametrize("name", READS)
def test_disabled_read_tools_still_validate_the_transport_first(tmp_path, name):
    config = _workspace(tmp_path)
    with HostKit.open(config.workspace_dir, config=config) as kit:
        call = kit.dispatcher(SESSION)
        assert call(name, "{")["error"].startswith("invalid JSON arguments")
        assert call(name, "[]")["error"] == "arguments must be a JSON object"
        with pytest.raises(TypeError, match="arguments must be a mapping"):
            call(name, 42)


@pytest.mark.parametrize("enabled", [False, True])
def test_direct_retrieval_remains_available_across_reopen(tmp_path, enabled):
    config = _workspace(tmp_path, enabled)
    for _ in range(2):
        with HostKit.open(config.workspace_dir, config=config) as kit:
            assert kit.memory.get(PATH)["text"].strip() == TEXT
            assert kit.memory.search("cedar")["results"][0]["path"] == PATH
            assert kit.memory.store.search("cedar")[0].path == PATH
            for name, args in READS.items():
                result = kit.dispatch(name, json.dumps(args), session=SESSION)
                if enabled:
                    assert TEXT in json.dumps(result)
                else:
                    assert result == {"status": "error", "tool": name, "error": DISABLED}


def _runner(tmp_path, enabled, extra_tools=()):
    config = _workspace(tmp_path, enabled)
    return HostSessionRunner.open(
        config.workspace_dir,
        session=SESSION,
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite", clock_ms=lambda: NOW),
        config=config,
        extra_tools=extra_tools,
        seed_bootstrap=False,
    )


@pytest.mark.parametrize("enabled", [False, True])
def test_first_and_later_model_requests_respect_both_read_factories(tmp_path, enabled):
    runner = _runner(tmp_path, enabled)
    snapshots = []

    async def model(turn):
        request = turn.model_request()
        snapshots.append((
            [tool["name"] for tool in request["tools"]],
            "## Memory Recall" in request["systemPrompt"],
        ))
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "OK."}]})
        return HostModelResult()

    with runner.kit:
        for _ in range(2):
            outcome = asyncio.run(
                runner.run_turn("Hello.", prompt_context=RuntimePromptInput(), execute=model)
            )
            assert outcome.ready, outcome.failures
    assert snapshots == [(list(READS) if enabled else [], enabled)] * 2


@pytest.mark.parametrize("name", READS)
def test_disabled_tool_cannot_be_reintroduced_by_prompt_selection(tmp_path, name):
    runner = _runner(tmp_path, False)
    with runner.kit:
        outcome = asyncio.run(
            runner.run_turn(
                "Hello.",
                prompt_context=RuntimePromptInput(offered_tool_names=[name]),
                execute=Mock(side_effect=AssertionError("unexpected model call")),
            )
        )
        assert not outcome.transcript_committed
        assert any("genuine host registrations" in failure.message for failure in outcome.failures)


@pytest.mark.parametrize("name", READS)
@pytest.mark.parametrize("enabled", [False, True])
def test_runner_keeps_builtin_read_names_reserved(tmp_path, name, enabled):
    tool = TurnTool(name, lambda *_: {})
    with pytest.raises(ValueError, match="exactly one registration"):
        _runner(tmp_path, enabled, extra_tools=(tool,))


@pytest.mark.parametrize("enabled", [False, True])
def test_file_read_observer_only_runs_for_an_enabled_read(tmp_path, enabled):
    config = _workspace(tmp_path, enabled)
    observer = Mock()
    observer.prepare_memory_read.return_value = observer.on_untrusted_recall
    with HostKit.open(config.workspace_dir, config=config) as kit:
        result = kit.dispatch(
            "memory_get", {"path": PATH}, session=SESSION, write_provenance=observer
        )
        if enabled:
            assert result["text"].strip() == TEXT
            observer.prepare_memory_read.assert_called_once_with((config.workspace_dir / PATH).resolve())
            observer.on_untrusted_recall.assert_called_once_with()
        else:
            assert result["error"] == DISABLED
            assert not observer.mock_calls
