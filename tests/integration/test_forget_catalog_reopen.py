"""A retained catalog transcript must stay out of memory after Forget and restart."""

from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
import multiprocessing

import pytest

from memory_remains import HostKit, Memory
from memory_remains.consolidation import (
    MemoryEntryOriginLedger,
    SessionInstance,
    forget_memory_entries,
)
from memory_remains.host.managed_session import ManagedHostSession
from memory_remains.session_catalog import MemorySessionCatalog

NOW = 1797206400000
WORDS = {"target": "cedar913target", "anchor": "maple428anchor"}
SPLIT_WORDS = {**WORDS, "restricted": "birch672restricted"}
KEYS = {sid: f"agent:main:dm:{sid}" for sid in SPLIT_WORDS}
READERS = ["memory", "host-kit", "managed-on-write", "managed-on-search"]


def _open(workspace, catalog, mode, **options):
    if mode == "host-kit":
        kit = HostKit.open(workspace, session_catalog=catalog, **options)
        return kit, kit.memory
    if mode.startswith("managed-"):
        if mode == "managed-on-search":
            options["memory_publication"] = "on-search"
        owner = ManagedHostSession.open(workspace, catalog=catalog, **options)
        return owner, owner.kit.memory
    if mode == "ledger-filter":
        options["reindex"] = False
    memory = Memory.from_workspace(workspace, session_catalog=catalog, **options)
    return memory, memory


def _fts(memory, words):
    with closing(memory.store.connect()) as db:
        return {
            sid: db.execute(
                "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?", (word,)
            ).fetchone()[0]
            for sid, word in words.items()
        }


def _observe(memory, ledger, catalog, mode, stage, words):
    forgotten = stage != "before"
    assert [row.session_id for row in ledger.list_session_tombstones("main")] == (
        ["target"] if forgotten else []
    )
    assert memory.store.is_session_forgotten("target") == forgotten
    assert catalog.is_session_tombstoned("target") == (mode == "catalog-marker" and forgotten)

    # Capture the published index before search can trigger another refresh.
    before = _fts(memory, words)
    hits = {}
    for sid, word in words.items():
        snapshot = catalog.read_transcript(sid, session_key=KEYS[sid])
        assert any(word in event.get("message", {}).get("content", "") for event in snapshot.events)
        reply = memory.search(word, agent_session_key=KEYS["anchor"], min_score=0)
        assert not reply.get("disabled") and not reply.get("unavailable")
        hits[sid] = [r["path"] for r in reply["results"] if word in r["snippet"]]
    after = _fts(memory, words)
    assert before["anchor"] == after["anchor"] == 1
    if "restricted" in words:
        hidden = stage == "forced"
        assert before["restricted"] == after["restricted"] == int(not hidden)
        if stage != "deleted":
            assert hits["restricted"] == ([] if hidden else ["sessions/main/restricted.jsonl"])
    # A retained result can be pending publication until the first refresh.
    if stage != "deleted":
        assert hits["anchor"] == ["sessions/main/anchor.jsonl"]
    return before["target"], hits["target"], after["target"]


def _run(root, mode, first, split):
    workspace = root / "workspace"
    workspace.mkdir(exist_ok=True)
    catalog = MemorySessionCatalog(root / "catalog.sqlite")
    words = SPLIT_WORDS if split else WORDS
    if first:
        for sid, word in words.items():
            catalog.upsert_session(
                KEYS[sid], {"sessionId": sid, "chatType": "direct", "updatedAt": NOW}
            )
            catalog.append_message(
                sid,
                {"role": "user", "content": f"Remember {word}."},
                session_key=KEYS[sid],
                event_id=f"message-{sid}",
                now_ms=NOW,
            )

    separate = MemoryEntryOriginLedger(lambda _: root / "origins.sqlite") if split else None
    options = {"revision_fence": separate.revision_fence("main")} if separate else {}
    owner, memory = _open(workspace, catalog, mode, **options)
    with closing(owner):
        ledger = separate or MemoryEntryOriginLedger(lambda _: memory.config.resolved_store_path())
        if mode == "ledger-filter":
            memory.workspace.is_session_forgotten = lambda sid: bool(
                ledger.list_session_tombstones("main", [sid])
            )
            memory.store.reindex(memory.workspace)
        elif isinstance(owner, ManagedHostSession):
            owner.reindex()

        if first:
            initial = _observe(memory, ledger, catalog, mode, "before", words)
            instances = [
                SessionInstance(i.agent_id, i.session_id, i.session_key, NOW)
                for i in catalog.snapshot().instances
            ]
            report = forget_memory_entries(
                config=memory.config,
                agent_id="main",
                origins=ledger,
                session_ids=["target"],
                instances=instances,
                store=memory.store,
            )
            assert not report.refusals and report.session_ids == ["target"]
            assert report.session_resolutions[0]["sessionKey"] == KEYS["target"]
            if mode == "catalog-marker":
                catalog.tombstone_session("target", session_key=KEYS["target"])
            return initial, _observe(memory, ledger, catalog, mode, "deleted", words)

        fresh = _observe(memory, ledger, catalog, mode, "reopen", words)
        if split:
            # A late host filter must still exclude its own session. Returning
            # False for the forgotten target must never cancel the ledger marker.
            memory.workspace.is_session_forgotten = lambda sid: sid == "restricted"
        if isinstance(owner, ManagedHostSession):
            owner.reindex(force=True)
        else:
            memory.store.reindex(memory.workspace, force=True)
        return fresh, _observe(memory, ledger, catalog, mode, "forced", words)


def _check_restart(tmp_path, mode, *, split):
    def run_in_fresh_process(first):
        with ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            return pool.submit(_run, tmp_path, mode, first, split).result(timeout=60)

    before, deleted = run_in_fresh_process(True)
    assert before == (1, ["sessions/main/target.jsonl"], 1)
    assert deleted == (0, [], 0)
    reopened, rebuilt = run_in_fresh_process(False)
    assert (reopened, rebuilt) == (deleted, deleted)


@pytest.mark.parametrize("mode", [*READERS, "ledger-filter", "catalog-marker"])
def test_forgotten_catalog_session_stays_absent_after_reopen_and_rebuild(tmp_path, mode):
    _check_restart(tmp_path, mode, split=False)


@pytest.mark.parametrize("mode", READERS)
def test_separate_origins_and_late_host_filter_both_exclude_catalog_sessions(tmp_path, mode):
    _check_restart(tmp_path, mode, split=True)
