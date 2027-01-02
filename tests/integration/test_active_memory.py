"""Real host integration checks without a model or network."""

import asyncio
from dataclasses import replace

import pytest

from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import (
    HostKit,
    HostModelResult,
    HostSessionRunner,
    RuntimePromptInput,
    SessionState,
)
from memory_remains.session_catalog import MemorySessionCatalog

SESSION = SessionState.new(session_key="agent:main:main", session_id="test-turn")
CONFIG = ActiveMemoryConfig(agents=("main",))
ALWAYS = replace(CONFIG, mode="always")


def setup(root):
    root.mkdir(exist_ok=True)
    (root / "MEMORY.md").write_text("Choose an aisle seat. <!-- trigger: boarding -->\n")
    return MemoryConfig(
        root, flags=FeatureFlags(vector_search=False, temporal_decay=False), session_search=False
    )


@pytest.fixture
def kit(tmp_path):
    with HostKit.open(tmp_path, config=setup(tmp_path), seed_bootstrap=False) as value:
        yield value


def turn(active, message="boarding", **options):
    options.setdefault("session", SESSION)
    return asyncio.run(active.prepare_turn(message, **options))


async def lookup(request):
    result = await request.call_tool("memory_get", {"path": "MEMORY.md"})
    assert "aisle" in result["text"]
    return "Seat <aisle>"


def test_default_fast_and_deep_routes(kit):
    assert not turn(ActiveMemory(kit)).prepend_context
    active = ActiveMemory(kit, config=CONFIG, recall_agent=lookup)
    hit = turn(active)
    assert hit.decision == "strong-lane-one-hit" and "aisle" in hit.prepend_context
    skip = turn(active, "Hello")
    assert skip.decision == "no-recall-intent" and "intentionally skipped" in skip.prepend_context
    deep = turn(active, "What did we decide last time?")
    assert deep.status == "ok" and "Seat &lt;aisle&gt;" in deep.prepend_context
    forced = turn(ActiveMemory(kit, config=ALWAYS, recall_agent=lookup))
    assert forced.prepend_context.count("<active_memory_plugin>") == 2
    off = ActiveMemory(kit, config=replace(CONFIG, mode="off"))
    assert "aisle" in turn(off).prepend_context and not turn(off, "Hello").prepend_context
    assert not turn(ActiveMemory(kit, config=replace(CONFIG, enabled=False))).prepend_context


def test_no_automatic_reads_without_authority(kit):
    async def unexpected(request):
        pytest.fail("unauthorized helper")

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=unexpected)
    for kwargs in (
        dict(trigger="heartbeat"),
        dict(input_provenance={"kind": "inter_session"}),
        dict(session=replace(SESSION, entry={"incognito": True})),
        dict(session=replace(SESSION, kind="group")),
        dict(session=replace(SESSION, entry={"modelSelectionLocked": True})),
        dict(session_enabled=False),
        dict(session=replace(SESSION, session_key="agent:other:main")),
        dict(session=replace(SESSION, session_key="agent:main:subagent:child")),
        dict(allowed_tools=()),
        dict(is_current=lambda: False),
    ):
        assert not turn(active, **kwargs).prepend_context
    assert not turn(active, "  ").prepend_context


def test_only_read_tools_and_grounded_replies(kit):
    retained = []

    async def invent(request):
        retained.append(request.call_tool)
        with pytest.raises(PermissionError):
            await request.call_tool("memory_write", {})
        with pytest.raises(PermissionError):
            await request.call_tool("memory_search", {"corpus": "sessions", "query": "seat"})
        return "Invented fact"

    outcome = turn(ActiveMemory(kit, config=ALWAYS, recall_agent=invent), "question")
    assert outcome.status == "no_relevant_memory" and not outcome.prepend_context
    with pytest.raises(PermissionError):
        asyncio.run(retained[0]("memory_get", {"path": "MEMORY.md"}))


def test_recheck_after_tool_and_after_agent(kit):
    granted = True

    async def revoke(request):
        nonlocal granted
        await lookup(request)
        granted = False
        return "Stale"

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=revoke)
    assert not turn(active, is_current=lambda: granted, authority_fingerprint="v1").prepend_context
    granted = True
    assert not turn(active, is_current=lambda: granted, authority_fingerprint="v1").prepend_context
    assert not granted


def test_cache_needs_revision_and_live_authority(kit):
    calls = []

    async def read(request):
        calls.append(1)
        return await lookup(request)

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=read)
    for revision in ("v1", "v1", "v2", None, None):
        assert (
            turn(active, "hello", authority_fingerprint=revision, is_current=lambda: True).status
            == "ok"
        )
    assert len(calls) == 4
    assert not turn(
        active, "hello", authority_fingerprint="v2", is_current=lambda: False
    ).prepend_context


