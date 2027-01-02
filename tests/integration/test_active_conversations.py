"""The optional same-agent private recall path uses the real memory-core session index."""

import asyncio

import pytest

from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostSessionRunner, RuntimePromptInput, SessionState
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import resolve_memory_search_source_policy

ANCHOR = SessionState.new(session_key="agent:main:dm:current", session_id="current")
QUESTION = "What did we decide last time?"
ARGS = {"query": "Cobalt", "minScore": 0}


@pytest.fixture
def chat(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Cobalt is a color.\n")
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    for name, kind in (("previous", "dm"), ("current", "dm"), ("team", "group")):
        key = f"agent:main:{kind}:{name}"
        catalog.upsert_session(
            key,
            {
                "sessionId": name,
                "chatType": "direct" if kind == "dm" else "group",
                "updatedAt": 1790000000000,
            },
        )
        catalog.append_events(
            name,
            [
                {
                    "type": "message",
                    "id": f"{name}-one",
                    "message": {
                        "role": "user",
                        "content": f"Cobalt from {name}.",
                        "__openclaw": {"senderIsOwner": True},
                    },
                }
            ],
            updated_at_ms=1790000000000,
        )
    runner = HostSessionRunner.open(
        root,
        session=ANCHOR,
        catalog=catalog,
        seed_bootstrap=False,
        config=MemoryConfig(root, flags=FeatureFlags(vector_search=False, temporal_decay=False)),
        source_policy=resolve_memory_search_source_policy(remember_across_conversations=True),
    )
    with runner.kit:
        yield runner


def prepare(active, **kw):
    return asyncio.run(
        active.prepare_turn(
            QUESTION,
            session=ANCHOR,
            is_current=lambda: True,
            remember_across_conversations=True,
            **kw,
        )
    )


@pytest.mark.parametrize("enrolled", [False, True])
def test_private_recall_is_bound_to_the_anchor_and_only_the_helper(chat, enrolled):
    sent = []

    async def helper(request):
        result = await request.call_tool(
            "memory_search",
            {
                **ARGS,
                "anchorSessionKey": "agent:main:dm:previous",
                "visibility": "all",
            },
        )
        sent.append((request.tools, result["results"]))
        return "Found the previous choice."

    config = ActiveMemoryConfig(agents=("main",) if enrolled else ())
    active = ActiveMemory(chat.kit, config=config, recall_agent=helper)
    outcome = prepare(active)
    assert outcome.status == "ok", (outcome, sent)
    [(tools, hits)] = sent
    assert tools == (("memory_search", "memory_get") if enrolled else ("memory_search",))
    assert [r["path"] for r in hits if r["source"] == "sessions"] == [
        "sessions/main/previous.jsonl"
    ]
    assert any(r["source"] == "memory" for r in hits) is enrolled
    assert "Found the previous choice." in outcome.prepend_context
    ordinary = chat.kit.dispatch(
        "memory_search",
        {
            **ARGS,
            "corpus": "sessions",
            "conversationRecall": {"scope": "same-agent-private"},
        },
        session=ANCHOR,
    )
    assert ordinary["disabled"] and not ordinary["results"]


def test_native_recall_does_not_broaden_tools_or_enroll_agents_implicitly(chat):
    async def forbidden(_request):
        pytest.fail("No helper was authorized")

    active = ActiveMemory(chat.kit, recall_agent=forbidden)
    assert not asyncio.run(active.prepare_turn(QUESTION, session=ANCHOR)).prepend_context
    assert not prepare(active, allowed_tools=["memory_get"]).prepend_context
    assert not asyncio.run(
        active.prepare_turn(
            QUESTION,
            session=ANCHOR,
            remember_across_conversations=True,
        )
    ).prepend_context
    assert not asyncio.run(
        active.prepare_turn(
            QUESTION,
            session=SessionState.new(session_key="agent:main:group:team", session_id="team"),
            remember_across_conversations=True,
            is_current=lambda: True,
        )
    ).prepend_context


@pytest.mark.parametrize("when", ["before", "after"])
def test_retired_transcript_cannot_ground_a_summary(chat, when):
    observed = []

    async def helper(request):
        result = await request.call_tool("memory_search", ARGS)
        observed.extend(result["results"])
        if when == "after":
            chat.catalog.tombstone_session("previous")
        return "Never release this."

    active = ActiveMemory(chat.kit, recall_agent=helper)
    if when == "before":
        chat.catalog.tombstone_session("previous")
    assert not prepare(active).prepend_context
    assert bool(observed) is (when == "after")


def test_runner_uses_the_pinned_pre_prompt_order_and_keeps_main_tools(chat):
    order = []

    async def helper(request):
        result = await request.call_tool("memory_search", ARGS)
        order.append("helper")
        assert result["results"]
        return "Chosen color is Cobalt."

    async def main(turn):
        request = turn.model_request()
        order.append("main")
        assert "Chosen color is Cobalt." in str(request["messages"])
        assert [t["name"] for t in request["tools"]] == ["memory_search"]
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})

    active = ActiveMemory(chat.kit, remember_across_conversations=True, recall_agent=helper)
    outcome = asyncio.run(
        chat.run_turn(
            QUESTION,
            execute=main,
            active_memory=active,
            prompt_context=RuntimePromptInput(offered_tool_names=["memory_search"]),
        )
    )
    assert outcome.ready, outcome.failures
    assert order == ["helper", "main"]
    assert "Chosen color is Cobalt." not in str(chat.catalog.read_transcript("current"))


