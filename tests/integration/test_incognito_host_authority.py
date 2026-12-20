"""Private turns and searches must leave no host-owned transcript or recall evidence."""
from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from memory_remains import HostKit, SessionState, TurnUsage
from memory_remains.consolidation._util import hash_query
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.host.lifecycle import HostModelResult, HostSessionRunner
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import SessionVisibilityContext, SessionVisibilityPolicy
from memory_remains.tools.memory_search import MemorySearchRecallOwner, MemorySearchToolContext
from memory_remains.tools.search_factory import create_memory_search_tool


NOW = 1_794_182_400_000
DAY = "memory/2026-11-09.md"
QUERY = "kestrel amberprobe"
MESSAGE = "The synthetic transcript contains crystalmarker."
CHAT = SessionState.new(session_key="agent:main:dm:sample", session_id="sample")
FLAG = replace(CHAT, entry={**CHAT.entry, "incognito": True})
PRIVATE = replace(CHAT, session_key="agent:main:dashboard:incognito-synthetic")
SHORT = replace(CHAT, session_key=" Dashboard:Incognito-Synthetic ")
READER = SessionState.new(session_key="agent:main:dm:reader", session_id="reader")


def _now():
    return NOW


def _note(root, path=DAY):
    source = root / path
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("- The compass collection contains a citrine kestrel instrument.\n", encoding="utf-8")


def _search(kit, state, query=QUERY):
    return kit.dispatch("memory_search", {"query": query, "minScore": 0}, session=state)["results"]


def _assert_absent(root, *markers):
    for path in root.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for marker in markers:
                assert marker.encode() not in data, path.name


@pytest.mark.parametrize("session,initial", [
    (PRIVATE, None), (SHORT, None), (FLAG, None), (FLAG, CHAT.entry),
    (FLAG, {"sessionId": "different"}), (CHAT, FLAG.entry),
], ids=["key", "short-key", "fresh-flag", "resumed-flag", "different-id", "stored-flag"])
def test_private_request_fails_before_workspace_or_catalog_writes(tmp_path, session, initial):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    if initial is not None:
        catalog.upsert_session(CHAT.session_key, initial)
    before = catalog.snapshot()
    workspace = tmp_path / "workspace"
    with pytest.raises(ValueError, match="Incognito"):
        HostSessionRunner.open(workspace, catalog=catalog, session=session, now_ms=_now)
    assert not workspace.exists()
    assert MemorySessionCatalog(catalog.path).snapshot() == before


def test_managed_runner_cannot_resume_an_ordinary_chat_with_a_private_flag(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    owner = ManagedHostSession.open(tmp_path / "workspace", catalog=catalog, now_ms=_now)
    try:
        with pytest.raises(ValueError, match="Incognito"):
            owner.runner(FLAG)
    finally:
        owner.close()
    assert catalog.read_transcript(CHAT.session_id).events == ()


@pytest.mark.parametrize("change", ["caller", "catalog", "rotated", "retained", "during-prompt", "during-append"])
def test_durable_admission_rechecks_session_authority(tmp_path, monkeypatch, change):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    workspace = tmp_path / "workspace"
    runner = HostSessionRunner.open(workspace, catalog=catalog, session=CHAT, now_ms=_now)
    admitted = []

    async def reply(turn):
        admitted.append(turn)
        return HostModelResult(TurnUsage(20, 2))

    if change == "caller":
        runner.session = FLAG
    elif change == "catalog":
        catalog.upsert_session(CHAT.session_key, FLAG.entry)
    elif change == "retained":
        catalog.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
    elif change == "rotated":
        catalog.upsert_session(CHAT.session_key, {"sessionId": "next"})
    else:
        owner, method = (runner.kit, "before_turn") if change == "during-prompt" else (catalog, "append_message")
        original = getattr(owner, method)

        def switch(*args, **kwargs):
            catalog.upsert_session(CHAT.session_key, FLAG.entry)
            return original(*args, **kwargs)

        monkeypatch.setattr(owner, method, switch)
    try:
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply))
        assert not outcome.ready and outcome.failures and not admitted
    finally:
        runner.kit.close()
    fresh = MemorySessionCatalog(catalog.path)
    assert fresh.read_transcript(CHAT.session_id).events == ()
    with HostKit.open(workspace, session_catalog=fresh, now_ms=_now) as kit:
        assert not _search(kit, READER, "crystalmarker")
    _assert_absent(tmp_path, "crystalmarker")


