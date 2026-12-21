"""UP-24. Recover retained hits when another process already scrubbed the shared note."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.index.identity import INDEX_SOURCES_TABLE, INDEX_SYNC_TABLE

REMOVED = "removedcedar243"
RETAINED = "retainedmaple724"
TARGET_LINE = f"- Session ID: target; [main/sessions/main/target#L1] {REMOVED}.\r\n".encode()
SURVIVING_LINE = (
    f"- Session ID: survivor; [main/sessions/main/survivor#L2] {RETAINED}.\r\n".encode()
)


def _scrub_shared_note(root: Path) -> None:
    # The writer shares the Markdown file and uses its own ledger.
    config = MemoryConfig(root, store_path=root.parent / "writer.sqlite")
    report = forget_memory_entries(
        config=config,
        agent_id="main",
        origins=MemoryEntryOriginLedger(lambda _: config.resolved_store_path()),
        session_ids=["target"],
    )
    assert not report.refusals
    assert report.artifacts["memoryFiles"] == 1


def _assert_index(memory: Memory, path: str, expected: set[str]) -> None:
    # Inspect the committed rows before any search or refresh can repair a stale index.
    with closing(memory.store.connect()) as db:
        sources = db.execute(
            f"SELECT count(*) FROM {INDEX_SOURCES_TABLE} WHERE source='memory' AND path=?",
            (path,),
        ).fetchone()[0]
        dirty = db.execute(f"SELECT needs_rebuild FROM {INDEX_SYNC_TABLE} WHERE id=1").fetchone()[0]
        if expected:
            assert sources == 1
            assert dirty == 0
        else:
            # Keeping the old source hash can make a refresh skip the retained note.
            assert sources == 0
            assert dirty == 1
        for term in (REMOVED, RETAINED):
            chunks = db.execute(
                "SELECT id FROM chunks WHERE path=? AND instr(text, ?) > 0", (path, term)
            ).fetchall()
            fts = db.execute(
                "SELECT id FROM chunks_fts WHERE chunks_fts MATCH ?", (term,)
            ).fetchall()
            assert len(chunks) == int(term in expected), term
            assert fts == chunks, term


def _assert_search(memory: Memory, path: str, expected: set[str]) -> None:
    for term in (REMOVED, RETAINED):
        result = memory.search(term, corpus="memory", min_score=0.0)
        assert not result.get("disabled") and not result.get("unavailable")
        hits = result["results"]
        assert [hit["path"] for hit in hits] == ([path] if term in expected else [])
        assert all(term in hit["snippet"] for hit in hits)


@pytest.mark.parametrize("path", ["MEMORY.md", "memory/2026-08-26.md"], ids=["long-term", "daily"])
def test_index_only_forget_recovers_retained_hits_after_reindex_and_reopen(
    tmp_path: Path, path: str
) -> None:
    root = tmp_path / "workspace"
    note = root / path
    note.parent.mkdir(parents=True)
    note.write_bytes(TARGET_LINE + SURVIVING_LINE)
    config = MemoryConfig(
        root,
        store_path=tmp_path / "reader.sqlite",
        flags=FeatureFlags(vector_search=False, temporal_decay=False),
    )
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())

    def open_reader(*, reindex: bool) -> Memory:
        return Memory.from_workspace(
            root,
            config=config,
            initialize=False,
            reindex=reindex,
            revision_fence=ledger.revision_fence("main"),
        )

    with open_reader(reindex=True) as reader:
        _assert_index(reader, path, {REMOVED, RETAINED})
        _assert_search(reader, path, {REMOVED, RETAINED})

        with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as writer:
            writer.submit(_scrub_shared_note, root).result(timeout=15)
        assert note.read_bytes() == SURVIVING_LINE
        cleaned_at = note.stat().st_mtime_ns
        assert not ledger.list_session_tombstones("main")
        _assert_index(reader, path, {REMOVED, RETAINED})

        report = forget_memory_entries(
            config=config,
            agent_id="main",
            origins=ledger,
            session_ids=["target"],
            store=reader.store,
        )
        assert not report.refusals
        assert report.artifacts["memoryFiles"] == 0
        assert report.byte_ranges == []
        assert report.artifacts["indexChunks"] == report.artifacts["ftsRows"] > 0
        assert [row.session_id for row in ledger.list_session_tombstones("main")] == ["target"]
        _assert_index(reader, path, set())

        reader.store.reindex(reader.workspace, force=False)
        _assert_index(reader, path, {RETAINED})
        _assert_search(reader, path, {RETAINED})
        revision = reader.store.index_revision()

    with open_reader(reindex=False) as reopened:
        _assert_index(reopened, path, {RETAINED})
        _assert_search(reopened, path, {RETAINED})
        assert reopened.store.index_revision() == revision
    assert note.read_bytes() == SURVIVING_LINE
    assert note.stat().st_mtime_ns == cleaned_at
