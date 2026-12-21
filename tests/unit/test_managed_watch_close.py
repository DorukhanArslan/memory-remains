"""Keep settled rename and deletion work across a concurrent managed shutdown."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest

from memory_remains.host import memory_watcher
from memory_remains.host.managed_index import ManagedSQLiteMemoryStore

from tests.unit.test_managed_memory_watcher import _owner, _wait


@pytest.mark.parametrize("polling", [False, True])
@pytest.mark.parametrize("phase,close_early", [
    ("queued", True),
    ("written", False),
    ("written", True),
    ("rolled-back", True),
])
def test_close_keeps_settled_deletion_behind_an_admitted_writer(
    tmp_path, monkeypatch, polling, phase, close_early,
):
    if polling:
        def use_stat():
            raise NotImplementedError

        monkeypatch.setattr(memory_watcher, "_Inotify", use_stat)

    root, workspace, store = _owner(tmp_path, monkeypatch)
    watcher = store.memory_watcher
    original = root / "memory" / "departing.md"
    moved = original.with_name("moved.md")
    entered, release = Event(), Event()
    hook = "_run_memory_publication" if phase == "queued" else "_on_index_publication_write"
    publish = getattr(store, hook)

    def hold_once(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert release.wait(15)
            if phase == "rolled-back":
                raise RuntimeError("Interrupted publication")
        return publish(*args, **kwargs)

    def state():
        return store.lifecycle_snapshot()["memoryPublication"]

    try:
        with closing(store.connect()) as db:
            assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        original.parent.mkdir(exist_ok=True)
        original.write_text("AutumnStar initial.", encoding="utf-8")
        store.wait_for_memory_watches(watcher.capture_versions([original]), timeout=5)
        monkeypatch.setattr(store, hook, hold_once)
        original.write_text("AutumnStar updated.", encoding="utf-8")
        assert entered.wait(5)

        original.rename(moved)
        watcher.wait_for_versions(watcher.capture_versions([original, moved]), timeout=5)
        moved.unlink()
        deleted = watcher.capture_versions([moved])
        watcher.wait_for_versions(deleted, timeout=5)
        latest = state()["watchReadyGeneration"]
        assert latest > state()["jobs"][-1]["watchGeneration"]
        initial = state()["jobCount"]
        joined = Event()
        wait_for_versions = watcher.wait_for_versions

        def join_delivery(*args, **kwargs):
            delivery = wait_for_versions(*args, **kwargs)
            joined.set()
            return delivery

        monkeypatch.setattr(watcher, "wait_for_versions", join_delivery)
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                waiter = pool.submit(store.wait_for_memory_watches, deleted, timeout=10)
                assert joined.wait(5)
                if close_early:
                    closing_owner = pool.submit(store.close)
                    _wait(lambda: store.lifecycle_snapshot()["closing"])
                    assert not closing_owner.done()
                    with pytest.raises(RuntimeError, match="closed"):
                        store.search("AutumnStar")
            finally:
                release.set()
            if close_early:
                closing_owner.result(timeout=5)
            receipt = waiter.result(timeout=5)
            store.close()
    finally:
        release.set()
        store.close()

    reopened = ManagedSQLiteMemoryStore(store.config, workspace, memory_publication="on-search")
    try:
        index = reopened.read_published_index()
        assert not reopened.search("AutumnStar")
        for table in ("chunks", "sources", "fts", "paths"):
            assert {row["path"] for row in index[table]} == {"MEMORY.md"}
        assert reopened.search("preference")[0].path == "MEMORY.md"
    finally:
        reopened.close()

    final = state()
    assert not final["watcher"]["alive"] and not final["active"]
    assert final["watchPublishedGeneration"] >= latest
    assert receipt["status"] == "completed"
    assert receipt["job"]["publishedWatchGeneration"] >= latest
    assert not final["dirty"] and final["lastError"] is None
    assert final["jobCount"] == initial + (0 if phase == "queued" else 1)
    if phase == "rolled-back":
        assert final["jobs"][-2]["state"] == "failed"


def test_close_keeps_a_settled_callback_reading_its_revision(tmp_path, monkeypatch):
    root, _, store = _owner(tmp_path, monkeypatch)
    watcher = store.memory_watcher
    revision = store.index_revision
    entered, release = Event(), Event()

    def hold_reader(*args, **kwargs):
        if watcher.owns_current_thread():
            entered.set()
            assert release.wait(10)
        return revision(*args, **kwargs)

    monkeypatch.setattr(store, "index_revision", hold_reader)
    try:
        (root / "MEMORY.md").unlink()
        assert entered.wait(5)
        with ThreadPoolExecutor(max_workers=1) as pool:
            shutdown = pool.submit(store.close)
            try:
                _wait(lambda: store.lifecycle_snapshot()["closing"])
                assert not shutdown.done()
            finally:
                release.set()
            shutdown.result(timeout=5)
        assert not store.read_published_index()["chunks"]
        status = store.lifecycle_snapshot()["memoryPublication"]
        assert status["watchPublishedGeneration"] >= status["watchReadyGeneration"] > 0
        assert not status["dirty"] and not status["active"] and not status["watcher"]["alive"]
    finally:
        release.set()
        store.close()
