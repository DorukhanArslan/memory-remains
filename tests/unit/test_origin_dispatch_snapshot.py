"""Keep caller inputs and the host-selected origins database stable within a single operation."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import sqlite3
from threading import Event, local
from types import SimpleNamespace

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.markers import OPENCLAW_PROMOTION_MARKER_PREFIX
from memory_remains.consolidation.origins import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    prune_memory_entry_origins,
    reserve_memory_entry_origins,
)
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import recall_store_path
from memory_remains.flags import FeatureFlags

NOW = 1_790_375_400_000
DAILY = "memory/2026-09-25.md"
NOTE = f"<!-- {OPENCLAW_PROMOTION_MARKER_PREFIX}prior -->\n- Original\n"


def _row(key="prior", agent="main"):
    return MemoryEntryOrigin(key, agent, "session-1", None, "owner", 1000)


def _fixed(path):
    return MemoryEntryOriginLedger(lambda _: path)


def _snapshot(ledger):
    return ledger.list("main"), ledger.list_session_tombstones("main"), ledger.index_revision("main")


@pytest.mark.parametrize("action", ["record", "session_ids", "entry_keys", "markers", "reserve"])
def test_host_wait_keeps_the_original_inputs(tmp_path, action):
    entered = Event()
    release = Event()
    primary = tmp_path / "primary.sqlite"
    alternate = tmp_path / "alternate.sqlite"
    location = primary

    def host(agent):
        dispatched = location
        entered.set()
        assert release.wait(15)
        return dispatched

    ledger = MemoryEntryOriginLedger(host)
    values = [_row()]
    ids = ["session-1"]
    keys = ["prior"]
    operation = SimpleNamespace(candidate_key="next", prior_entries=["- Original"])
    source = _fixed(primary)
    if action != "record":
        source.record("main", values)
        source.record_session_tombstones("main", ids, created_at=1000)
    with ThreadPoolExecutor(max_workers=1) as pool:
        if action == "record":
            future = pool.submit(ledger.record, "main", values)
        elif action == "markers":
            future = pool.submit(ledger.list_session_tombstones, "main", ids)
        elif action == "reserve":
            future = pool.submit(
                reserve_memory_entry_origins, ledger, agent_ids=["main"],
                previous_memory=NOTE, operations=[operation],
            )
        else:
            future = pool.submit(ledger.list, "main", **{action: ids if action == "session_ids" else keys})
        try:
            assert entered.wait(15)
            if action == "record":
                assert source.list("main") == [] and not primary.exists()
            values[0] = replace(_row(), session_id="changed")
            ids[0] = keys[0] = operation.candidate_key = "changed"
            operation.prior_entries.clear()
            location = alternate
        finally:
            release.set()
        observed = future.result(timeout=15)
    if action == "markers":
        assert [row.session_id for row in observed] == ["session-1"]
    elif action == "reserve":
        assert source.list("main") == [_row("next"), _row()]
        # Rollback is a later call and must revalidate the host mapping.
        with pytest.raises(RuntimeError, match="changed"):
            observed()
    else:
        assert observed == [_row()]
    assert not alternate.exists()


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("action", [
    "delete", "large-delete", "prune", "guard", "marker", "conditional",
    "recall", "forgotten", "forget", "preview",
])
def test_one_host_route_per_logical_operation(tmp_path, journal, action):
    primary = tmp_path / "primary.sqlite"
    alternate = tmp_path / "alternate.sqlite"
    source, foreign = _fixed(primary), _fixed(alternate)
    for i, path in enumerate((primary, alternate)):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA journal_mode={journal}")
        _fixed(path).record("main", [replace(_row(), observed_at=1000 + i), _row("kept")])
    if action == "forgotten":
        source.record_session_tombstones("main", ["session-1"], created_at=NOW)
    before = _snapshot(foreign)
    calls = []

    def host(agent):
        calls.append(agent)
        return primary if len(calls) == 1 else alternate

    ledger = MemoryEntryOriginLedger(host)
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / "MEMORY.md").write_text(NOTE)
    (root / DAILY).write_text("A synthetic fact.")
    config = MemoryConfig(root, store_path=tmp_path / "index", flags=FeatureFlags(vector_search=False))
    if action in {"delete", "large-delete"}:
        selected = ["prior"]
        if action == "large-delete":
            with closing(sqlite3.connect(":memory:")) as db:
                limit = db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
            selected.extend(f"missing-{i}" for i in range(limit + 1))
        assert ledger.delete("main", selected, ["session-1"]) == 1
    elif action == "prune":
        prune_memory_entry_origins(
            ledger, workspace_dir=root, agent_ids=["main"], entry_keys=["prior"], retained_entry_keys=set(),
        )
    elif action == "guard":
        with ledger.guard_session_publication(["main", "main"]):
            assert ledger.list("main") == source.list("main")
            ledger.record("main", [_row("new")])
        assert source.list("main", entry_keys=["new"]) == [_row("new")]
    elif action == "marker":
        assert ledger.record_session_tombstones("main", ["session-1"], created_at=NOW) == 1
    elif action == "conditional":
        assert ledger.record_session_tombstones_if_lineage_current(
            "main", ["session-1"], is_current=lambda rows: rows == source.list("main"), created_at=NOW,
        )
    elif action in {"recall", "forgotten"}:
        count = record_short_term_recalls(
            config=config, query="fact", now_ms=NOW, origins=ledger,
            results=[{"source": "memory", "path": DAILY, "snippet": "A synthetic fact.",
                      "score": 0.9, "startLine": 1, "endLine": 1,
                      "sessionOrigin": {"agentId": "main", "sessionId": "session-1"}}],
        )
        assert count == int(action == "recall")
        assert recall_store_path(root).exists() == (action == "recall")
    else:
        forget_memory_entries(
            config=config, origins=ledger, agent_id="main", session_ids=["session-1"],
            now_ms=NOW, dry_run=action == "preview",
        )
        assert ("Original" in (root / "MEMORY.md").read_text()) == (action == "preview")
    assert _snapshot(foreign) == before
    assert calls == ["main"]
    if action in {"delete", "large-delete", "prune"}:
        assert source.list("main") == [_row("kept")]
    if action in {"marker", "conditional", "forget"}:
        assert [m.session_id for m in source.list_session_tombstones("main")] == ["session-1"]
    if action == "forget":
        assert source.list("main") == []
    # A later, independent dispatch uses the host's current selection.
    assert ledger.list("main") == before[0]
    assert calls == ["main", "main"]


def test_route_is_isolated_from_peer_threads_and_released_after_failure(tmp_path):
    current = local()
    current.path = tmp_path / "primary"
    ledger = MemoryEntryOriginLedger(lambda _: current.path)

    def other_thread():
        current.path = tmp_path / "alternate"
        ledger.record("main", [_row("other")])

    with pytest.raises(ValueError, match="cancelled"):
        with ledger.guard_session_publication(["main"]):
            current.path = tmp_path / "alternate"
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(other_thread).result(timeout=15)
            ledger.record("main", [_row()])
            raise ValueError("cancelled")
    assert ledger.list("main") == [_row("other")]
    assert _fixed(tmp_path / "primary").list("main") == [_row()]


@pytest.mark.parametrize("action", ["delete", "guard", "forget"])
@pytest.mark.parametrize("change", ["replace", "remove", "symlink"])
@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
def test_cross_file_change_cannot_transfer_a_pending_selection(tmp_path, monkeypatch, action, change, journal):
    primary = tmp_path / "primary.sqlite"
    other = tmp_path / "other.sqlite"
    link = tmp_path / "alias.sqlite"
    retired = tmp_path / "old.sqlite"
    for i, path in enumerate((primary, other)):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA journal_mode={journal}")
        _fixed(path).record("main", [replace(_row(), observed_at=1000 + i)])
    link.symlink_to(primary)
    before = _snapshot(_fixed(other))
    ledger = MemoryEntryOriginLedger(lambda _: link if change == "symlink" else primary)
    root = tmp_path / "workspace"
    root.mkdir()
    note = root / "MEMORY.md"
    note.write_text(NOTE)
    original = ledger._read
    moved = False

    def swap():
        nonlocal moved
        moved = True
        if change == "symlink":
            link.unlink()
            link.symlink_to(other)
        else:
            primary.rename(retired)
            if change == "replace":
                other.rename(primary)

    def read_then_swap(*args, **kwargs):
        rows = original(*args, **kwargs)
        if not moved:
            swap()
        return rows

    monkeypatch.setattr(ledger, "_read", read_then_swap)

    def run():
        if action == "guard":
            with ledger.guard_session_publication(["main"]):
                swap()
                ledger.record("main", [_row("next")])
        elif action == "delete":
            ledger.delete("main", ["prior"])
        else:
            forget_memory_entries(
                config=MemoryConfig(root), agent_id="main", origins=ledger, session_ids=["session-1"],
                now_ms=NOW,
            )

    if change == "symlink":
        run()
    else:
        with pytest.raises(RuntimeError, match="origin.*changed"):
            run()
        assert note.read_text() == NOTE
        assert _fixed(retired).list("main") == [_row()]
    assert moved
    if change == "remove":
        assert not primary.exists()
    assert _snapshot(_fixed(primary if change == "replace" else other)) == before


@pytest.mark.parametrize("change", ["session", "agent", "remove", "replace", "provenance"])
def test_recall_checks_and_publishes_the_same_hit_across_host_callbacks(tmp_path, change):
    path = tmp_path / "origins.sqlite"
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / DAILY).write_text("Original note.")
    config = MemoryConfig(root)
    hit = {
        "source": "memory", "path": DAILY, "snippet": "Original note.",
        "score": 0.9, "startLine": 1, "endLine": 1,
        "sessionOrigin": {"agentId": "main", "sessionId": "forgotten", "sessionKey": "old"},
        "provenance": {"originClass": "untrusted", "sessionKind": "unknown", "observedAt": NOW},
    }
    if change != "provenance":
        _fixed(path).record_session_tombstones("main", ["forgotten"], created_at=NOW)
    calls = []

    def host(agent):
        calls.append(agent)
        if change == "session":
            hit["sessionOrigin"]["sessionId"] = "another"
        elif change == "agent":
            hit["sessionOrigin"]["agentId"] = "foreign"
        elif change == "remove":
            hit.pop("sessionOrigin", None)
        elif change == "replace":
            hit.update(snippet="Changed", sessionOrigin={"agentId": "main", "sessionId": "other"})
        else:
            hit["provenance"]["originClass"] = "owner"
            hit["sessionOrigin"]["sessionKey"] = "new"
        return path

    events = []
    count = record_short_term_recalls(
        config=config, origins=MemoryEntryOriginLedger(host), results=[hit], query="fact",
        now_ms=NOW, on_event=events.append,
    )
    if change == "provenance":
        assert count == 1
        [origin] = _fixed(path).list("main")
        assert (origin.origin_class, origin.session_key) == ("untrusted", "old")
    else:
        assert count == 0 and not events
        assert not recall_store_path(root).exists()
        assert _fixed(path).list("main") == []
    assert calls == ["main"]


def test_owned_marker_iterator_captures_selection_on_creation(tmp_path):
    from memory_remains.consolidation.origins import read_owned_session_tombstones

    path = tmp_path / "origins"
    _fixed(path).record_session_tombstones("main", ["forgotten"], created_at=NOW)
    ids = ["forgotten"]
    selected = read_owned_session_tombstones(path, "main", ids)
    ids[0] = "other"
    assert [m.session_id for m in selected] == ["forgotten"]


def test_callback_copy_cannot_reuse_a_released_route(tmp_path):
    from contextvars import copy_context

    location = tmp_path / "original"
    ledger = MemoryEntryOriginLedger(lambda _: location)
    with ledger.guard_session_publication(["main"]):
        pending = copy_context()
    location = tmp_path / "replacement"
    pending.run(ledger.record, "main", [_row()])
    assert _fixed(location).list("main") == [_row()]
    assert not (tmp_path / "original").exists()


@pytest.mark.parametrize("journal", ["DELETE", "WAL"])
@pytest.mark.parametrize("aliases", [False, True])
def test_two_oversized_filters_preserve_the_owner_and_intersection(tmp_path, journal, aliases):
    paths = [tmp_path / "primary", tmp_path / "alternate"]
    sid = "session\0tail"
    target = replace(_row("key\0tail"), session_id=sid)
    retained = [replace(target, entry_key="key"), replace(target, session_id="session")]
    for i, path in enumerate(paths):
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA journal_mode={journal}")
            limit = db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
        ledger = _fixed(path)
        ledger.record("main", [*retained, replace(target, observed_at=1000 + i)])
        for owner in (" Main ", "main."):
            ledger.record(owner, [replace(target, agent_id=owner)])
    foreign = _fixed(paths[1])
    before = [foreign.list(agent) for agent in ("main", " Main ", "main.")]
    choices = iter(paths)
    routed = MemoryEntryOriginLedger(lambda _: next(choices))
    missing = [f"missing-{i}" for i in range(limit + 1)]
    assert routed.delete(
        "main", [*missing, target.entry_key], [sid, *missing], include_owner_aliases=aliases,
    ) == (2 if aliases else 1)
    assert next(choices) == paths[1]
    assert [foreign.list(agent) for agent in ("main", " Main ", "main.")] == before
    source = _fixed(paths[0])
    assert set(source.list("main")) == set(retained)
    assert len(source.list(" Main ")) == int(not aliases)
    assert len(source.list("main.")) == 1


@pytest.mark.parametrize("change", ["symlink", "relative", "replacement", "missing"])
def test_owned_marker_iterator_keeps_its_dispatched_database(tmp_path, monkeypatch, change):
    from pathlib import Path

    from memory_remains.consolidation.origins import read_owned_session_tombstones

    first, second = tmp_path / "first", tmp_path / "second"
    for root, sid in ((first, "forgotten"), (second, "other")):
        _fixed(root / "ledger").record_session_tombstones("main", [sid], created_at=NOW)
    alias = tmp_path / "alias"
    alias.symlink_to(first, target_is_directory=True)
    monkeypatch.chdir(first)
    selected = Path("ledger") if change == "relative" else alias / "ledger"
    pending = read_owned_session_tombstones(selected, "main", ["forgotten"])
    monkeypatch.chdir(second)
    if change == "symlink":
        alias.unlink()
        alias.symlink_to(second, target_is_directory=True)
    if change in {"replacement", "missing"}:
        (first / "ledger").rename(tmp_path / "retired")
        if change == "replacement":
            (second / "ledger").rename(first / "ledger")
        with pytest.raises(RuntimeError, match="origin.*changed"):
            list(pending)
    else:
        assert [row.session_id for row in pending] == ["forgotten"]


@pytest.mark.parametrize("worker", ["copy", "to_thread", "task", "callback"])
@pytest.mark.parametrize("action", ["list", "record", "delete"])
def test_active_guard_is_not_inherited_by_another_execution_owner(tmp_path, worker, action):
    import asyncio
    from contextvars import copy_context
    from threading import get_ident

    parent = tmp_path / "parent"
    child = tmp_path / "child"
    prior = _row()
    second = replace(prior, observed_at=2000)
    _fixed(parent).record("main", [prior])
    _fixed(child).record("main", [second])
    calls = []

    async def run():
        thread, task = get_ident(), asyncio.current_task()

        def host(agent):
            owner = get_ident() == thread and asyncio.current_task() is task
            calls.append((agent, owner))
            return parent if owner else child

        ledger = MemoryEntryOriginLedger(host)

        def invoke():
            if action == "list":
                return ledger.list("main")
            if action == "record":
                return ledger.record("main", [_row("new")])
            return ledger.delete("main", ["prior"])

        async def spawned():
            return invoke()

        with ledger.guard_session_publication(["main"]):
            assert copy_context().run(ledger.list, "main") == [prior]
            if worker == "copy":
                with ThreadPoolExecutor(max_workers=1) as pool:
                    result = pool.submit(copy_context().run, invoke).result(timeout=15)
            elif worker == "to_thread":
                result = await asyncio.to_thread(invoke)
            elif worker == "task":
                result = await asyncio.create_task(spawned())
            else:
                loop = asyncio.get_running_loop()
                done = loop.create_future()

                def callback():
                    try:
                        done.set_result(invoke())
                    except Exception as error:
                        done.set_exception(error)

                loop.call_soon(callback)
                result = await asyncio.wait_for(done, timeout=15)
            assert ledger.list("main") == [prior]
        return result

    observed = asyncio.run(run())
    assert calls == [("main", True), ("main", False)]
    assert _fixed(parent).list("main") == [prior]
    if action == "list":
        assert observed == [second]
    elif action == "record":
        assert observed == [_row("new")]
        assert _fixed(child).list("main") == [_row("new"), second]
    else:
        assert observed == 1 and _fixed(child).list("main") == []


def test_worker_dispatch_survives_parent_scope_exit(tmp_path, monkeypatch):
    from contextvars import copy_context
    from threading import get_ident

    parent, child = tmp_path / "parent", tmp_path / "child"
    second = replace(_row(), observed_at=2000)
    _fixed(parent).record("main", [_row()])
    _fixed(child).record("main", [second])
    entered, release = Event(), Event()
    leader = get_ident()
    calls = []
    selected = []

    def host(agent):
        owner = get_ident() == leader
        calls.append((agent, owner))
        return parent if owner else child

    ledger = MemoryEntryOriginLedger(host)
    read = ledger._read

    def paused(*args, **kwargs):
        rows = read(*args, **kwargs)
        selected.extend(rows)
        entered.set()
        assert release.wait(15)
        return rows

    monkeypatch.setattr(ledger, "_read", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            with ledger.guard_session_publication(["main"]):
                pending = pool.submit(copy_context().run, ledger.delete, "main", ["prior"])
                assert entered.wait(15)
        finally:
            release.set()
        assert pending.result(timeout=15) == 1
    assert calls == [("main", True), ("main", False)]
    assert selected == [second]
    assert _fixed(parent).list("main") == [_row()]
    assert _fixed(child).list("main") == []


def test_forked_process_resolves_its_own_ledger_even_with_the_same_thread_id(tmp_path):
    import multiprocessing
    import os

    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("This platform does not support fork")
    parent = os.getpid()
    first, second = tmp_path / "first", tmp_path / "second"
    for path in (first, second):
        _fixed(path).record("main", [_row()])
    ledger = MemoryEntryOriginLedger(lambda _: first if os.getpid() == parent else second)

    def remove_in_child():
        assert ledger.delete("main", ["prior"]) == 1

    # No SQLite handle is open at fork. The child inherits the context only.
    with ledger.guard_session_publication(["main"]):
        process = multiprocessing.get_context("fork").Process(target=remove_in_child)
        process.start()
        process.join(15)
        if process.is_alive():
            process.kill()
            process.join(5)
            pytest.fail("Child could not settle its own database operation")
        assert process.exitcode == 0
    assert _fixed(first).list("main") == [_row()]
    assert _fixed(second).list("main") == []
