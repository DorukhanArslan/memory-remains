"""External index grants use the same publication and retained watch receipts as built-ins."""

from contextlib import closing
from dataclasses import replace
import os

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import memory_watcher
from memory_remains.host.managed_index import ManagedSQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace
from tests.unit.test_managed_memory_watcher import _fast_watch, _texts


@pytest.fixture(params=["platform", "stat"])
def backend(request, monkeypatch):
    if request.param == "stat":
        def unavailable():
            raise NotImplementedError("Use stat reconciliation")

        monkeypatch.setattr(memory_watcher, "_Inotify", unavailable)


def _watch(root, grants):
    watcher = memory_watcher.MemoryFileWatcher(
        root, index_extra_paths=MemoryConfig(root, index_extra_paths=grants).index_extra_paths,
        on_dirty=lambda: None, on_change=lambda: None,
        debounce_ms=15, poll_interval_ms=10, settle_ms=20,
    )
    watcher.start()
    return closing(watcher)


def _delivered(watcher, target):
    versions = watcher.capture_versions([target])
    result = watcher.wait_for_versions(versions, timeout=5)
    event, = result["deliveries"]
    assert event["path"] == str(target)
    assert event["version"] == versions[0]["version"]
    return event


def test_missing_external_root_can_be_created_retired_and_recreated(tmp_path, backend):
    root = tmp_path / "workspace"
    root.mkdir()
    shared = tmp_path / "new" / "shared"
    target = shared / "notes" / "a.md"
    with _watch(root, [{"path": "../new/shared", "pattern": "notes/*.md"}]) as watcher:
        target.parent.mkdir(parents=True)
        target.write_text("First")
        first = _delivered(watcher, target)
        assert first["exists"]
        shared.rename(tmp_path / "retired")
        deleted = _delivered(watcher, target)
        assert not deleted["exists"] and deleted["previousVersion"] == first["version"]
        target.parent.mkdir(parents=True)
        target.write_text("Second")
        assert _delivered(watcher, target)["generation"] > deleted["generation"]


def test_external_witnesses_are_scoped_to_selected_regular_markdown(tmp_path, backend):
    root = tmp_path / "workspace"
    root.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    target = shared / "include.md"
    other = shared / "unrelated.md"
    ignored = shared / ".git" / "include.md"
    link = shared / "link" / "include.md"
    outside = tmp_path / "outside"
    outside.mkdir()
    with _watch(root, [{"path": shared, "pattern": "**/include.md"}]) as watcher:
        other.write_text("Private")
        ignored.parent.mkdir()
        ignored.write_text("Excluded")
        link.parent.symlink_to(outside, target_is_directory=True)
        (outside / "include.md").write_text("Outside")
        target.hardlink_to(other)
        for path in (target, other, ignored, link, outside / "include.md", "../shared/include.md"):
            with pytest.raises(ValueError):
                watcher.capture_versions([path])
        target.unlink()
        target.write_text("Authorized")
        _delivered(watcher, target)
        assert {row["path"] for row in watcher.snapshot()["deliveries"]} == {str(target)}
        with pytest.raises(ValueError):
            watcher.wait_for_versions([{"path": str(other), "version": None, "exists": False}], timeout=0)


def test_symlinked_ancestor_must_be_replaced_before_watch_admission(tmp_path, backend):
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    source = outside / "shared" / "fact.md"
    source.parent.mkdir(parents=True)
    source.write_text("Outside")
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    target = alias / "shared" / "fact.md"
    with _watch(root, [target]) as watcher:
        with pytest.raises(ValueError):
            watcher.capture_versions([target])
        alias.unlink()
        target.parent.mkdir(parents=True)
        staging = tmp_path / "staging"
        staging.write_text("Real")
        staging.replace(target)
        assert _delivered(watcher, target)["previousVersion"] is None


def test_replacing_an_ancestor_of_an_explicit_file_moves_the_watch(tmp_path, backend):
    root = tmp_path / "workspace"
    root.mkdir()
    tree = tmp_path / "shared" / "branch"
    target = tree / "deep" / "fact.md"
    target.parent.mkdir(parents=True)
    target.write_text("Initial")
    with _watch(root, [target]) as watcher:
        tree.rename(tmp_path / "retired")
        assert not _delivered(watcher, target)["exists"]
        target.parent.mkdir(parents=True)
        target.write_text("Replacement")
        assert _delivered(watcher, target)["exists"]