def test_timeout_closes_tools_and_opens_breaker(kit):
    async def stall(request):
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            with pytest.raises(PermissionError):
                await request.call_tool("memory_get", {"path": "MEMORY.md"})
            return "Stale"

    active = ActiveMemory(
        kit,
        config=replace(ALWAYS, timeout_ms=250, circuit_breaker_max_timeouts=1),
        recall_agent=stall,
    )
    assert turn(active, "hello").status == "timeout"
    assert turn(active, "hello").status == "timeout"


def test_opt_in_runner_injects_only_into_current_projection(tmp_path):
    root = tmp_path / "workspace"
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite")
    runner = HostSessionRunner.open(
        root, session=SESSION, catalog=catalog, config=setup(root), seed_bootstrap=False
    )
    seen = []

    async def capture(turn):
        seen.append(str(turn.model_request()["messages"]))
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}]})
        return HostModelResult()

    with runner.kit:
        active = ActiveMemory(runner.kit, config=CONFIG)
        for options in (
            dict(active_memory=active),
            {},
            dict(active_memory=active, prompt_context=RuntimePromptInput(offered_tool_names=[])),
            dict(active_memory=active, sender_is_owner=False),
        ):
            outcome = asyncio.run(runner.run_turn("boarding", execute=capture, **options))
            assert outcome.ready, outcome.failures
        assert [text.count("<active_memory_plugin>") for text in seen] == [1, 0, 0, 0]
        assert "<active_memory_plugin>" not in str(
            catalog.read_continuation(SESSION.session_id, session_key=SESSION.session_key)
        )


def test_local_content_must_survive_lookup_and_publication(kit):
    source = kit.memory.workspace.root / "MEMORY.md"

    async def drop_after_read(request):
        summary = await lookup(request)
        source.unlink()
        return summary

    outcome = turn(ActiveMemory(kit, config=ALWAYS, recall_agent=drop_after_read))
    assert not outcome.prepend_context

    received = []

    async def search(request):
        rows = await request.call_tool("memory_search", {"query": "aisle", "minScore": 0})
        received.append(rows)
        return "stale"

    assert not turn(ActiveMemory(kit, config=ALWAYS, recall_agent=search)).prepend_context
    assert "aisle" not in str(received)


def test_deleted_content_is_not_replayed_from_cache(kit):
    active = ActiveMemory(kit, config=ALWAYS, recall_agent=lookup)
    options = dict(is_current=lambda: True, authority_fingerprint="v1")
    assert turn(active, "hello", **options).status == "ok"
    (kit.memory.workspace.root / "MEMORY.md").unlink()
    assert not turn(active, "hello", **options).prepend_context


def test_session_reset_and_provider_switch_do_not_reuse(kit):
    from memory_remains.active_memory import RecallProvider

    reads = []

    async def read(name, args):
        reads.append(name)
        return {"text": "External"}

    async def fetch(request):
        return (await request.call_tool("memory_get", {"path": "MEMORY.md"}))["text"]

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=fetch)
    opts = dict(is_current=lambda: True, authority_fingerprint="v1")
    provider = RecallProvider(read, ("memory_search", "memory_get"))
    assert "External" in turn(active, "hi", provider=provider, **opts).prepend_context
    assert "aisle" in turn(active, "hi", **opts).prepend_context
    assert (
        "External"
        in turn(
            active, "hi", provider=provider, session=replace(SESSION, session_id="second"), **opts
        ).prepend_context
    )
    assert len(reads) == 2


def test_cancel_during_recall_does_not_start_the_model(tmp_path):
    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root,
        session=SESSION,
        catalog=MemorySessionCatalog(tmp_path / "s.sqlite"),
        config=setup(root),
        seed_bootstrap=False,
    )

    async def exercise():
        started = asyncio.Event()

        async def slow(request):
            started.set()
            await asyncio.sleep(20)
            return "NONE"

        async def forbidden(turn):
            pytest.fail("The host started a cancelled model call")

        active = ActiveMemory(runner.kit, config=ALWAYS, recall_agent=slow)
        pending = asyncio.create_task(
            runner.run_turn("hi", execute=forbidden, active_memory=active)
        )
        await asyncio.wait_for(started.wait(), 2)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(pending, 1)

    with runner.kit:
        asyncio.run(exercise())


