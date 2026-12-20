"""Forget must purge the catalog's actual transcript paths before any refresh."""

from contextlib import closing
import sys

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.session_catalog import MemorySessionCatalog

NOW = 1_797_206_400_000
ARCHIVE = "target.jsonl.reset.2026-11-09T00-00-00Z"
COMPRESSED = "target.jsonl.reset.2026-11-09T00-00-00.123Z.0123456789abcdef0123456789abcdef.zst"


def _compress(data):
    if sys.version_info >= (3, 14):
        from compression import zstd

        return zstd.compress(data)
    import zstandard

    return zstandard.ZstdCompressor().compress(data)


@pytest.mark.parametrize(
    ("agent", "owner", "archive"),
    [("Agent.Upper", "agent-upper", None), ("main", "main", ARCHIVE), ("main", "main", COMPRESSED)],
    ids=["normalized-owner", "archive-beside-catalog", "compressed-archive-generation"],
)
def test_forget_purges_catalog_paths_immediately(tmp_path, agent, owner, archive):
    root = tmp_path / "workspace"
    config = MemoryConfig(root, agent_id=agent)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", agent_id=agent)
    for sid, word in (("target", "willow942"), ("anchor", "cedar731")):
        key = f"agent:{owner}:dm:{sid}"
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct", "updatedAt": NOW})
        catalog.append_message(
            sid,
            {"role": "user", "content": f"Remember {word}."},
            session_key=key,
            event_id=f"message-{sid}",
            now_ms=NOW,
        )
    selected = {f"sessions/{owner}/target.jsonl"}
    if archive:
        data = b'{"type":"message","message":{"role":"user","content":"Archived willow942."}}\n'
        (tmp_path / archive).write_bytes(_compress(data) if archive.endswith(".zst") else data)
        catalog.record_archive(archive, "target", session_key=f"agent:{owner}:dm:target")
        selected.add(f"sessions/{archive}")

    with Memory.from_workspace(root, config=config, session_catalog=catalog) as memory:

        def hits(word):
            return {row.path for row in memory.store.search(word) if word in row.snippet}

        assert hits("willow942") == selected
        report = forget_memory_entries(
            config=config,
            agent_id=agent,
            session_ids=["target"],
            store=memory.store,
            origins=MemoryEntryOriginLedger(lambda _: memory.store.path),
        )
        # Inspect the committed publication before a subsequent search can refresh it.
        with closing(memory.store.connect()) as db:
            query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
            assert db.execute(query, ("willow942",)).fetchone() == (0,)
            assert db.execute(query, ("cedar731",)).fetchone() == (1,)
            rows = db.execute("SELECT path FROM paths_fts WHERE source='sessions'")
            assert list(rows) == [(f"sessions/{owner}/anchor.jsonl",)]
        assert report.artifacts["indexChunks"] == report.artifacts["indexSources"] == len(selected)
        memory.store.reindex(memory.workspace, force=True)
        assert hits("willow942") == set()
        assert hits("cedar731") == {f"sessions/{owner}/anchor.jsonl"}


@pytest.mark.parametrize("index_agent", ["Agent.Upper", "other"])
def test_forget_does_not_claim_another_agents_catalog_paths(tmp_path, index_agent):
    config = MemoryConfig(tmp_path, agent_id=index_agent)
    note = tmp_path / "MEMORY.md"
    text = "- [other/sessions/other/target.jsonl#L1] Keep this note.\n"
    note.write_text(text)
    with Memory.from_workspace(tmp_path, config=config) as memory:
        retained = [
            ("live", "sessions/other/target.jsonl", "sessions"),
            ("archive", f"sessions/other/{ARCHIVE}", "sessions"),
            ("note", "sessions/agent-upper/target.jsonl", "memory"),
        ]
        if index_agent == "other":
            retained.append(("local", f"sessions/{ARCHIVE}", "sessions"))
        with closing(memory.store.connect()) as db, db:
            db.executemany(
                "INSERT INTO chunks(id,path,source,text,start_line,end_line,embedding) "
                "VALUES (?,?,?,'Retained content',1,1,'[]')",
                retained,
            )
        report = forget_memory_entries(
            config=config,
            agent_id="Agent.Upper",
            session_ids=["target"],
            store=memory.store,
            origins=MemoryEntryOriginLedger(lambda _: memory.store.path),
        )
        assert report.artifacts["indexChunks"] == 0
        assert note.read_text() == text


@pytest.mark.parametrize(
    ("other", "archive"),
    [
        ("recorded-owner", True),
        ("target#1", False),
        ("target/1", False),
        ("target.trajectory", False),
    ],
    ids=["archive-owner-differs-from-filename", "hash", "slash", "trajectory"],
)
@pytest.mark.parametrize("forget_target", [True, False], ids=["forget-target", "forget-other"])
def test_forget_uses_exact_catalog_identity(tmp_path, other, archive, forget_target):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    owners = {"willow942": "target", "cedar731": other}
    for word, sid in owners.items():
        key = f"agent:main:dm:{word}"
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct", "updatedAt": NOW})
        catalog.append_message(
            sid,
            {"role": "user", "content": f"Remember {word}."},
            session_key=key,
            event_id=f"message-{word}",
            now_ms=NOW,
        )
    if archive:
        # The filename suggests "target", but the catalog attributes this archive to the other session.
        (tmp_path / ARCHIVE).write_text(
            '{"type":"message","message":{"role":"user","content":"Archived elm398."}}\n'
        )
        catalog.record_archive(ARCHIVE, other, session_key="agent:main:dm:cedar731")
        owners["elm398"] = other

    with Memory.from_workspace(tmp_path / "workspace", session_catalog=catalog) as memory:

        def indexed():
            with closing(memory.store.connect()) as db:
                query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
                return {word: db.execute(query, (word,)).fetchone()[0] for word in owners}

        assert indexed() == dict.fromkeys(owners, 1)
        selected = "target" if forget_target else other
        forget_memory_entries(
            config=memory.config,
            agent_id="main",
            session_ids=[selected],
            store=memory.store,
            origins=MemoryEntryOriginLedger(lambda _: memory.store.path),
        )
        expected = {word: int(owner != selected) for word, owner in owners.items()}
        assert indexed() == expected
        memory.store.reindex(memory.workspace, force=True)
        assert indexed() == expected