def test_reconciliation_notices_a_hard_link_changed_in_an_unwatched_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_watcher, "_EXTRA_RECONCILE_SECONDS", 0.03)
    root = tmp_path / "workspace"
    root.mkdir()
    target = tmp_path / "external.md"
    target.write_text("Previously admitted")
    alias = tmp_path / "unwatched" / "alias.txt"
    alias.parent.mkdir()
    with _watch(root, [target]) as watcher:
        alias.hardlink_to(target)
        missing = [{"path": str(target), "version": None, "exists": False}]
        watcher.wait_for_versions(missing, timeout=5)
        alias.unlink()
        assert _delivered(watcher, target)["exists"]


def test_managed_watch_refreshes_selected_extra_paths_without_a_search(tmp_path, monkeypatch, backend):
    _fast_watch(monkeypatch)
    root = tmp_path / "workspace"
    root.mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    extra = shared / "allowed.md"
    explicit = root / "host" / "explicit.md"
    explicit.parent.mkdir()
    config = MemoryConfig(
        root, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False),
        index_extra_paths=[{"path": shared, "pattern": "allowed*.md"}, explicit],
    )
    workspace = MemoryWorkspace(root, index_sources=("memory",))
    with closing(ManagedSQLiteMemoryStore(config, workspace, memory_publication="on-search")) as store:
        store.reindex(workspace)
        watcher = store.memory_watcher
        (shared / "unselected.md").write_text("Not selected")
        for target in (extra, explicit):
            key = os.path.relpath(target, root).replace(os.sep, "/")
            for body in ("First observed text", "Atomic replacement", None):
                if body is None:
                    target.unlink()
                else:
                    staged = tmp_path / "stage.tmp"
                    staged.write_text(body)
                    staged.replace(target)
                versions = watcher.capture_versions([target])
                result = store.wait_for_memory_watches(versions, timeout=5)
                assert result["status"] == "completed"
                if body is None:
                    assert key not in _texts(store)
                else:
                    assert body in _texts(store)[key]
        assert not _texts(store)
        assert not any(op["name"] == "search" for op in store.lifecycle_snapshot()["operations"])


def test_changing_watch_grants_requires_a_fresh_owner_and_rebuild(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = tmp_path / "external.md"
    target.write_text("A cobalt source with an explicit indexing grant.")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite",
                          flags=FeatureFlags(vector_search=False), index_extra_paths=[target])
    revoked = replace(config, index_extra_paths=())
    workspace = MemoryWorkspace(root, index_sources=("memory",))
    with closing(ManagedSQLiteMemoryStore(config, workspace, memory_publication="on-search")) as store:
        store.reindex(workspace)
        assert store.search("cobalt")
        store.config = revoked
        with pytest.raises(ValueError, match="bound workspace"):
            store.search("cobalt")
        with pytest.raises(ValueError, match="bound workspace"):
            store.reindex(workspace)

    workspace = MemoryWorkspace(root, index_sources=("memory",))
    with closing(ManagedSQLiteMemoryStore(revoked, workspace, memory_publication="on-search")) as store:
        assert store.search("cobalt") == []
        with pytest.raises(ValueError):
            store.memory_watcher.capture_versions([target])
        store.reindex(workspace, force=True)
        assert not _texts(store)


@pytest.mark.parametrize("sources", [(), ("sessions",)])
def test_disabling_memory_disables_extra_file_watches(tmp_path, sources):
    target = tmp_path / "extra.md"
    target.write_text("Never indexed")
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False), index_extra_paths=[target])
    workspace = MemoryWorkspace(tmp_path, index_sources=sources)
    with closing(ManagedSQLiteMemoryStore(config, workspace, memory_publication="on-search")) as store:
        assert store.memory_watcher is None
        assert store.reindex(workspace) == 0
        assert store.status()["sourceCounts"] == [{"source": name, "chunks": 0} for name in sources]