def test_ordinary_restart_preserves_existing_visibility_and_volatile_id_isolation(tmp_path):
    path, root = tmp_path / "catalog.sqlite", tmp_path / "workspace"
    catalog = MemorySessionCatalog(path, clock_ms=_now)
    catalog.upsert_session(PRIVATE.session_key, PRIVATE.entry)
    catalog.append_events(PRIVATE.session_id, [{"type": "message", "id": "volatile",
        "message": {"role": "user", "content": "volatilemarker"}}], session_key=PRIVATE.session_key)

    async def reply(turn):
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}],
                             "usage": {"input": 20, "output": 2}})
        return HostModelResult(TurnUsage(20, 2))

    for message in (MESSAGE, "Continue the ordinary conversation."):
        catalog = MemorySessionCatalog(path, clock_ms=_now)
        runner = HostSessionRunner.open(root, catalog=catalog, session=CHAT, now_ms=_now)
        try:
            assert asyncio.run(runner.run_turn(message, execute=reply)).ready
        finally:
            runner.kit.close()

    reopened = MemorySessionCatalog(path, clock_ms=_now)
    reopened.upsert_session(READER.session_key, READER.entry)
    with HostKit.open(root, session_catalog=reopened, now_ms=_now) as kit:
        assert _search(kit, READER, "crystalmarker")[0]["path"] == "sessions/main/sample.jsonl"
        assert not _search(kit, READER, "volatilemarker")
    visibility = SessionVisibilityContext.from_catalog(reopened, SessionVisibilityPolicy(visibility="self"))
    with HostKit.open(root, session_catalog=reopened, session_visibility=visibility, now_ms=_now) as kit:
        assert not _search(kit, READER, "crystalmarker")
        assert _search(kit, CHAT, "crystalmarker")
    _assert_absent(tmp_path, "volatilemarker")


@pytest.mark.parametrize("options", [
    {}, {"dreaming_enabled": True}, {"dreaming": True}, {"dreaming_enabled": True, "dreaming": True},
], ids=["defaults", "legacy", "automatic", "both"])
@pytest.mark.parametrize("signal", ["ordinary", "key", "short-key", "flag", "stored"])
def test_search_returns_hits_without_private_recall_after_reopen(tmp_path, options, signal):
    root = tmp_path / "workspace"
    _note(root)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, FLAG.entry if signal == "stored" else CHAT.entry)
    state = {"key": PRIVATE, "short-key": SHORT, "flag": FLAG}.get(signal, CHAT)
    events = []
    with HostKit.open(root, session_catalog=catalog, now_ms=_now, on_event=events.append, **options) as kit:
        assert _search(kit, state)[0]["path"] == DAY
    with HostKit.open(root, session_catalog=MemorySessionCatalog(catalog.path), now_ms=_now) as kit:
        assert not _search(kit, READER, "amberprobe")
        path = recall_store_path(root)
        if signal == "ordinary" and options:
            rows = read_recall_store(path, NOW)["entries"].values()
            assert sum(row["recallCount"] for row in rows) == 1
            assert sum(event.get("query") == QUERY for event in events if event["type"] == "memory.recall.recorded") == 1
        else:
            assert not events and not path.exists()
            _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


@pytest.mark.parametrize("path,observer", [("MEMORY.md", True), (DAY, False)])
def test_private_legacy_search_suppresses_skipped_events_and_unobserved_writes(tmp_path, path, observer):
    _note(tmp_path, path)
    events = []
    with HostKit.open(tmp_path, now_ms=_now, dreaming_enabled=True,
                      on_event=events.append if observer else None) as kit:
        assert _search(kit, PRIVATE)[0]["path"] == path
        assert not _search(kit, PRIVATE, "amberprobe")
    assert not events and not recall_store_path(tmp_path).exists()
    _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


@pytest.mark.parametrize("route", ["factory", "explicit-owner", "automatic"])
def test_direct_private_search_cannot_submit_to_a_recorder(tmp_path, route):
    _note(tmp_path)
    events = []
    with HostKit.open(tmp_path, now_ms=_now, dreaming=True, on_event=events.append) as kit:
        memory = kit.memory
        if route == "factory":
            tool = create_memory_search_tool(memory.config, memory.store, agent_session_key=PRIVATE.session_key,
                                              on_event=events.append, context=MemorySearchToolContext(clock=_now))
            hits = tool.execute("search", {"query": QUERY, "minScore": 0})["details"]["results"]
            tool.wait_for_recalls()
        else:
            recorder = MemorySearchRecallOwner(memory.config, on_event=events.append)
            context = MemorySearchToolContext(clock=_now, recall=recorder if route == "explicit-owner" else None)
            hits = memory.search(QUERY, agent_session_key=PRIVATE.session_key, context=context)["results"]
            recorder.wait()
        assert hits[0]["path"] == DAY
    assert not events and not recall_store_path(tmp_path).exists()
    _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