def test_private_hook_matches_registered_openclaw_plugin(
    tmp_path, chat, monkeypatch, run_openclaw_probe
):
    import json
    from memory_remains.active_memory import runtime

    base = {
        "remember": True,
        "session": ANCHOR.session_key,
        "message": QUESTION,
        "history": [],
        "trigger": "user",
        "tools": ["memory_search", "memory_get"],
        "config": {},
        "summary": "Previous choice found.",
    }
    rows = [
        {**base, **change}
        for change in (
            {},
            {"config": {"agents": ["main"]}},
            {"tools": ["memory_search"]},
            {"tools": ["memory_get"]},
            {"tools": []},
            {"message": "Hello"},
            {"config": {"enabled": False}},
            {"config": {"mode": "off"}},
            {"config": {"mode": "always"}, "message": "Hello"},
        )
    ]
    (tmp_path / "hook-inputs.json").write_text(json.dumps(rows))
    run_openclaw_probe(
        tmp_path,
        "extensions/active-memory",
        "openclaw_active_hook.probe.ts",
        ACTIVE_HOOK_DIR=str(tmp_path),
    )
    expected = json.loads((tmp_path / "hook-outputs.json").read_text())
    calls = []
    lookup, search = runtime.local_trigger_candidates, chat.kit._memory_search

    def observe_lookup(memory, query, projects):
        calls.append(["search", query])
        return lookup(memory, query, projects)

    def observe_read(*args, **kw):
        calls.append(["scope", kw["conversation_recall"]])
        return search(*args, **kw)

    async def helper(request):
        calls.append(["helper", request.query, request.search_query, list(request.tools)])
        details = await request.call_tool("memory_search", ARGS)
        assert any("from previous" in r["snippet"] for r in details["results"])
        return base["summary"]

    monkeypatch.setattr(runtime, "local_trigger_candidates", observe_lookup)
    monkeypatch.setattr(chat.kit, "_memory_search", observe_read)
    for row, reference in zip(rows, expected, strict=True):
        calls.clear()
        plugin = ActiveMemory(
            chat.kit,
            config=ActiveMemoryConfig.from_mapping(row["config"]),
            recall_agent=helper,
            remember_across_conversations=True,
        )
        result = asyncio.run(
            plugin.prepare_turn(
                row["message"], session=ANCHOR, is_current=lambda: True, allowed_tools=row["tools"]
            )
        )
        assert [calls, result.prepend_context] == reference, row


