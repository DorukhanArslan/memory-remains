"""Forget must use the archive identity published while its marker was pending."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation import MemoryEntryOriginLedger, forget_memory_entries
from memory_remains.flags import FeatureFlags
from memory_remains.session_catalog import MemorySessionCatalog


def _observe(memory):
    # Read FTS first, before any search can trigger a refresh.
    with closing(memory.store.connect()) as db:
        query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
        counts = tuple(
            db.execute(query, (term,)).fetchone()[0]
            for term in ("cedar913target", "maple428anchor", "elm398archive")
        )
    reply = memory.search("elm398archive", agent_session_key="agent:main:dm:anchor", min_score=0)
    assert not reply.get("disabled") and not reply.get("unavailable")
    paths = [row["path"] for row in reply["results"] if "elm398archive" in row["snippet"]]
    return counts, paths


@pytest.mark.parametrize("split", [False, True], ids=["shared-ledger", "separate-ledger"])
@pytest.mark.parametrize(
    ("filename_id", "owner"),
    [("different", "target"), ("target", "anchor")],
    ids=["purge-new-archive", "retain-new-archive"],
)
def test_forget_rechecks_archive_ownership_after_concurrent_publication(
    tmp_path, monkeypatch, split, filename_id, owner
):
    root = tmp_path / "workspace"
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    for sid, term in (("target", "cedar913target"), ("anchor", "maple428anchor")):
        key = f"agent:main:dm:{sid}"
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct"})
        catalog.append_message(
            sid, {"role": "user", "content": f"Original {term}."}, session_key=key, event_id=sid
        )
    ledger_path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    fence = ledger.revision_fence("main") if split else None
    archive = tmp_path / f"{filename_id}.jsonl.reset.2026-11-09T00-00-00Z"
    paths = [f"sessions/{archive.name}"]
    payload = b'{"type":"message","message":{"role":"user","content":"Archived elm398archive."}}\n'

    # Pause only at the boundary between preview and the real marker transaction.
    planned, published = Event(), Event()
    mark = ledger.record_session_tombstones_if_lineage_current

    def wait_for_publisher(*args, **kwargs):
        planned.set()
        assert published.wait(15), "The independent index publisher did not finish"
        return mark(*args, **kwargs)

    monkeypatch.setattr(ledger, "record_session_tombstones_if_lineage_current", wait_for_publisher)
    with Memory.from_workspace(
        root, config=config, session_catalog=catalog, revision_fence=fence
    ) as reader:
        assert _observe(reader) == ((1, 1, 0), [])
        with ThreadPoolExecutor(max_workers=1) as pool:
            worker = pool.submit(
                forget_memory_entries,
                config=config,
                agent_id="main",
                origins=ledger,
                session_ids=["target"],
                store=reader.store,
            )
            try:
                assert planned.wait(15), "Forget did not reach its marker transaction"
                archive.write_bytes(payload)
                other = MemorySessionCatalog(tmp_path / "catalog.sqlite")
                other.record_archive(archive.name, owner, session_key=f"agent:main:dm:{owner}")
                with Memory.from_workspace(
                    root, config=config, session_catalog=other, revision_fence=fence
                ) as writer:
                    assert _observe(writer) == ((1, 1, 1), paths)
            finally:
                published.set()
            report = worker.result(timeout=15)

        assert not report.refusals
        assert [row.session_id for row in ledger.list_session_tombstones("main")] == ["target"]
        immediate = _observe(reader)
        reader.store.reindex(reader.workspace, force=True)
        rebuilt = _observe(reader)
        expected = ((0, 1, 0), []) if owner == "target" else ((0, 1, 1), paths)
        assert immediate == expected
        assert rebuilt == expected
        assert report.artifacts["indexChunks"] == (2 if owner == "target" else 1)
        assert archive.read_bytes() == payload
