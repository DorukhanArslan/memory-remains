"""An explicit per-turn model tool selection also limits real execution."""

import asyncio

import pytest

from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostSessionRunner, RuntimePromptInput, SessionState
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.turn_tool_dispatch import TurnTool


@pytest.fixture
def hosted(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Choose an aisle seat.")
    calls = []

    def external(call_id, _args):
        calls.append(call_id)
        return {"status": "ok"}

    runner = HostSessionRunner.open(
        root,
        session=SessionState.new(session_key="agent:main:main", session_id="offer-test"),
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite"),
        config=MemoryConfig(root, flags=FeatureFlags(vector_search=False), session_search=False),
        extra_tools=(
            TurnTool("status", external, definition={"name": "status"}),
            TurnTool("internal", external),
        ),
        seed_bootstrap=False,
    )
    with runner.kit:
        yield runner, calls


async def request_tool(turn, name, args, *, threaded=False):
    call = {"type": "toolCall", "id": name, "name": name, "arguments": args}
    turn.record_message({"role": "assistant", "content": [call]})
    if threaded:
        return await turn.dispatch_async(name, name, args)
    return turn.dispatch(name, name, args)


@pytest.mark.parametrize("threaded", [False, True])
@pytest.mark.parametrize(
    "name,args",
    [
        ("memory_get", {"path": "MEMORY.md"}),
        ("append_daily_note", {"text": "Do not save this."}),
        ("status", {}),
        ("internal", {}),
    ],
)
def test_explicit_selection_excludes_unoffered_sources(hosted, threaded, name, args):
    runner, calls = hosted

    async def model(turn):
        request = turn.model_request()
        assert request["tools"] == []
        # Mutating the projected tool list cannot expand execution authority.
        request["tools"].append({"name": name})
        with pytest.raises(KeyError, match="Unknown registered tool"):
            await request_tool(turn, name, args, threaded=threaded)
        assert turn.messages[-1]["isError"]
        assert turn.tools == turn.context.tools == ()
        assert not turn.context.memory_recall
        assert "## Memory Recall" not in turn.context.system_prompt

    outcome = asyncio.run(
        runner.run_turn(
            "Hello.", execute=model, prompt_context=RuntimePromptInput(offered_tool_names=[])
        )
    )
    assert not calls and not outcome.memory_writes_committed
    assert not outcome.ready and outcome.failures[0].phase == "tool"
    (receipt,) = outcome.tools
    assert not receipt["sourceExecuted"] and not receipt["memoryMutationOwner"]


def test_helper_and_main_model_share_narrowed_memory_access(hosted):
    runner, calls = hosted
    observed = []

    async def helper(request):
        observed.append(request.tools)
        return "NONE"

    async def model(turn):
        request = turn.model_request()
        assert [t["name"] for t in request["tools"]] == ["memory_search", "status"]
        assert [t["name"] for t in turn.tools] == ["memory_search"]
        assert turn.context.system_prompt == request["systemPrompt"]
        assert "memory_get" not in request["systemPrompt"]
        result = await request_tool(turn, "memory_search", {"query": "aisle", "minScore": 0})
        assert "aisle" in result["results"][0]["snippet"]
        assert await request_tool(turn, "status", {}, threaded=True) == {"status": "ok"}

    plugin = ActiveMemory(
        runner.kit,
        config=ActiveMemoryConfig(agents=("main",), mode="always"),
        recall_agent=helper,
    )
    outcome = asyncio.run(
        runner.run_turn(
            "Hello.",
            execute=model,
            active_memory=plugin,
            prompt_context=RuntimePromptInput(offered_tool_names=["memory_search", "status"]),
        )
    )
    assert outcome.ready, outcome.failures
    assert observed == [("memory_search",)] and calls == ["status"]


def test_unset_selection_preserves_existing_host_dispatch(hosted):
    runner, calls = hosted

    async def model(turn):
        assert "internal" not in [t["name"] for t in turn.model_request()["tools"]]
        assert (await request_tool(turn, "memory_get", {"path": "MEMORY.md"}))["text"]
        assert await request_tool(turn, "internal", {}) == {"status": "ok"}

    outcome = asyncio.run(runner.run_turn("Hello.", execute=model))
    assert outcome.ready and calls == ["internal"]


def test_explicit_selection_cannot_register_an_undefined_extra(hosted):
    runner, calls = hosted
    outcome = asyncio.run(
        runner.run_turn(
            "Hello.",
            execute=lambda _: pytest.fail("Tool selection should fail before execution"),
            prompt_context=RuntimePromptInput(offered_tool_names=["internal"]),
        )
    )
    assert not outcome.transcript_committed and not calls
    assert any("genuine host registrations" in failure.message for failure in outcome.failures)


@pytest.mark.parametrize("query", ["aisle", "absenttoken"])
def test_main_search_never_schedules_a_post_search_helper(hosted, query):
    runner, _ = hosted
    calls = []

    async def helper(request):
        calls.append("helper")
        return "NONE"

    async def main(turn):
        calls.append("main")
        hits = (await request_tool(turn, "memory_search", {"query": query, "minScore": 0}))[
            "results"
        ]
        if hits:
            excerpt = await request_tool(turn, "memory_get", {"path": hits[0]["path"]})
            assert "aisle" in excerpt["text"]
        assert bool(hits) is (query == "aisle")
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})

    plugin = ActiveMemory(
        runner.kit, config=ActiveMemoryConfig(agents=("main",)), recall_agent=helper
    )
    result = asyncio.run(runner.run_turn("Hello", active_memory=plugin, execute=main))
    assert result.ready, result.failures
    assert calls == ["main"]
