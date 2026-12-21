"""Only a surfaced untrusted workspace read can taint later writes through recall."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostModelResult, HostSessionRunner, SessionState, TurnUsage
from memory_remains.host import kit as kit_module
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.supplements import StaticMemoryCorpusSupplement
from memory_remains.turn_tool_dispatch import TurnTool

NOW = 1_794_182_400_000
DAILY = "memory/2026-11-09.md"
FACT = "Chestnutquartz is the synthetic project preference."
QUERY = "chestnutquartz"
KEY = "agent:main:direct:source"


def _runner(tmp_path, **options):
    root = tmp_path / "workspace"
    config = MemoryConfig(root, citation_mode="off", search_min_score=0,
                          flags=FeatureFlags(vector_search=False, mmr=False, temporal_decay=False))
    network = TurnTool("external", lambda *_: {"content": [{"type": "text", "text": FACT}]}, "network")
    return HostSessionRunner.open(
        root, config=config, catalog=MemorySessionCatalog(tmp_path / "sessions.sqlite", clock_ms=lambda: NOW),
        session=SessionState.new(session_key=KEY, session_id="reader"), extra_tools=[network],
        now_ms=lambda: NOW, **options,
    )


async def _tool(turn, name, arguments, identifier):
    turn.record_message({"role": "assistant", "content": [{
        "type": "toolCall", "id": identifier, "name": name, "arguments": deepcopy(arguments),
    }]})
    return await turn.dispatch_async(identifier, name, arguments)


def _finish(turn):
    turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "Done."}],
                         "usage": {"input": 20, "output": 2}})
    return HostModelResult(TurnUsage(20, 2))


def _origin(runner, path):
    return runner.artifact_provenance.read(
        workspace_dir=runner.kit.memory.workspace.root, relative_path=path,
    ).origin_class


async def _write(turn, path, text, identifier):
    if path == DAILY:
        return await _tool(turn, "append_daily_note", {"text": text}, identifier)
    if path == "USER.md":
        return await _tool(turn, "upsert_user_directive", {"text": text}, identifier)
    return await _tool(turn, "add_memory_entry", {"section": "Facts", "text": text}, identifier)


async def _seed(runner, path, untrusted):
    async def save(turn):
        if untrusted:
            await _tool(turn, "external", {}, "external")
        await _write(turn, path, FACT, "save")
        return _finish(turn)

    outcome = await runner.run_turn("Save a fixture.", execute=save)
    assert outcome.ready, outcome.failures
    assert _origin(runner, path) == ("untrusted" if untrusted else "agent")


@pytest.mark.parametrize("tool", ["memory_get", "memory_search"])
@pytest.mark.parametrize("source", [DAILY, "MEMORY.md"])
@pytest.mark.parametrize("untrusted", [False, True])
@pytest.mark.parametrize("options", [{}, {"dreaming_enabled": True}, {"dreaming": True}],
                         ids=["off", "legacy", "automatic"])
def test_recalled_files_taint_only_the_reading_turn(tmp_path, tool, source, untrusted, options):
    runner = _runner(tmp_path, **options)
    destination = "MEMORY.md" if source == DAILY else DAILY

    async def scenario():
        await _seed(runner, source, untrusted)
        observed = []

        async def read_and_write(turn):
            observed.append(turn.trust.is_tainted())
            args = {"path": source} if tool == "memory_get" else {"query": QUERY, "corpus": "memory"}
            # Trust comes from the executed source, regardless of the requested metadata.
            args.update({"untrusted": not untrusted, "originClass": "agent" if untrusted else "untrusted"})
            result = await _tool(turn, tool, args, "read")
            observed.append(turn.trust.is_tainted())
            assert QUERY in json.dumps(result).lower()
            assert not {"untrusted", "resultContentSource", "turnTainted"} & result.keys()
            # A later miss cannot clear the retrieved evidence.
            await _tool(turn, "memory_get", {"path": "memory/absent.md"}, "miss")
            await _write(turn, destination, "The recalled fixture informed this choice.", "target")
            return _finish(turn)

        outcome = await runner.run_turn("Use the fixture and save the result.", execute=read_and_write)
        assert outcome.ready, outcome.failures
        assert _origin(runner, destination) == ("untrusted" if untrusted else "agent")
        assert observed == [False, untrusted]
        assert any(message.get("__openclaw", {}).get("turnTainted") is True
                   for message in outcome.messages if message.get("role") == "assistant") == untrusted

        async def clean(turn):
            assert not turn.trust.is_tainted()
            await _write(turn, "USER.md", "Use a clear local summary.", "clean")
            return _finish(turn)

        assert (await runner.run_turn("Set a separate preference.", execute=clean)).ready
        assert _origin(runner, "USER.md") == "agent"

    try:
        asyncio.run(scenario())
    finally:
        runner.kit.close()


@pytest.mark.parametrize("tool", ["memory_get", "memory_search"])
@pytest.mark.parametrize("corpus", ["wiki", "all"])
@pytest.mark.parametrize("surface_file", [False, True])
def test_supplement_cannot_supply_a_primary_trust_signal(tmp_path, monkeypatch, tool, corpus, surface_file):
    runner = _runner(tmp_path)
    path = DAILY if surface_file else "memory/missing.md"
    query = QUERY if surface_file else "independentfixture"
    supplement = StaticMemoryCorpusSupplement([{
        "path": path, "snippet": f"Wiki {query}", "content": f"Wiki {query}", "corpus": "wiki",
        "source": "memory", "score": 10, "provenance": {"originClass": "untrusted"},
    }])
    attribute = "execute_memory_get_tool" if tool == "memory_get" else "create_memory_search_tool"
    create = getattr(kit_module, attribute)
    monkeypatch.setattr(kit_module, attribute, lambda *a, **kw: create(*a, supplements=[supplement], **kw))

    async def scenario():
        await _seed(runner, DAILY, True)
        args = {"path": path} if tool == "memory_get" else {"query": query, "maxResults": 3}

        async def recall(turn):
            await _tool(turn, tool, dict(args, corpus=corpus), "read")
            await _write(turn, "MEMORY.md", "The example informs this rule.", "write")
            return _finish(turn)

        outcome = await runner.run_turn("Read and explain.", execute=recall)
        assert outcome.ready, outcome.failures
        result = outcome.tools[0]["result"]
        assert query in json.dumps(result).lower()
        assert _origin(runner, "MEMORY.md") == (
            "untrusted" if surface_file and corpus == "all" else "agent"
        )

    try:
        asyncio.run(scenario())
    finally:
        runner.kit.close()


def _bound_tools(runner):
    from memory_remains.turn_trust import TurnTrust

    trust = TurnTrust("manual")
    root = runner.kit.memory.workspace.root
    observer = trust.write_observer(store=runner.artifact_provenance, mutation_root=root, workspace_dir=root)
    session = SessionState.new(session_key=KEY, session_id="reader")
    return trust, runner.kit.dispatcher(session, write_provenance=observer)


def _register(runner, relative, *, origin="untrusted"):
    root = runner.kit.memory.workspace.root
    entry = root / relative
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(FACT, encoding="utf-8")
    runner.artifact_provenance.record_write(
        workspace_dir=root, relative_path=relative, content_before="", content_after=FACT,
        origin_class=origin, observed_at=NOW,
    )
    return entry


@pytest.mark.parametrize("corpus", ["memory", "all"])
@pytest.mark.parametrize("target", ["quarantine", "ordinary"])
def test_read_uses_admitted_file_when_its_parent_alias_changes(tmp_path, monkeypatch, corpus, target):
    from memory_remains import memory_read

    runner = _runner(tmp_path)
    try:
        original = _register(runner, "memory/quarantine/note.md")
        ordinary = _register(runner, "memory/ordinary/note.md", origin="agent")
        trust, dispatch = _bound_tools(runner)
        root = runner.kit.memory.workspace.root
        alias, replacement = root / "memory/link", root / "replacement"
        before, after = (original, ordinary) if target == "quarantine" else (ordinary, original)
        alias.symlink_to(before.parent, target_is_directory=True)
        replacement.symlink_to(after.parent, target_is_directory=True)
        read = memory_read._read_all

        def move(descriptor):
            data = read(descriptor)
            replacement.replace(alias)
            return data

        monkeypatch.setattr(memory_read, "_read_all", move)
        result = dispatch("memory_get", {"path": "memory/link/note.md", "corpus": corpus})
        assert result["status"] == "ok" and result["text"] == FACT
        assert alias.resolve() == after.parent
        assert trust.is_tainted() == (target == "quarantine")
    finally:
        runner.kit.close()


@pytest.mark.parametrize("corpus", ["memory", "all"])
@pytest.mark.parametrize("source", [DAILY, "MEMORY.md"])
@pytest.mark.parametrize("case", ["missing", "read-failed", "external-edit", "unchanged"])
def test_file_recall_requires_a_successful_read_and_keeps_quarantine(tmp_path, monkeypatch, corpus, case, source):
    runner = _runner(tmp_path)
    try:
        path = _register(runner, source)
        trust, dispatch = _bound_tools(runner)
        if case == "missing":
            path.rename(path.with_suffix(".hidden"))
        elif case == "read-failed":
            def unavailable(**_):
                raise OSError("provenance offline")

            monkeypatch.setattr(runner.artifact_provenance, "read", unavailable)
        elif case == "external-edit":
            path.write_text(FACT + " Updated.", encoding="utf-8")
        result = dispatch("memory_get", {"path": source, "corpus": corpus})
        if case in {"missing", "read-failed"}:
            assert not result.get("text") and not trust.is_tainted()
            assert result.get("status") in {"not_found", "error"}
        else:
            assert result["status"] == "ok" and FACT in result["text"]
            assert trust.is_tainted()
    finally:
        runner.kit.close()


def test_session_result_does_not_supply_file_trust(tmp_path, monkeypatch):
    runner = _runner(tmp_path)
    try:
        catalog = runner.catalog
        catalog.upsert_session(KEY, {"sessionId": "reader", "chatType": "direct"})
        catalog.append_message("reader", {"role": "user", "content": FACT}, session_key=KEY, event_id="seed")
        store = runner.kit.memory.store
        store.reindex(runner.kit.memory.workspace)
        search = store.search

        def session_hits(*args, **options):
            return [{**hit.to_payload(), "provenance": {"originClass": "untrusted"}}
                    for hit in search(*args, **options)]

        monkeypatch.setattr(store, "search", session_hits)
        trust, dispatch = _bound_tools(runner)
        result = dispatch("memory_search", {"query": QUERY, "corpus": "sessions"})
        hit, = result["results"]
        assert hit["source"] == "sessions" and hit["provenance"]["originClass"] == "untrusted"
        assert not trust.is_tainted()
    finally:
        runner.kit.close()


def test_only_surfaced_memory_rows_can_taint_the_next_write(tmp_path, monkeypatch):
    runner = _runner(tmp_path)
    try:
        root = runner.kit.memory.workspace.root
        primary = _register(runner, DAILY)
        (root / "MEMORY.md").write_text(FACT, encoding="utf-8")
        store = runner.kit.memory.store
        store.reindex(runner.kit.memory.workspace)
        search = store.search

        def mixed(*args, **options):
            options["max_results"] = 2
            hits = search(*args, **options)
            assert len(hits) == 2
            return sorted(hits, key=lambda hit: hit.path == primary.relative_to(root).as_posix())

        monkeypatch.setattr(store, "search", mixed)
        trust, dispatch = _bound_tools(runner)
        limited = dispatch("memory_search", {"query": QUERY, "corpus": "memory", "maxResults": 1})
        assert [hit["path"] for hit in limited["results"]] == ["MEMORY.md"]
        assert not trust.is_tainted()
        full = dispatch("memory_search", {"query": QUERY, "corpus": "memory", "maxResults": 2})
        assert {hit["path"] for hit in full["results"]} == {"MEMORY.md", DAILY}
        assert trust.is_tainted()
        assert dispatch("upsert_user_directive", {"text": "Use the new rule."})["status"] == "ok"
        assert _origin(runner, "USER.md") == "untrusted"
    finally:
        runner.kit.close()


def test_primary_read_failing_after_file_access_does_not_taint_a_wiki_fallback(tmp_path, monkeypatch):
    from importlib import import_module

    runner = _runner(tmp_path)
    try:
        _register(runner, DAILY)
        wiki = StaticMemoryCorpusSupplement([{"path": DAILY, "corpus": "wiki", "content": "A separate result."}])
        execute = kit_module.execute_memory_get_tool
        monkeypatch.setattr(kit_module, "execute_memory_get_tool", lambda *a, **kw: execute(*a, supplements=[wiki], **kw))

        def fail(*args, **kwargs):
            raise OSError("excerpt unavailable")

        monkeypatch.setattr(import_module("memory_remains.tools.memory_get"), "_memory_get_text", fail)
        trust, dispatch = _bound_tools(runner)
        result = dispatch("memory_get", {"path": DAILY, "corpus": "all"})
        assert result.get("text") == "A separate result."
        assert not trust.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("corpus", ["memory", "all"])
@pytest.mark.parametrize("failure", ["file-in-place-of-ledger-directory", "permission"])
def test_read_failure_hides_internal_provenance_details(tmp_path, monkeypatch, corpus, failure):
    runner = _runner(tmp_path)
    try:
        _register(runner, DAILY)
        trust, dispatch = _bound_tools(runner)
        internal = tmp_path / "PrivateLedgerOwner"
        if failure == "file-in-place-of-ledger-directory":
            internal.write_text("Synthetic file.", encoding="utf-8")
            monkeypatch.setattr(runner.artifact_provenance, "path", internal / "ledger.sqlite")
        else:
            def refused(**_):
                raise PermissionError(f"Internal ledger {internal} is offline")

            monkeypatch.setattr(runner.artifact_provenance, "read", refused)

        result = dispatch("memory_get", {"path": DAILY, "corpus": corpus})
        assert internal.name not in json.dumps(result) and FACT not in json.dumps(result)
        assert result == {
            "path": DAILY, "text": "", "status": "error", "code": "MEMORY_READ_FAILED",
            "error": "Memory file trust could not be verified.",
        }
        assert not trust.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("corpus", ["memory", "all"])
def test_search_failure_hides_private_observer_details(tmp_path, monkeypatch, corpus):
    from memory_remains.turn_trust import TurnTrust

    runner = _runner(tmp_path)
    try:
        _register(runner, DAILY)
        runner.kit.memory.store.reindex(runner.kit.memory.workspace)

        def denied(_trust):
            raise PermissionError("PrivateLedgerOwner observer unavailable")

        with monkeypatch.context() as patch:
            patch.setattr(TurnTrust, "_observe_untrusted_recall", denied, raising=False)
            trust, dispatch = _bound_tools(runner)
            result = dispatch("memory_search", {"query": QUERY, "corpus": corpus})
        assert "PrivateLedgerOwner" not in json.dumps(result) and FACT not in json.dumps(result)
        assert result.get("unavailable") and not result["results"]
        assert result["error"] == "Memory file trust could not be verified."
        assert not trust.is_tainted()
        retry, dispatch = _bound_tools(runner)
        assert dispatch("memory_search", {"query": QUERY, "corpus": corpus})["results"]
        assert retry.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("tool", ["memory_get", "memory_search"])
@pytest.mark.parametrize("corpus", ["memory", "all"])
@pytest.mark.parametrize("payload", ["{", "{}", "null", None], ids=["truncated", "incomplete", "null", "absent"])
def test_turn_recall_distinguishes_unreadable_and_missing_records(tmp_path, tool, corpus, payload):
    import sqlite3

    runner = _runner(tmp_path)
    try:
        _register(runner, DAILY)
        ledger = runner.artifact_provenance
        root = runner.kit.memory.workspace.root
        with sqlite3.connect(ledger.path) as db:
            saved, = db.execute("SELECT value FROM memory_artifact_provenance").fetchone()
            if payload is None:
                db.execute("DELETE FROM memory_artifact_provenance")
            else:
                db.execute("UPDATE memory_artifact_provenance SET value = ?", (payload,))
        # Existing public readers and the ordinary index still treat such rows as absent.
        assert ledger.read(workspace_dir=root, relative_path=DAILY) is None
        runner.kit.memory.store.reindex(runner.kit.memory.workspace)
        args = {"path": DAILY} if tool == "memory_get" else {"query": QUERY}
        trust, dispatch = _bound_tools(runner)
        result = dispatch(tool, {**args, "corpus": corpus})
        assert not trust.is_tainted()
        if payload is None:
            assert FACT in json.dumps(result)
            return

        assert FACT not in json.dumps(result)
        assert result["error"] == "Memory file trust could not be verified."
        with sqlite3.connect(ledger.path) as db:
            assert db.execute("SELECT value FROM memory_artifact_provenance").fetchall() == [(payload,)]
            db.execute("UPDATE memory_artifact_provenance SET value = ?", (saved,))
        # A repaired ledger must take effect even when the index is unchanged.
        assert FACT in json.dumps(dispatch(tool, {**args, "corpus": corpus}))
        assert trust.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("first", [DAILY, "MEMORY.md"])
def test_search_checks_every_returned_file_before_applying_turn_state(tmp_path, monkeypatch, first):
    import sqlite3

    runner = _runner(tmp_path)
    try:
        for path in (DAILY, "MEMORY.md"):
            _register(runner, path)
        store = runner.kit.memory.store
        store.reindex(runner.kit.memory.workspace)
        with sqlite3.connect(runner.artifact_provenance.path) as db:
            changed = db.execute(
                "UPDATE memory_artifact_provenance SET value = ? "
                "WHERE json_extract(value, '$.relativePath') = ?", ("{}", DAILY),
            )
            assert changed.rowcount == 1
        search = store.search

        def ordered(*args, **options):
            hits = search(*args, **options)
            assert {hit.path for hit in hits} == {DAILY, "MEMORY.md"}
            return sorted(hits, key=lambda hit: hit.path != first)

        monkeypatch.setattr(store, "search", ordered)
        trust, dispatch = _bound_tools(runner)
        result = dispatch("memory_search", {"query": QUERY, "maxResults": 2})
        assert result["unavailable"] and not result["results"]
        assert result["error"] == "Memory file trust could not be verified."
        assert not trust.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("tool", ["memory_get", "memory_search"])
@pytest.mark.parametrize("corpus", ["memory", "all"])
@pytest.mark.parametrize(
    "field,value,valid",
    [
        ("version", True, False),
        ("version", 1.0, True),
        ("fileHash", "b" * 64 + "\n", False),
        ("observedAt", 2**53, False),
        ("observedAt", -(2**53), False),
        ("observedAt", 2**53 - 1, True),
        ("observedAt", -(2**53 - 1), True),
        ("observedAt", 1.0, True),
        ("observedAt", -0.0, True),
        ("observedAt", -12.0, True),
        ("extra", float("nan"), False),
        ("extra", float("inf"), False),
        ("extra", float("-inf"), False),
        ("observedAt", 1.5, False),
        ("observedAt", False, False),
    ],
)
def test_file_recall_validates_reference_metadata_numbers_and_hash(
    tmp_path, tool, corpus, field, value, valid,
):
    import sqlite3

    runner = _runner(tmp_path)
    try:
        _register(runner, DAILY, origin="agent")
        runner.kit.memory.store.reindex(runner.kit.memory.workspace)
        with sqlite3.connect(runner.artifact_provenance.path) as db:
            payload = json.loads(db.execute("SELECT value FROM memory_artifact_provenance").fetchone()[0])
            payload[field] = value
            db.execute("UPDATE memory_artifact_provenance SET value = ?", (json.dumps(payload),))
        trust, dispatch = _bound_tools(runner)
        args = {"path": DAILY} if tool == "memory_get" else {"query": QUERY}
        result = dispatch(tool, {**args, "corpus": corpus})
        assert (FACT in json.dumps(result)) is valid
        if not valid:
            assert result["error"] == "Memory file trust could not be verified."
        assert not trust.is_tainted()
    finally:
        runner.kit.close()


@pytest.mark.parametrize("tool", ["memory_get", "memory_search"])
@pytest.mark.parametrize("interrupt", ["cancel", "expire", "overdue", "complete"])
def test_combined_read_includes_record_lookup_in_absolute_budget(tmp_path, monkeypatch, tool, interrupt):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    import threading

    from memory_remains.cancellation import CancellationSignal
    from memory_remains.tools.deadline import MemoryToolDeadlineContext

    runner = _runner(tmp_path)
    parent = CancellationSignal()
    reason = RuntimeError("Stop combined read")
    now = [0]
    timers = []
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def schedule(delay, callback):
        item = [delay, callback, True]
        timers.append(item)

        def cancel():
            item[2] = False

        return cancel

    execution = MemoryToolDeadlineContext(signal=parent, clock=lambda: now[0], schedule=schedule)
    try:
        _register(runner, DAILY)
        runner.kit.memory.store.reindex(runner.kit.memory.workspace)
        read = runner.artifact_provenance.read

        def slow(**kwargs):
            started.set()
            try:
                assert release.wait(5)
                return read(**kwargs)
            finally:
                finished.set()

        monkeypatch.setattr(runner.artifact_provenance, "read", slow)
        if tool == "memory_get":
            get = kit_module.execute_memory_get_tool
            monkeypatch.setattr(kit_module, "execute_memory_get_tool",
                                lambda *a, **kw: get(*a, execution=execution, **kw))
            args = {"path": DAILY}
        else:
            create = kit_module.create_memory_search_tool

            def search(*a, context, **kw):
                return create(*a, context=replace(context, execution=execution), **kw)

            monkeypatch.setattr(kit_module, "create_memory_search_tool", search)
            args = {"query": QUERY}
        trust, dispatch = _bound_tools(runner)
        with ThreadPoolExecutor(max_workers=1) as pool:
            work = pool.submit(dispatch, tool, {**args, "corpus": "all"})
            try:
                assert started.wait(5)
                if interrupt == "cancel":
                    parent.abort(reason)
                    assert work.result(timeout=2) == kit_module.to_tool_error(reason, tool=tool)
                else:
                    if interrupt in ("expire", "overdue"):
                        now[0] = 30_001
                    if interrupt == "expire":
                        for delay, callback, active in list(timers):
                            if active and delay <= now[0]:
                                callback()
                    else:
                        release.set()
                    result = work.result(timeout=2)
                    assert (FACT in json.dumps(result)) is (interrupt == "complete")
            finally:
                release.set()
                assert finished.wait(5)
        assert trust.is_tainted() is (interrupt == "complete")
    finally:
        release.set()
        runner.kit.close()


@pytest.mark.parametrize("origin", ["agent", "untrusted"])
def test_completed_file_classification_survives_a_slow_wiki(tmp_path, monkeypatch, origin):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from importlib import import_module
    import threading

    from memory_remains.tools.deadline import MemoryToolDeadlineContext

    runner = _runner(tmp_path)
    ready, started, release = threading.Event(), threading.Event(), threading.Event()
    timers = []

    def schedule(_delay, callback):
        active = threading.Event()
        active.set()
        timers.append((active, callback))
        return active.clear

    class Wiki:
        def search(self, **options):
            started.set()
            assert release.wait(5)
            return []

    try:
        _register(runner, DAILY, origin=origin)
        runner.kit.memory.store.reindex(runner.kit.memory.workspace)
        execution = MemoryToolDeadlineContext(schedule=schedule)
        create = kit_module.create_memory_search_tool
        search = import_module("memory_remains.tools.memory_search")
        settle = search._settle_memory_attempt

        def bind(*args, context, **kwargs):
            return create(*args, context=replace(context, execution=execution), supplements=[Wiki()], **kwargs)

        def settled(*args, **kwargs):
            result = settle(*args, **kwargs)
            ready.set()
            return result

        monkeypatch.setattr(kit_module, "create_memory_search_tool", bind)
        monkeypatch.setattr(search, "_settle_memory_attempt", settled)
        trust, dispatch = _bound_tools(runner)
        with ThreadPoolExecutor(max_workers=1) as pool:
            work = pool.submit(dispatch, "memory_search", {"query": QUERY, "corpus": "all"})
            try:
                assert started.wait(3) and ready.wait(3)
                assert not trust.is_tainted()
                for active, callback in list(timers):
                    if active.is_set():
                        callback()
                result = work.result(timeout=2)
                assert FACT in json.dumps(result)
                assert trust.is_tainted() is (origin == "untrusted")
            finally:
                release.set()
    finally:
        release.set()
        runner.kit.close()
