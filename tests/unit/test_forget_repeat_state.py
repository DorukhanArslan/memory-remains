"""Repeating a completed Forget must preserve both dirty and rebuilt indexes."""

from contextlib import closing
from hashlib import sha256
import sqlite3

import pytest

from memory_remains import Memory, MemoryConfig
from memory_remains.consolidation.artifacts import preimage_path, store_memory_preimage
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOrigin, MemoryEntryOriginLedger
from memory_remains.embeddings import FakeEmbeddingProvider
from memory_remains.index.identity import INDEX_SYNC_TABLE


def _snapshot(memory, ledger):
    root = memory.config.workspace_dir
    with closing(memory.store.connect()) as db:
        db.execute("BEGIN")
        return {
            "database_bytes": {
                path: sha256(path.read_bytes()).digest()
                for path in {ledger.database_path("main"), memory.store.path}
            },
            "ledger_revision": ledger.index_revision("main"),
            "origins": ledger.list("main"),
            "tombstones": ledger.list_session_tombstones("main"),
            "note": (root / "MEMORY.md").read_bytes(),
            "backup": preimage_path(root).read_bytes(),
            "index": memory.store.read_published_index(db=db),
            "dirty": db.execute(
                f"SELECT needs_rebuild FROM {INDEX_SYNC_TABLE} WHERE id=1"
            ).fetchone()[0],
            "cache": db.execute("SELECT * FROM memory_embedding_cache ORDER BY hash").fetchall(),
        }


@pytest.mark.parametrize("split", [False, True], ids=["colocated", "split"])
@pytest.mark.parametrize("retry_agent", ["main", "Main"], ids=["exact", "case"])
@pytest.mark.parametrize("stage", ["immediate", "rebuilt", "reopened"])
def test_completed_forget_preserves_revisions_and_cache(tmp_path, split, retry_agent, stage):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    kept = "- Keep this maple note.\r\n"
    original = "- Session ID: target\n  Remove this cedar note.\n" + kept
    (root / "MEMORY.md").write_bytes(original.encode())
    (root / "memory/2026-12-01.md").write_text("Independent oak note.\n", encoding="utf-8")
    store_memory_preimage(root, original, now_ms=1000)
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    ledger_path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    survivor = MemoryEntryOrigin("other-key", "main", "other", "agent:main:dm:other", "owner", 1)
    ledger.record("main", [survivor])

    def open_memory(*, reindex):
        return Memory.from_workspace(
            root,
            config=config,
            initialize=False,
            reindex=reindex,
            revision_fence=ledger.revision_fence("main"),
            embedding_provider=FakeEmbeddingProvider(dimensions=16),
        )

    def forget(memory, agent, *, dry_run=False):
        report = forget_memory_entries(
            config=config,
            agent_id=agent,
            session_ids=["target"],
            origins=ledger,
            store=memory.store,
            dry_run=dry_run,
        )
        assert report.session_ids == ["target"] and not report.refusals
        return report.artifacts

    def check_repeat(memory):
        before = _snapshot(memory, ledger)
        assert before["note"] == kept.encode()
        assert before["origins"] == [survivor]
        assert [row.session_id for row in before["tombstones"]] == ["target"]
        assert before["ledger_revision"] is not None
        assert before["dirty"] == int(stage == "immediate")
        assert len(before["cache"]) == (0 if stage == "immediate" else 2)
        assert len(before["index"]["chunks"]) == (1 if stage == "immediate" else 2)

        preview = forget(memory, retry_agent, dry_run=True)
        assert _snapshot(memory, ledger) == before
        applied = forget(memory, retry_agent)
        assert _snapshot(memory, ledger) == before
        assert preview == applied and not any(applied.values())

    with open_memory(reindex=True) as memory:
        first = forget(memory, "main")
        assert first["memoryFiles"] == first["backups"] == 1
        assert first["indexChunks"] > 0 and first["embeddingCacheRows"] > 0
        if stage != "immediate":
            memory.store.reindex(memory.workspace, force=True)
        if stage != "reopened":
            check_repeat(memory)
            return

    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    with open_memory(reindex=False) as reopened:
        check_repeat(reopened)


