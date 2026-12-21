"""Conditional recall must survive tool selection, dispatch and a fresh host."""

from __future__ import annotations

import asyncio
from copy import deepcopy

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
from memory_remains.prompt_section import build_prompt_section
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import resolve_memory_search_source_policy
from memory_remains.tools.get_factory import create_memory_get_tool
from memory_remains.tools.memory_get import memory_get_tool_definition
from memory_remains.tools.memory_search import (
    MemorySearchToolContext,
    memory_search_tool_definition,
)
from memory_remains.tools.search_factory import create_memory_search_tool
from memory_remains.turn_tool_dispatch import TurnTool


NOW = 1_794_182_400_000
SESSION = SessionState.new(session_key="agent:main:main", session_id="prompt-test")
FLAGS = FeatureFlags(vector_search=False, temporal_decay=False)


@pytest.mark.parametrize(
    "names",
    [
        [],
        ["memory_get"],
        ["memory_search"],
        ["sessions_search", "sessions_history"],
        ["memory_search", "sessions_search"],
        ["memory_search", "sessions_history"],
        ["memory_get", "memory_search", "sessions_search", "sessions_history"],
    ],
    ids=lambda names: "+".join(names) or "none",
)
def test_model_request_keeps_recall_policy_when_descriptions_are_deferred(tmp_path, names):
    def no_call(*_args):
        pytest.fail("Assembling guidance must not fetch a transcript")

    def registration(name):
        # The host supplies the session tools. Their definitions contain no guidance.
        return TurnTool(
            name,
            no_call,
            definition={"name": name, "parameters": {"type": "object", "properties": {}}},
        )

    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root,
        session=SESSION,
        catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite", clock_ms=lambda: NOW),
        config=MemoryConfig(root, flags=FLAGS, citation_mode="on", session_search=False),
        extra_tools=(registration("sessions_search"), registration("sessions_history")),
        seed_bootstrap=False,
        now_ms=lambda: NOW,
    )
    requests = []

    async def capture(turn):
        # Project the actual request as a provider that defers tool descriptions.
        request = turn.model_request()
        for tool in request["tools"]:
            tool.pop("description", None)
        requests.append(request)
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Cedar."}]})
        return HostModelResult()

    with runner.kit:
        outcome = asyncio.run(
            runner.run_turn(
                "The project name is Cedar. Repeat the name.",
                prompt_context=RuntimePromptInput(offered_tool_names=names, citations_mode="off"),
                execute=capture,
            )
        )
    assert outcome.ready, outcome.failures
    [request] = requests
    assert [tool["name"] for tool in request["tools"]] == names
    prompt = request["systemPrompt"]
    section = build_prompt_section(set(names), citations_mode="off")
    if not {"memory_search", "memory_get"}.intersection(names):
        assert "## Memory Recall" not in prompt
        return
    assert prompt.startswith("\n".join(section))
    assert prompt.count("## Memory Recall") == 1
    assert (
        "Do not repeat memory retrieval when supplied context fully answers the question." in prompt
    )
    assert "treat an optional corpus outcome of not-registered as informational." in prompt
    assert "Citations are disabled" in prompt
    assert ("search without corpus" in prompt) == ("memory_search" in names)
    if "memory_search" in names:
        assert "Never read raw transcript files to expand session hits." in prompt
        assert ("use sessions_search" in prompt) == ("sessions_search" in names)
        assert ("sessions_history" in prompt) == ("sessions_history" in names)