def test_private_alias_routes_to_the_same_volatile_catalog_as_the_full_key(tmp_path):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(SHORT.session_key, CHAT.entry)
    catalog.append_message(CHAT.session_id, {"role": "user", "content": MESSAGE}, session_key=SHORT.session_key)
    assert catalog.get_session_entry(PRIVATE.session_key)["incognito"] is True
    assert catalog.read_transcript(CHAT.session_id, session_key=PRIVATE.session_key).events
    assert catalog.read_transcript(CHAT.session_id) is None
    assert not catalog.snapshot().entries
    _assert_absent(tmp_path, "crystalmarker")


@pytest.mark.parametrize("source", ["concurrent", "retained"])
def test_new_runner_cannot_overwrite_a_private_entry_while_registering(tmp_path, monkeypatch, source):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    runner = HostSessionRunner.open(tmp_path / "workspace", catalog=catalog, session=CHAT, now_ms=_now)
    if source == "concurrent":
        original = catalog.upsert_session

        def register(*args, **kwargs):
            original(CHAT.session_key, FLAG.entry)
            return original(*args, **kwargs)

        monkeypatch.setattr(catalog, "upsert_session", register)
    else:
        catalog.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)

    async def reply(turn):
        pytest.fail("A private transcript reached the model")

    try:
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply))
        assert not outcome.ready and outcome.failures
    finally:
        runner.kit.close()
    assert catalog.read_transcript(CHAT.session_id).events == ()
    assert catalog.read_continuation(CHAT.session_id, session_key=CHAT.session_key)["instanceEntry"]["incognito"]
    _assert_absent(tmp_path, "crystalmarker")


@pytest.mark.parametrize("change", ["unavailable", "private-first", "private-last"])
def test_recall_requires_an_ordinary_session_before_and_after_retrieval(tmp_path, monkeypatch, change):
    root = tmp_path / "workspace"
    _note(root)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, FLAG.entry if change == "private-first" else CHAT.entry)
    events = []
    with HostKit.open(root, session_catalog=catalog, dreaming_enabled=True, now_ms=_now,
                      on_event=events.append) as kit:
        original = kit.memory.store.search

        def switch(*args, **kwargs):
            hits = original(*args, **kwargs)
            catalog.upsert_session(CHAT.session_key, FLAG.entry if change == "private-last" else CHAT.entry)
            return hits

        def unavailable(*args):
            raise OSError("Synthetic catalog failure")

        if change == "unavailable":
            monkeypatch.setattr(catalog, "_connect", unavailable)
        else:
            monkeypatch.setattr(kit.memory.store, "search", switch)
        assert _search(kit, CHAT)[0]["path"] == DAY
    assert not events and not recall_store_path(root).exists()
    _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


@pytest.mark.parametrize("state", ["key", "short-key", "flag", "stored", "retained"])
@pytest.mark.parametrize("action", ["threshold", "forced", "reset"])
def test_private_maintenance_does_not_save_a_daily_or_session_note(tmp_path, state, action):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, FLAG.entry if state == "stored" else CHAT.entry)
    if state == "retained":
        catalog.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
    session = {"key": PRIVATE, "short-key": SHORT, "flag": FLAG}.get(state, CHAT)
    messages = [{"role": "user", "content": MESSAGE}]
    root = tmp_path / "workspace"
    events = []
    with HostKit.open(root, session_catalog=catalog, now_ms=_now, dreaming=True, on_event=events.append) as kit:
        if action == "threshold":
            result = kit.after_turn(session, transcript=messages, usage=TurnUsage(176_000, 10))
            assert result.flush is None and result.flush_decision.reason == "runtime_skip:incognito"
        elif action == "forced":
            assert kit.request_flush(session, transcript=messages) is None
        else:
            reset = kit.on_new_session(session, command="reset", session_id="next", transcript=messages)
            assert reset.saved is None and reset.session.entry.get("incognito") is True
    assert not events and not (root / DAY).exists()
    _assert_absent(tmp_path, "crystalmarker")


@pytest.mark.parametrize("source", ["visibility", "retained", "rotated"])
def test_private_search_respects_a_stored_flag_outside_the_active_node(tmp_path, source):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    if source == "visibility":
        catalog.upsert_session(CHAT.session_key, FLAG.entry)
        options = {"session_visibility": SessionVisibilityContext.from_catalog(catalog)}
    else:
        active = {"sessionId": "replacement"} if source == "rotated" else CHAT.entry
        catalog.upsert_session(CHAT.session_key, active)
        catalog.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
        options = {"session_catalog": catalog}
    root = tmp_path / "workspace"
    _note(root)
    events = []
    with HostKit.open(root, now_ms=_now, dreaming_enabled=True, on_event=events.append, **options) as kit:
        assert _search(kit, CHAT)[0]["path"] == DAY
    assert not events and not recall_store_path(root).exists()
    _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