@pytest.mark.parametrize(
    "key",
    [
        "direct:alice",
        "group:team",
        "channel:team",
        "internal-session-effects:work",
        "unknown",
        "global",
        "main:active-memory:012345abcdef",
    ],
)
def test_short_session_keys_cannot_bypass_scope(kit, key):
    active = ActiveMemory(kit, config=replace(CONFIG, denied_chat_ids=("alice",)))
    assert not turn(active, session=replace(SESSION, session_key=key)).prepend_context


def test_clear_revokes_pending_requests_and_prevents_repopulation(kit):
    calls = []

    async def reset(request):
        calls.append(1)
        summary = await lookup(request)
        active.clear()
        return summary

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=reset)
    for _ in range(2):
        assert not turn(
            active, "hello", is_current=lambda: True, authority_fingerprint="v1"
        ).prepend_context
    assert len(calls) == 2


def test_actual_search_results_are_usable(kit):
    seen = []

    async def search(request):
        result = await request.call_tool("memory_search", {"query": "aisle", "minScore": 0})
        seen.extend(row["snippet"] for row in result["results"])
        return "Aisle"

    outcome = turn(ActiveMemory(kit, config=ALWAYS, recall_agent=search), "hi")
    assert any("aisle" in text for text in seen)
    assert outcome.status == "ok" and "Aisle" in outcome.prepend_context


def test_private_transcripts_need_an_explicit_scoped_provider_and_never_replay(kit):
    from memory_remains.active_memory import RecallProvider

    requests = []

    async def read(name, args):
        requests.append(args)
        return {"results": [{"snippet": "Cedar"}]}

    async def fetch(request):
        assert request.tools == ("memory_search",)
        await request.call_tool("memory_search", {"query": "project"})
        return "Cedar"

    active = ActiveMemory(kit, recall_agent=fetch)
    opts = dict(
        provider=RecallProvider(read, ("memory_search",), private_transcripts=True),
        authority_fingerprint="v1",
        is_current=lambda: True,
    )
    question = "What did we decide last time?"
    assert not turn(active, question, **opts).prepend_context
    for _ in range(2):
        assert (
            "Cedar"
            in turn(active, question, remember_across_conversations=True, **opts).prepend_context
        )
    assert requests == [{"query": "project", "corpus": "sessions"}] * 2


def test_same_admitted_request_coalesces_and_agents_keep_separate_sessions(kit):
    calls = []

    async def counted(request):
        calls.append(1)
        await asyncio.sleep(0)
        return await lookup(request)

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=counted)

    async def exercise():
        async def run(session=SESSION):
            return await active.prepare_turn(
                "flight",
                session=session,
                run_id="run",
                message_id="first",
                is_current=lambda: True,
                authority_fingerprint="v1",
            )

        a, b = await asyncio.gather(run(), run())
        assert a == b and a.status == "ok"
        assert len(calls) == 1
        await run(replace(SESSION, session_id="next"))
        assert len(calls) == 2
        active.forget_run("run")

    asyncio.run(exercise())


def test_image_only_and_internal_events_do_not_start_automatic_recall(tmp_path):
    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root,
        session=SESSION,
        catalog=MemorySessionCatalog(tmp_path / "s.sqlite"),
        config=setup(root),
        seed_bootstrap=False,
    )
    calls = []

    async def record(request):
        calls.append(1)
        return "NONE"

    async def capture(turn):
        assert "<active_memory_plugin>" not in str(turn.model_request()["messages"])
        return HostModelResult()

    with runner.kit:
        active = ActiveMemory(runner.kit, config=ALWAYS, recall_agent=record)
        media = {
            "role": "user",
            "content": [{"type": "image", "mimeType": "image/png", "data": "YQ=="}],
        }
        job = RuntimePromptInput(
            transcript_prompt="",
            fragments=({"kind": "runtime-instruction", "text": "internal job"},),
        )
        for msg, ctx in ((media, None), ("job", job)):
            result = asyncio.run(
                runner.run_turn(msg, execute=capture, active_memory=active, prompt_context=ctx)
            )
            assert result.ready, result.failures
    assert not calls


def test_file_replacement_forces_a_fresh_read_within_cache_ttl(kit):
    calls = []

    async def read(request):
        row = await request.call_tool("memory_get", {"path": "MEMORY.md"})
        calls.append(row["text"])
        return row["text"]

    active = ActiveMemory(kit, config=ALWAYS, recall_agent=read)
    options = dict(authority_fingerprint="unchanged-access", is_current=lambda: True)
    assert "aisle" in turn(active, "hello", **options).prepend_context
    (kit.memory.workspace.root / "MEMORY.md").write_text("Window seat.\n")
    assert "Window seat" in turn(active, "hello", **options).prepend_context
    assert len(calls) == 2
