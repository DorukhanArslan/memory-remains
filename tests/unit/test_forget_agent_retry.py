"""Agent ownership of catalog Forget markers during retries and index refreshes."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains import Memory, MemoryConfig
from memory_remains.consolidation.forget import SessionInstance, forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.session_catalog import MemorySessionCatalog

WORDS = {"target": "cedar913target", "anchor": "maple428anchor"}


def _catalog(tmp_path, agent):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", agent_id=agent)
    for sid, word in WORDS.items():
        key = f"agent:{catalog.agent_id}:dm:{sid}"
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct"})
        catalog.append_message(
            sid,
            {"role": "user", "content": f"Remember {word}."},
            session_key=key,
            event_id=sid,
        )
    return catalog


def _fts(memory):
    with closing(memory.store.connect()) as db:
        return {
            sid: db.execute(
                "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?", (word,)
            ).fetchone()[0]
            for sid, word in WORDS.items()
        }


def _search(memory, sid):
    anchor_key = f"agent:{memory.workspace.session_catalog.agent_id}:dm:anchor"
    word = WORDS[sid]
    hits = memory.store.search(word, session_key=anchor_key, min_score=0)
    reply = memory.search(word, agent_session_key=anchor_key, min_score=0)
    assert not reply.get("disabled") and not reply.get("unavailable")
    return (
        [hit.path for hit in hits if word in hit.snippet],
        [hit["path"] for hit in reply["results"] if word in hit["snippet"]],
    )


def _assert_search(memory, sid, expected):
    assert _search(memory, sid) == (expected, expected)


@pytest.mark.parametrize("split", [False, True], ids=["colocated", "split"])
@pytest.mark.parametrize("retry_agent", ["Main", "main", " MAIN "], ids=["exact", "case", "trim"])
def test_retry_purges_a_marked_session_without_rebuilding_first(tmp_path, split, retry_agent):
    config = MemoryConfig(tmp_path / "workspace", store_path=tmp_path / "index.sqlite")
    ledger_path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    catalog = _catalog(tmp_path, "main")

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
                instances=[
                    SessionInstance("main", sid, f"agent:main:dm:{sid}", 1) for sid in WORDS
                ],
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


@pytest.mark.parametrize("split", [False, True], ids=["colocated", "split"])
@pytest.mark.parametrize("agent,other", [("team.ops", "team-ops"), ("team-ops", "team.ops")])
def test_refresh_ignores_another_agents_marker_for_the_same_catalog_path(
    tmp_path, split, agent, other
):
    config = MemoryConfig(
        tmp_path / "workspace", agent_id=agent, store_path=tmp_path / "index.sqlite"
    )
    ledger_path = tmp_path / "shared.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: ledger_path)
    catalog = _catalog(tmp_path, agent)
    assert catalog.agent_id == "team-ops"

    with Memory.from_workspace(
        config.workspace_dir,
        config=config,
        session_catalog=catalog,
        revision_fence=ledger.revision_fence(agent) if split else None,
    ) as memory:
        assert _fts(memory) == {"target": 1, "anchor": 1}
        # The SDK can withhold a dotted agent's results even before Forget.
        # The underlying index must retain the anchor in either direction.
        direct, visible = _search(memory, "anchor")
        assert direct == ["sessions/team-ops/anchor.jsonl"]
        if agent == "team-ops":
            assert visible == direct

        # Both agent IDs produce the same catalog directory. Only whitespace
        # and case differences represent aliases in the origins ledger.
        ledger.record_session_tombstones(other, ["anchor"])
        ledger.record_session_tombstones(f" {agent.upper()} ", ["target"])
        for force in (False, True):
            memory.store.reindex(memory.workspace, force=force)
            assert _fts(memory) == {"target": 0, "anchor": 1}
            assert memory.store.is_session_forgotten("target")
            assert not memory.store.is_session_forgotten("anchor")
            _assert_search(memory, "target", [])
            assert _search(memory, "anchor") == (direct, visible)


def test_split_ledger_requires_a_fence_for_the_current_agent(tmp_path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    ledger.record_session_tombstones("team-ops", ["target"])
    config = MemoryConfig(tmp_path / "workspace", agent_id="team-ops")
    with Memory.from_workspace(
        config.workspace_dir,
        config=config,
        session_catalog=_catalog(tmp_path, "team-ops"),
        revision_fence=ledger.revision_fence("team.ops"),
    ) as memory:
        assert not memory.store.is_session_forgotten("target")
        assert _fts(memory) == {"target": 1, "anchor": 1}
        _assert_search(memory, "target", ["sessions/team-ops/target.jsonl"])
        memory.store.revision_fence = ledger.revision_fence(" TEAM-OPS ")
        memory.store.reindex(memory.workspace)
        assert memory.store.is_session_forgotten("target")
        assert _fts(memory) == {"target": 0, "anchor": 1}
        _assert_search(memory, "target", [])
        _assert_search(memory, "anchor", ["sessions/team-ops/anchor.jsonl"])
