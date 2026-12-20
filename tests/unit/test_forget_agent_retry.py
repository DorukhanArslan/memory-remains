"""Retry a catalog Forget after the marker committed but the index purge failed."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains import Memory, MemoryConfig
from memory_remains.consolidation.forget import SessionInstance, forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.session_catalog import MemorySessionCatalog

WORDS = {"target": "cedar913target", "anchor": "maple428anchor"}
KEYS = {sid: f"agent:main:dm:{sid}" for sid in WORDS}


def _fts(memory):
    with closing(memory.store.connect()) as db:
        return {
            sid: db.execute(
                "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?", (word,)
            ).fetchone()[0]
            for sid, word in WORDS.items()
        }


def _assert_search(memory, sid, expected):
    word = WORDS[sid]
    hits = memory.store.search(word, session_key=KEYS["anchor"], min_score=0)
    assert [hit.path for hit in hits if word in hit.snippet] == expected
    reply = memory.search(word, agent_session_key=KEYS["anchor"], min_score=0)
    assert not reply.get("disabled") and not reply.get("unavailable")
    assert [hit["path"] for hit in reply["results"] if word in hit["snippet"]] == expected


@pytest.mark.parametrize("split", [False, True], ids=["colocated", "split"])
@pytest.mark.parametrize("retry_agent", ["Main", "main", " MAIN "], ids=["exact", "case", "trim"])
def test_retry_purges_a_marked_session_without_rebuilding_first(tmp_path, split, retry_agent):
    config = MemoryConfig(tmp_path / "workspace", store_path=tmp_path / "index.sqlite")
    ledger_path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    for sid, word in WORDS.items():
        catalog.upsert_session(KEYS[sid], {"sessionId": sid, "chatType": "direct"})
        catalog.append_message(
            sid,
            {"role": "user", "content": f"Remember {word}."},
            session_key=KEYS[sid],
            event_id=sid,
        )

    with Memory.from_workspace(
        config.workspace_dir,
        config=config,
        session_catalog=catalog,
        revision_fence=ledger.revision_fence("main") if split else None,
    ) as memory:

        def forget(agent):
            return forget_memory_entries(
                config=config,
                agent_id=agent,
                session_ids=["target"],
                instances=[SessionInstance("main", sid, key, 1) for sid, key in KEYS.items()],
                origins=ledger,
                store=memory.store,
            )

        with closing(memory.store.connect()) as db, db:
            db.execute(
                "CREATE TRIGGER interrupt_purge BEFORE DELETE ON chunks "
                "BEGIN SELECT RAISE(ABORT, 'interrupted purge'); END"
            )
        with pytest.raises(sqlite3.IntegrityError, match="interrupted purge"):
            forget("Main")
        with closing(memory.store.connect()) as db, db:
            db.execute("DROP TRIGGER interrupt_purge")

        markers = ledger.list_session_tombstones("Main")
        assert [row.session_id for row in markers] == ["target"]
        assert memory.store.is_session_forgotten("target")
        assert _fts(memory) == {"target": 1, "anchor": 1}
        _assert_search(memory, "target", ["sessions/main/target.jsonl"])

        report = forget(retry_agent)
        assert not report.refusals and report.session_ids == ["target"]
        assert ledger.list_session_tombstones("Main") == markers
        assert _fts(memory) == {"target": 0, "anchor": 1}
        _assert_search(memory, "target", [])
        memory.store.reindex(memory.workspace, force=True)
        assert _fts(memory) == {"target": 0, "anchor": 1}
        _assert_search(memory, "target", [])
        _assert_search(memory, "anchor", ["sessions/main/anchor.jsonl"])


@pytest.mark.parametrize("owner", ["other", "team.ops"])
def test_retry_rejects_distinct_agents_even_if_catalog_names_collide(tmp_path, owner):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    ledger.record_session_tombstones(owner, ["target"])
    revision = ledger.index_revision(owner)
    with pytest.raises(ValueError, match="another agent"):
        ledger.record_session_tombstones_if_lineage_current(
            "team-ops", ["fresh", "target"], is_current=lambda _: True
        )
    assert ledger.index_revision(owner) == revision
    assert ledger.list_session_tombstones("team-ops") == []
    assert [row.session_id for row in ledger.list_session_tombstones(owner)] == ["target"]