@pytest.mark.parametrize("forced", [True, False])
def test_private_flag_revokes_an_already_prepared_flush(tmp_path, forced):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    root = tmp_path / "workspace"
    with HostKit.open(root, session_catalog=catalog, now_ms=_now) as kit:
        if forced:
            flush = kit.request_flush(CHAT, transcript=[])
        else:
            flush = kit.after_turn(CHAT, transcript=[], usage=TurnUsage(176_000, 10)).flush
        assert flush is not None
        catalog.upsert_session(CHAT.session_key, FLAG.entry)
        with pytest.raises(ValueError, match="Incognito"):
            flush.dispatch("write", {"path": flush.target, "content": "- " + MESSAGE})
        assert (root / flush.target).read_bytes() == b""
    _assert_absent(tmp_path, "crystalmarker")


@pytest.mark.parametrize("automatic", [False, True], ids=["legacy", "automatic"])
@pytest.mark.parametrize("source", [
    "bound-visibility", "retained-visibility", "retained-padded", "short-agent-case",
    "short-visibility", "queued-update",
])
def test_all_private_authorities_veto_recall_and_flush(tmp_path, monkeypatch, source, automatic):
    from memory_remains import MemoryConfig
    import memory_remains.tools.memory_search as search

    root = tmp_path / "workspace"
    _note(root)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    session = CHAT
    options = {"session_catalog": catalog}
    switched = []
    if source == "bound-visibility":
        options["session_visibility"] = SessionVisibilityContext(load_catalog=lambda: {CHAT.session_key: FLAG.entry})
    elif source.startswith("retained-"):
        if source == "retained-padded":
            session = replace(CHAT, session_id=" sample ")
        else:
            options = {"session_visibility": SessionVisibilityContext.from_catalog(catalog)}
        catalog.upsert_session(CHAT.session_key, {"sessionId": "next"})
        catalog.retain_transcript(CHAT.session_key, {**FLAG.entry, "sessionId": session.session_id},
                                  provenance_known=True)
    elif source == "short-agent-case":
        options["config"] = MemoryConfig(root, agent_id="Main")
        session = replace(CHAT, session_key="dm:sample")
        catalog.upsert_session(CHAT.session_key, FLAG.entry)
    elif source == "short-visibility":
        session = replace(CHAT, session_key="dm:sample")
        options = {"session_visibility": SessionVisibilityContext(load_catalog=lambda: {session.session_key: FLAG.entry})}
    else:
        record = search._record_search_recalls

        def revoke(*args, **kwargs):
            MemorySessionCatalog(catalog.path).upsert_session(CHAT.session_key, FLAG.entry)
            switched.append(True)
            return record(*args, **kwargs)

        monkeypatch.setattr(search, "_record_search_recalls", revoke)
    events = []
    with HostKit.open(root, now_ms=_now, on_event=events.append, dreaming=automatic,
                      dreaming_enabled=not automatic, **options) as kit:
        assert _search(kit, session)[0]["path"] == DAY
        assert bool(switched) == (source == "queued-update")
        assert kit.request_flush(session, transcript=[]) is None
    assert not events and not recall_store_path(root).exists()
    _assert_absent(tmp_path, "amberprobe", hash_query(QUERY))


def test_retained_privacy_wins_after_the_host_reads_both_catalog_entries(tmp_path, monkeypatch):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    peer = MemorySessionCatalog(catalog.path, clock_ms=_now)
    runner = HostSessionRunner.open(tmp_path / "workspace", catalog=catalog, session=CHAT, now_ms=_now)
    upsert = catalog.upsert_session
    revoked, called = [], []

    def compete(*args, **kwargs):
        if kwargs.get("_expected_host_entry") and not revoked:
            peer.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
            revoked.append(True)
        return upsert(*args, **kwargs)

    async def reply(turn):
        called.append(True)
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "postvetomarker"}],
                             "usage": {"input": 20, "output": 2}})
        return HostModelResult(TurnUsage(20, 2))

    monkeypatch.setattr(catalog, "upsert_session", compete)
    try:
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply))
    finally:
        runner.kit.close()
    assert revoked and not called and not outcome.ready
    state = peer.read_continuation(CHAT.session_id, session_key=CHAT.session_key)
    assert state["instanceEntry"]["incognito"] is True
    _assert_absent(tmp_path, "postvetomarker")