@pytest.mark.parametrize("when", ["before", "after"])
def test_shared_alias_of_anchor_stops_file_summary(chat, when):
    calls = []

    def share():
        chat.catalog.upsert_session(
            "agent:main:telegram:group:shared",
            {"sessionId": ANCHOR.session_id, "chatType": "group"},
        )

    async def helper(request):
        calls.append("helper")
        details = await request.call_tool("memory_get", {"path": "MEMORY.md"})
        assert "Cobalt" in details["text"]
        if when == "after":
            share()
        return "Never release this."

    if when == "before":
        share()
    active = ActiveMemory(
        chat.kit, config=ActiveMemoryConfig(agents=("main",)), recall_agent=helper
    )
    assert not prepare(active).prepend_context
    assert bool(calls) is (when == "after")


def test_sessions_only_cannot_enable_files(chat):
    from memory_remains.host import HostKit

    policy = resolve_memory_search_source_policy(["sessions"], remember_across_conversations=True)
    kit = HostKit(chat.kit.memory, source_policy=policy, seed_bootstrap=False)
    observed = []

    async def helper(request):
        observed.append(request.tools)
        with pytest.raises(PermissionError):
            await request.call_tool("memory_get", {"path": "MEMORY.md"})
        rows = await request.call_tool("memory_search", {**ARGS, "corpus": "memory"})
        assert {hit["source"] for hit in rows["results"]} == {"sessions"}
        return "Cobalt."

    active = ActiveMemory(kit, config=ActiveMemoryConfig(agents=("main",)), recall_agent=helper)
    result = prepare(active)
    assert observed == [("memory_search",)]
    assert result.status == "ok"


@pytest.mark.parametrize("change", ["edit", "group", "incognito"])
def test_changed_source_is_rechecked_after_the_helper_read(chat, change):
    seen = []

    async def helper(request):
        result = await request.call_tool("memory_search", ARGS)
        seen.extend(result["results"])
        key = "agent:main:dm:previous"
        if change == "edit":
            chat.catalog.append_events(
                "previous",
                [
                    {
                        "type": "message",
                        "id": "update",
                        "message": {"role": "user", "content": "Replace the previous color."},
                    }
                ],
                updated_at_ms=1790000000001,
            )
        else:
            entry = chat.catalog.get_session_entry(key)
            entry.update({"chatType": "group"} if change == "group" else {"incognito": True})
            chat.catalog.upsert_session(key, entry)
        return "Never release this."

    outcome = prepare(ActiveMemory(chat.kit, recall_agent=helper))
    assert seen
    assert not outcome.prepend_context


def test_verifying_selected_sources_does_not_read_other_sqlite_transcripts(chat, monkeypatch):
    seen = []
    read = chat.catalog.read_transcript

    def observe(session_id, *args, **kwargs):
        seen.append(session_id)
        return read(session_id, *args, **kwargs)

    monkeypatch.setattr(chat.catalog, "read_transcript", observe)
    files = chat.kit.memory.workspace.discover_session_transcript_files(
        paths={"sessions/main/previous.jsonl"}
    )
    assert [file.rel_path for file in files] == ["sessions/main/previous.jsonl"]
    assert set(seen) == {"previous"}


def test_custom_visibility_cannot_restore_an_outdated_private_grant(chat, monkeypatch):
    from dataclasses import replace

    snapshot = chat.catalog.snapshot().entries
    visibility = replace(chat.kit._session_visibility, load_catalog=lambda: snapshot)
    monkeypatch.setattr(chat.kit, "_session_visibility", visibility)
    seen = []

    async def helper(request):
        result = await request.call_tool("memory_search", ARGS)
        seen.extend(result["results"])
        key = "agent:main:dm:previous"
        chat.catalog.upsert_session(key, {**snapshot[key], "chatType": "group"})
        return "Never release this."

    outcome = prepare(ActiveMemory(chat.kit, recall_agent=helper))
    assert seen
    assert not outcome.prepend_context