def test_marker_only_then_two_independent_indexes_require_separate_purges(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Keep the independent maple note.\n")
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")

    def apply(config, store=None, *, dry_run=False):
        return forget_memory_entries(
            config=config,
            agent_id="main",
            origins=ledger,
            session_ids=["target"],
            store=store,
            dry_run=dry_run,
        ).artifacts

    assert not any(apply(MemoryConfig(root)).values())
    revision = ledger.index_revision("main")
    assert not any(apply(MemoryConfig(root)).values())
    assert ledger.index_revision("main") == revision

    for index in ("first.sqlite", "second.sqlite"):
        config = MemoryConfig(root, store_path=tmp_path / index)
        with Memory.from_workspace(
            root, config=config, initialize=False, embedding_provider=FakeEmbeddingProvider(8)
        ) as memory:
            assert apply(config, memory.store, dry_run=True)["embeddingCacheRows"] == 1
            assert apply(config, memory.store)["embeddingCacheRows"] == 1
            memory.store.reindex(memory.workspace)
            assert not any(apply(config, memory.store).values())


def test_mixed_requests_only_skip_when_all_targets_are_complete(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Keep this note.\n")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    with Memory.from_workspace(
        root, config=config, initialize=False, embedding_provider=FakeEmbeddingProvider(8)
    ) as memory:

        def apply(*ids, dry_run=False):
            return forget_memory_entries(
                config=config,
                agent_id="main",
                origins=ledger,
                session_ids=ids,
                store=memory.store,
                dry_run=dry_run,
            ).artifacts

        assert apply("one")["embeddingCacheRows"] == 1
        memory.store.reindex(memory.workspace)
        before = ledger.index_revision("main"), memory.store.index_revision()
        assert apply("one", "two", dry_run=True)["embeddingCacheRows"] == 1
        assert (ledger.index_revision("main"), memory.store.index_revision()) == before
        assert apply("one", "two")["embeddingCacheRows"] == 1
        memory.store.reindex(memory.workspace)
        before = ledger.index_revision("main"), memory.store.index_revision()
        assert not any(apply("two", "one", "two").values())
        assert not any(apply("one").values())
        assert (ledger.index_revision("main"), memory.store.index_revision()) == before


@pytest.mark.parametrize("indexed", [False, True])
def test_completed_marker_does_not_hide_a_reintroduced_source(tmp_path, indexed):
    root = tmp_path / "workspace"
    root.mkdir()
    note = root / "MEMORY.md"
    kept = "Keep this note.\n"
    note.write_text(kept)
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    with Memory.from_workspace(
        root, config=config, initialize=False, embedding_provider=FakeEmbeddingProvider(8)
    ) as memory:

        def apply():
            return forget_memory_entries(
                config=config,
                agent_id="main",
                origins=ledger,
                session_ids=["target"],
                store=memory.store,
            ).artifacts

        assert apply()["embeddingCacheRows"] == 1
        memory.store.reindex(memory.workspace)
        assert not any(apply().values())
        note.write_text(kept + "- Session ID: target; User: Remove this.\n")
        if indexed:
            memory.store.reindex(memory.workspace, force=True)
            note.write_text(kept)
        published = memory.store.count_chunks()
        assert published > 0
        report = apply()
        assert report["memoryFiles"] == int(not indexed)
        assert report["indexChunks"] == published
        assert memory.store.count_chunks() == 0
        assert report["embeddingCacheRows"] >= 1
        assert note.read_text() == kept
        memory.store.reindex(memory.workspace)
        assert not any(apply().values())


def test_cleanup_of_legacy_marker_survives_failed_commit(tmp_path):
    """Unmarked cache state must be purged once even if the ledger already has a marker."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Keep this note.\n")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    ledger.record_session_tombstones("main", ["target"], created_at=5)
    with Memory.from_workspace(
        root, config=config, initialize=False, embedding_provider=FakeEmbeddingProvider(8)
    ) as memory:

        def apply():
            return forget_memory_entries(
                config=config,
                agent_id="main",
                origins=ledger,
                session_ids=["target"],
                store=memory.store,
            ).artifacts

        with closing(memory.store.connect()) as db, db:
            db.execute(
                f"CREATE TRIGGER fail_after_cache BEFORE UPDATE ON {INDEX_SYNC_TABLE} "
                "BEGIN SELECT RAISE(ABORT, 'interrupted generation update'); END"
            )
        with pytest.raises(sqlite3.IntegrityError, match="interrupted generation update"):
            apply()
        with closing(memory.store.connect()) as db, db:
            db.execute("DROP TRIGGER fail_after_cache")
        assert apply()["embeddingCacheRows"] == 1
        memory.store.reindex(memory.workspace)
        assert not any(apply().values())
        assert ledger.list_session_tombstones("main")[0].created_at == 5


def test_many_completed_sessions_do_not_mask_one_new_target(tmp_path):
    config = MemoryConfig(tmp_path / "workspace", store_path=tmp_path / "index.sqlite")
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    with Memory.from_workspace(config.workspace_dir, config=config) as memory:

        def request(ids):
            forget_memory_entries(
                config=config, agent_id="main", session_ids=ids, origins=ledger, store=memory.store
            )
            return ledger.index_revision("main"), memory.store.index_revision()

        ids = [f"session-{i}" for i in range(1200)]
        first = request(ids)
        assert request(ids[::-1]) == first
        assert request([*ids, "new"]) == (first[0] + 1, first[1] + 1)
        assert len(ledger.list_session_tombstones("main")) == 1201