@pytest.mark.parametrize("source", ["node", "retained"])
def test_private_change_before_suppressed_turn_leaves_no_control_record(tmp_path, monkeypatch, source):
    from memory_remains.model_prompt import RuntimePromptInput

    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    peer = MemorySessionCatalog(catalog.path, clock_ms=_now)
    runner = HostSessionRunner.open(tmp_path / "workspace", catalog=catalog, session=CHAT, now_ms=_now)
    append = catalog.append_events
    revoked = []

    def compete(*args, **kwargs):
        if source == "node":
            peer.upsert_session(CHAT.session_key, FLAG.entry)
        else:
            peer.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
        revoked.append(True)
        return append(*args, **kwargs)

    async def reply(turn):
        pytest.fail("A private turn reached the model")

    monkeypatch.setattr(catalog, "append_events", compete)
    try:
        prompt = RuntimePromptInput(suppress_next_user_message_persistence=True)
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply, prompt_context=prompt))
    finally:
        runner.kit.close()
    assert revoked and not outcome.ready and not outcome.transcript_committed
    assert peer.read_transcript(CHAT.session_id, session_key=CHAT.session_key).events == ()


@pytest.mark.parametrize("key", ["dm:sample", CHAT.session_key])
def test_visibility_can_reject_an_ordinary_runner_before_workspace_creation(tmp_path, key):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    visibility = SessionVisibilityContext(load_catalog=lambda: {key: FLAG.entry})
    workspace = tmp_path / "workspace"
    with pytest.raises(ValueError, match="Incognito"):
        HostSessionRunner.open(workspace, catalog=catalog, session=CHAT, session_visibility=visibility)
    assert not workspace.exists()


@pytest.mark.parametrize("mode", ["prompt", "model"])
def test_external_visibility_revocation_prevents_later_messages(tmp_path, monkeypatch, mode):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    external = {}
    visibility = SessionVisibilityContext(load_catalog=lambda: external)
    runner = HostSessionRunner.open(tmp_path / "workspace", catalog=catalog, session=CHAT,
                                    now_ms=_now, session_visibility=visibility)
    original = runner.kit.before_turn
    called = []

    def prepare(*args, **kwargs):
        context = original(*args, **kwargs)
        if mode == "prompt":
            external[CHAT.session_key] = FLAG.entry
        return context

    async def reply(turn):
        called.append(True)
        external[CHAT.session_key] = FLAG.entry
        turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "postvetomarker"}],
                             "usage": {"input": 20, "output": 2}})
        return HostModelResult(TurnUsage(20, 2))

    monkeypatch.setattr(runner.kit, "before_turn", prepare)
    try:
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply))
    finally:
        runner.kit.close()
    assert not outcome.ready and bool(called) == (mode == "model")
    _assert_absent(tmp_path, "postvetomarker")
    if mode == "prompt":
        _assert_absent(tmp_path, "crystalmarker")


def test_model_snapshot_cannot_bypass_a_new_retained_veto(tmp_path, monkeypatch):
    from memory_remains.compaction_replay import ReplayModel
    from memory_remains.host import HistoryReplayContext, RuntimePromptInput

    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=_now)
    catalog.upsert_session(CHAT.session_key, CHAT.entry)
    peer = MemorySessionCatalog(catalog.path, clock_ms=_now)
    runner = HostSessionRunner.open(tmp_path / "workspace", catalog=catalog, session=CHAT, now_ms=_now)
    append = catalog.append_events
    revoked, called = [], []

    def compete(*args, **kwargs):
        if any(item.get("customType") == "model-snapshot" for item in args[1]):
            peer.retain_transcript(CHAT.session_key, FLAG.entry, provenance_known=True)
            revoked.append(True)
        return append(*args, **kwargs)

    async def reply(turn):
        called.append(True)
        return HostModelResult(TurnUsage(20, 2))

    monkeypatch.setattr(catalog, "append_events", compete)
    model = ReplayModel("fixture", "openai-responses", "fixture-model")
    try:
        prompt = RuntimePromptInput(history_replay=HistoryReplayContext(model))
        outcome = asyncio.run(runner.run_turn(MESSAGE, execute=reply, prompt_context=prompt))
    finally:
        runner.kit.close()
    assert revoked and not called and not outcome.ready
    events = peer.read_transcript(CHAT.session_id, session_key=CHAT.session_key).events
    assert all(row.get("customType") != "model-snapshot" for row in events)
