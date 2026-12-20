"""Only admitted catalog sessions can reach a new publication."""

from dataclasses import replace
from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation import MemoryEntryOriginLedger, forget_memory_entries
from memory_remains.consolidation.origins import MemoryIndexRevisionConflictError
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.workspace import MemoryWorkspace


def _catalog_workspace(root):
    catalog = MemorySessionCatalog(root / "catalog.sqlite")
    for sid in ("target", "anchor"):
        key = f"agent:main:dm:{sid}"
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct"})
        catalog.append_message(
            sid, {"role": "user", "content": f"Remember {sid}."}, session_key=key, event_id=sid
        )
    return MemoryWorkspace(root, session_catalog=catalog, index_sources=["sessions"])


def _store(root):
    config = MemoryConfig(
        root, store_path=root / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )
    return SQLiteMemoryStore(config, None)


def _published(store):
    return {Path(row["path"]).stem for row in store.read_published_index()["chunks"]}


def test_origin_lookup_batches_candidate_ids_and_checks_both_databases(tmp_path):
    store = _store(tmp_path)
    shared = MemoryEntryOriginLedger(lambda _: store.path)
    separate = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    shared.record_session_tombstones("Main", ["target"])
    separate.record_session_tombstones("other", ["anchor"])
    separate.record_session_tombstones("main", ["late"])
    ids = ["target", "anchor", *(f"unrelated-{i}" for i in range(1200)), "late"]
    store.revision_fence = separate.revision_fence("other")
    assert store.origin_tombstones(ids) == {"target"}
    store.revision_fence = separate.revision_fence("main")
    assert store.origin_tombstones(ids) == {"target", "late"}
    store.reindex(_catalog_workspace(tmp_path))
    assert _published(store) == {"anchor"}


def test_selected_refresh_removes_stale_catalog_rows_before_reading_transcripts(
    tmp_path, monkeypatch
):
    workspace = _catalog_workspace(tmp_path)
    store = _store(tmp_path)
    store.reindex(workspace)
    assert _published(store) == {"target", "anchor"}
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    ledger.record_session_tombstones("main", ["target"])
    read = workspace.session_catalog.read_transcript

    def check_admission(session_id, **kwargs):
        assert session_id != "target"
        return read(session_id, **kwargs)

    with monkeypatch.context() as probe:
        probe.setattr(workspace.session_catalog, "read_transcript", check_admission)
        store.reindex_sources(workspace, sources=["sessions"], paths=["sessions/main/target.jsonl"])
        assert _published(store) == {"anchor"}
        store.reindex(workspace, force=True)
        assert _published(store) == {"anchor"}

    # The caller can reuse this workspace with an independent index.
    other = SQLiteMemoryStore(replace(store.config, store_path=tmp_path / "other.sqlite"), None)
    other.reindex(workspace)
    assert _published(other) == {"target", "anchor"}


@pytest.mark.parametrize("selected", [False, True])
def test_marker_between_catalog_discovery_and_commit_rejects_stale_publication(
    tmp_path, monkeypatch, selected
):
    store = _store(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    workspace = _catalog_workspace(tmp_path)
    workspace.is_session_forgotten = lambda sid: sid == "target"
    store.reindex(workspace)
    assert _published(store) == {"anchor"}
    workspace.is_session_forgotten = None
    publish = store.publish_prepared_index

    def commit_marker(*args, **kwargs):
        ledger.record_session_tombstones("main", ["target"])
        return publish(*args, **kwargs)

    with monkeypatch.context() as race:
        race.setattr(store, "publish_prepared_index", commit_marker)
        with pytest.raises(MemoryIndexRevisionConflictError):
            if selected:
                store.reindex_sources(workspace, sources=["sessions"])
            else:
                store.reindex(workspace, force=True)
    assert _published(store) == {"anchor"}
    store.reindex(workspace)
    assert _published(store) == {"anchor"}


def test_forget_refuses_an_unrecordable_marker_before_purging_any_session(tmp_path):
    store = _store(tmp_path)
    workspace = _catalog_workspace(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    ledger.record_session_tombstones("another-agent", ["target"])
    store.reindex(workspace)
    assert _published(store) == {"target", "anchor"}
    before = ledger.index_revision("main")
    with pytest.raises(ValueError, match="another agent"):
        forget_memory_entries(
            config=store.config,
            agent_id="main",
            session_ids=["anchor", "target"],
            origins=ledger,
            store=store,
        )
    assert ledger.index_revision("main") == before
    assert ledger.list_session_tombstones("main") == []
    assert [row.session_id for row in ledger.list_session_tombstones("another-agent")] == ["target"]
    assert _published(store) == {"target", "anchor"}
