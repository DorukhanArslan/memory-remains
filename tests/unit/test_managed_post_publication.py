"""A new memory edit can race with bookkeeping for an already published index."""
import os
import threading

import pytest

from memory_remains.consolidation import forget
from memory_remains.index.sqlite_store import MemoryIndexSourceChangedError
from tests.unit.test_forget_current_index_plan import _owner, _seed
from tests.unit.test_managed_memory_watcher import _owner as _watching_owner, _texts, _wait


def _on_open(monkeypatch, target, ready, action):
    """Run once with the old descriptor open, before the real reader checks its name."""
    original = os.open
    fired = False

    def open_file(name, *args, **kwargs):
        nonlocal fired
        fd = original(name, *args, **kwargs)
        try:
            if name == target and not fired and ready():
                fired = True
                action()
        except BaseException:
            os.close(fd)
            raise
        return fd

    monkeypatch.setattr(os, "open", open_file)


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("scoped", [False, True])
def test_forget_during_postpublication_read_preserves_success_and_pending_work(
    tmp_path, monkeypatch, split, scoped,
):
    reader, ws, ledger, _, origins, catalog = _seed(tmp_path, split=split)
    store, workspace, _, _ = _owner(ws.root, reader.path, origins, catalog, managed=True)
    try:
        # Isolate the comparison. A detector event could independently mark the store dirty.
        store.memory_watcher.close()
        assert not store.status()["dirty"]
        before = reader.index_revision()

        def purge():
            committed = reader.read_published_index()
            assert committed["revision"] == before + 1
            assert len(committed["chunks"]) == len(committed["fts"]) == 7
            report = forget.forget_memory_entries(config=reader.config, agent_id="main", origins=ledger,
                session_ids=["forgotten"], store=reader, now_ms=1234)
            assert report.artifacts["indexChunks"] == report.artifacts["ftsRows"] == 5

        _on_open(monkeypatch, ws.root / "MEMORY.md", lambda: reader.index_revision() > before, purge)
        if scoped:
            assert store.reindex_sources(workspace, sources=("memory",), force_sources=True) == 3
        else:
            assert store.reindex(workspace, force=True) == 5
        assert store.lifecycle_snapshot()["operations"][-1]["state"] == "completed"
        pending = store.status()
        assert pending["dirty"] and "lastSyncError" not in pending
        assert reader.count_chunks() == 2
        assert [row.session_id for row in ledger.list_session_tombstones("main")] == ["forgotten"]
        assert not store.search("forgetmaple742", min_score=0)
        _wait(lambda: not store.lifecycle_snapshot()["memoryPublication"]["active"])
        assert not store.status()["dirty"]
        assert not reader.search("forgetmaple742", min_score=0)
        for term in ("keepcedar964", "keepbirch531", "keeppine853"):
            assert reader.search(term, min_score=0)
    finally:
        store.close()


def test_newer_watch_during_final_worker_comparison_keeps_both_publications(tmp_path, monkeypatch):
    root, _, store = _watching_owner(tmp_path, monkeypatch)
    target = root / "MEMORY.md"
    published, opened, release = threading.Event(), threading.Event(), threading.Event()
    original = store.reindex_sources

    def publish(*args, **kwargs):
        value = original(*args, **kwargs)
        published.set()
        return value

    def pause():
        opened.set()
        assert release.wait(5)

    monkeypatch.setattr(store, "reindex_sources", publish)
    _on_open(monkeypatch, target, published.is_set, pause)
    try:
        target.write_text("- First committed edit.\n")
        assert opened.wait(5)
        assert "First committed edit" in _texts(store)["MEMORY.md"]
        first = store.lifecycle_snapshot()["memoryPublication"]["watchReadyGeneration"]
        replacement = root / "next.tmp"
        replacement.write_text("- Second committed edit.\n")
        replacement.replace(target)
        versions = store.memory_watcher.capture_versions([target])
        _wait(lambda: store.lifecycle_snapshot()["memoryPublication"]["watchReadyGeneration"] > first)
        release.set()
        receipt = store.wait_for_memory_watches(versions, timeout=5)
        state = store.lifecycle_snapshot()["memoryPublication"]
        job = state["jobs"][0]
        assert job["state"] == receipt["status"] == "completed"
        assert job["publishedWatchGeneration"] < receipt["watchGeneration"]
        assert "Second committed edit" in _texts(store)["MEMORY.md"]
        assert not state["dirty"] and state["lastError"] is None
    finally:
        release.set()
        store.close()


@pytest.mark.parametrize("operation", ["full", "scoped", "search"])
def test_unstable_read_before_publication_or_in_search_still_fails(tmp_path, monkeypatch, operation):
    root, workspace, store = _watching_owner(tmp_path, monkeypatch)
    try:
        store.memory_watcher.close()
        previous = store.read_published_index()
        target = root / "MEMORY.md"
        replacement = root / "replacement.tmp"
        replacement.write_text("- Another generation.\n")
        _on_open(monkeypatch, target, lambda: True, lambda: replacement.replace(target))
        with pytest.raises(MemoryIndexSourceChangedError, match="during the file read"):
            if operation == "full":
                store.reindex(workspace, force=True)
            elif operation == "scoped":
                store.reindex_sources(workspace, sources=("memory",), force_sources=True)
            else:
                store.search("Initial", min_score=0)
        assert store.read_published_index() == previous
    finally:
        store.close()


def test_other_read_error_after_commit_still_propagates(tmp_path, monkeypatch):
    root, workspace, store = _watching_owner(tmp_path, monkeypatch)
    try:
        before = store.index_revision()

        def refuse():
            raise PermissionError("unreadable note")

        _on_open(monkeypatch, root / "MEMORY.md", lambda: store.index_revision() > before, refuse)
        with pytest.raises(PermissionError, match="unreadable note"):
            store.reindex(workspace, force=True)
        assert store.index_revision() == before + 1
    finally:
        store.close()