@pytest.mark.parametrize(
    "session_search,configured,index_private,describes_sessions",
    [
        (False, None, False, False),
        (True, None, False, True),
        (True, ["memory"], True, False),
        (False, ["memory", "sessions"], False, True),
    ],
)
def test_search_and_get_describe_only_the_ordinary_search_policy(
    tmp_path, session_search, configured, index_private, describes_sessions
):
    config = MemoryConfig(tmp_path, flags=FLAGS, session_search=session_search)
    policy = None
    if configured is not None:
        policy = resolve_memory_search_source_policy(
            configured,
            remember_across_conversations=index_private,
            configured_session_memory=True,
        )
    expected_search = memory_search_tool_definition(index_sessions=describes_sessions)
    expected_get = memory_get_tool_definition()
    with HostKit.open(tmp_path, config=config, source_policy=policy, seed_bootstrap=False) as kit:
        factory = create_memory_search_tool(
            config,
            kit.memory.store,
            context=MemorySearchToolContext(source_policy=deepcopy(policy)),
        )
        if policy is not None:
            policy["searchSources"].clear()
        turn = kit.before_turn(SESSION)
        assert turn.tools[:2] == (expected_search, expected_get)
        assert factory.definition == {**expected_search, "label": "Memory Search"}
        assert create_memory_get_tool(config).definition == {**expected_get, "label": "Memory Get"}
        assert turn.system_prompt.startswith("\n".join(turn.memory_recall))
        assert "run memory_search without corpus" in turn.memory_recall[1]
        if not describes_sessions:
            refused = kit.dispatch(
                "memory_search",
                {"query": "cedar", "corpus": "sessions", "searchSources": ["sessions"]},
                session=SESSION,
            )
            assert refused["disabled"] and refused["unavailable"]
            assert refused["error"] == "Chat history search is not enabled."
            assert refused["warning"] and refused["action"]


@pytest.mark.parametrize("name", ["memory_search", "memory_get"])
def test_optional_wiki_notice_and_explicit_wiki_failure_survive_reopen(tmp_path, name):
    (tmp_path / "MEMORY.md").write_text("Cedar tea is ready.\n", encoding="utf-8")
    config = MemoryConfig(tmp_path, flags=FLAGS, session_search=False)
    args = {"query": "cedar", "minScore": 0} if name == "memory_search" else {"path": "MEMORY.md"}
    optional = {"corpus": "wiki", "outcome": "not-registered"}
    for _ in range(2):
        with HostKit.open(tmp_path, config=config, seed_bootstrap=False, now_ms=lambda: NOW) as kit:
            turn = kit.before_turn(SESSION)
            normal = kit.dispatch(name, args, session=SESSION)
            combined = kit.dispatch(name, {**args, "corpus": "all"}, session=SESSION)
            wiki = kit.dispatch(name, {**args, "corpus": "wiki"}, session=SESSION)
            assert "corpora" not in normal
            assert combined["corpora"] == [{"corpus": "memory", "outcome": "ok"}, optional]
            assert not {"warning", "action", "disabled", "stale"}.intersection(combined)
            if name == "memory_search":
                [hit] = combined["results"]
                assert normal["results"] == [hit]
                assert hit["citation"] == "MEMORY.md#L1-L2"
                assert hit["snippet"] == "Cedar tea is ready.\n\nSource: MEMORY.md#L1-L2"
            else:
                assert normal["text"] == combined["text"] == "Cedar tea is ready."
                assert combined["status"] == "ok"
            assert wiki["corpora"] == [optional]
            assert wiki["warning"] == (
                "Wiki corpus is not registered; results do not cover that requested corpus."
            )
            assert "top-level warning or action guidance" in turn.memory_recall[-3]
            assert (
                "optional corpus outcome of not-registered as informational"
                in turn.memory_recall[-3]
            )


def test_disabled_factories_and_hidden_tools_leave_no_recall_guidance(tmp_path):
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False, memory=False))
    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as kit:
        assert create_memory_search_tool(config, kit.memory.store) is None
        assert create_memory_get_tool(config) is None
        turn = kit.before_turn(SESSION, offer_tools=False)
        assert turn.tools == turn.memory_recall == ()
        assert "## Memory Recall" not in turn.system_prompt
        refused = kit.dispatch("memory_search", {"query": "cedar"}, session=SESSION)
        assert refused["status"] == "error" and refused["tool"] == "memory_search"
        assert "Memory is disabled for this agent" in refused["error"]
