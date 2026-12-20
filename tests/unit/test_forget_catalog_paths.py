"""Forget must purge the catalog's actual transcript paths before any refresh."""

from contextlib import closing
import sys

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.identity import INDEX_ARCHIVE_OWNERS_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.workspace import MemoryWorkspace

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


def _identity_catalog(tmp_path, other):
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
    return catalog, owners


def _record_archive(tmp_path, catalog, owners):
    # The filename suggests "target", but the catalog attributes this archive to the other session.
    (tmp_path / ARCHIVE).write_text(
        '{"type":"message","message":{"role":"user","content":"Archived elm398."}}\n'
    )
    catalog.record_archive(ARCHIVE, owners["cedar731"], session_key="agent:main:dm:cedar731")
    owners["elm398"] = owners["cedar731"]


def _indexed_words(store, owners):
    with closing(store.connect()) as db:
        query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
        return {word: db.execute(query, (word,)).fetchone()[0] for word in owners}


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
    catalog, owners = _identity_catalog(tmp_path, other)
    if archive:
        _record_archive(tmp_path, catalog, owners)

    with Memory.from_workspace(tmp_path / "workspace", session_catalog=catalog) as memory:
        assert _indexed_words(memory.store, owners) == dict.fromkeys(owners, 1)
        selected = "target" if forget_target else other
        forget_memory_entries(
            config=memory.config,
            agent_id="main",
            session_ids=[selected],
            store=memory.store,
            origins=MemoryEntryOriginLedger(lambda _: memory.store.path),
        )
        expected = {word: int(owner != selected) for word, owner in owners.items()}
        assert _indexed_words(memory.store, owners) == expected
        memory.store.reindex(memory.workspace, force=True)
        assert _indexed_words(memory.store, owners) == expected


@pytest.mark.parametrize("forgotten", ["target", "anchor"])
@pytest.mark.parametrize("reopen", [False, True], ids=["same-store", "fresh-store"])
@pytest.mark.parametrize("selected", [False, True], ids=["forced", "selected"])
def test_direct_store_forgets_by_published_archive_owner(tmp_path, forgotten, reopen, selected):
    catalog, owners = _identity_catalog(tmp_path, "anchor")
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = MemoryWorkspace(root, session_catalog=catalog)
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    store = SQLiteMemoryStore(config, None)
    path = f"sessions/{ARCHIVE}"
    if selected:
        # Bootstrap the index before the archive exists, so only the selected refresh sees it.
        store.reindex(workspace)
    _record_archive(tmp_path, catalog, owners)
    if selected:
        store.reindex_sources(workspace, sources=["sessions"], paths=[path])
    else:
        store.reindex(workspace, force=True)
    if reopen:
        # Forget has access to the published index but no host catalog binding.
        store = SQLiteMemoryStore(config, None)

    def check(expected):
        counts = _indexed_words(store, owners)
        hits = {r.path for r in store.search("elm398", min_score=0) if "elm398" in r.snippet}
        assert (counts, hits) == (expected, {path} if expected["elm398"] else set())

    check(dict.fromkeys(owners, 1))
    report = forget_memory_entries(
        config=config,
        agent_id="main",
        session_ids=[forgotten],
        store=store,
        origins=MemoryEntryOriginLedger(lambda _: store.path),
    )
    assert not report.refusals
    assert (tmp_path / ARCHIVE).is_file()
    expected = {word: int(owner != forgotten) for word, owner in owners.items()}
    check(expected)
    store.reindex(workspace, force=True)
    check(expected)


@pytest.mark.parametrize("refresh", [False, True], ids=["old-publication", "republished"])
def test_forget_tracks_archive_reassignment_only_when_published(tmp_path, refresh):
    catalog, owners = _identity_catalog(tmp_path, "anchor")
    _record_archive(tmp_path, catalog, owners)
    with Memory.from_workspace(tmp_path / "workspace", session_catalog=catalog) as memory:
        # The file, timestamp and bytes stay identical when the host changes its owner.
        catalog.record_archive(ARCHIVE, "target", session_key="agent:main:dm:willow942")
        path = f"sessions/{ARCHIVE}"
        if refresh:
            memory.store.reindex_sources(memory.workspace, sources=["sessions"], paths=[path])
        forget_memory_entries(
            config=memory.config,
            agent_id="main",
            session_ids=["target"],
            store=memory.store,
            origins=MemoryEntryOriginLedger(lambda _: memory.store.path),
        )
        assert _indexed_words(memory.store, owners) == {
            "willow942": 0,
            "cedar731": 1,
            "elm398": int(not refresh),
        }
        with closing(memory.store.connect()) as db:
            rows = db.execute(
                f"SELECT path, session_id FROM {INDEX_ARCHIVE_OWNERS_TABLE}"
            ).fetchall()
            assert rows == ([] if refresh else [(path, "anchor")])


def test_normal_refresh_backfills_legacy_archive_identity_and_removes_stale_owner(tmp_path):
    catalog, owners = _identity_catalog(tmp_path, "anchor")
    _record_archive(tmp_path, catalog, owners)
    root = tmp_path / "workspace"
    root.mkdir()
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    workspace = MemoryWorkspace(root, session_catalog=catalog)
    original = SQLiteMemoryStore(config, None)
    original.reindex(workspace)
    with closing(original.connect()) as db, db:
        db.execute(f"DROP TABLE {INDEX_ARCHIVE_OWNERS_TABLE}")

    store = SQLiteMemoryStore(config, None)
    store.reindex(workspace)
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT session_id FROM {INDEX_ARCHIVE_OWNERS_TABLE}").fetchall() == [
            ("anchor",)
        ]
    (tmp_path / ARCHIVE).unlink()
    store.reindex_sources(workspace, sources=["sessions"])
    with closing(store.connect()) as db:
        assert db.execute(f"SELECT * FROM {INDEX_ARCHIVE_OWNERS_TABLE}").fetchall() == []


def test_legacy_semantic_index_with_archive_still_allows_keyword_reads(tmp_path):
    catalog, owners = _identity_catalog(tmp_path, "anchor")
    _record_archive(tmp_path, catalog, owners)
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Remember juniper829.\n")
    with Memory.from_workspace(
        root, session_catalog=catalog, embedding_provider=FakeEmbeddingProvider(4)
    ) as original:
        # Simulate a vector publication created before archive ownership was persisted.
        with closing(original.store.connect()) as db, db:
            db.execute(f"DROP TABLE {INDEX_ARCHIVE_OWNERS_TABLE}")

    with Memory.from_workspace(root, session_catalog=catalog) as reader:
        assert [hit.path for hit in reader.store.search("juniper829")] == ["MEMORY.md"]
        assert [hit.path for hit in reader.store.search("elm398")] == [f"sessions/{ARCHIVE}"]


@pytest.mark.parametrize(
    ("index_agent", "forget_agent"), [("team.ops", "team-ops"), ("team-ops", "team.ops")]
)
def test_forget_preserves_live_and_archive_rows_for_colliding_catalog_agents(
    tmp_path, index_agent, forget_agent
):
    root = tmp_path / "workspace"
    config = MemoryConfig(root, agent_id=index_agent, flags=FeatureFlags(vector_search=False))
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", agent_id=index_agent)
    # Both agents map to the same catalog directory but own distinct origins.
    key = "agent:team-ops:dm:target"
    catalog.upsert_session(key, {"sessionId": "target", "chatType": "direct", "updatedAt": NOW})
    catalog.append_message(
        "target", {"role": "user", "content": "Live willow942."}, session_key=key, event_id="live"
    )
    (tmp_path / ARCHIVE).write_text(
        '{"type":"message","message":{"role":"user","content":"Archived elm398."}}\n'
    )
    catalog.record_archive(ARCHIVE, "target", session_key=key)

    with Memory.from_workspace(root, config=config, session_catalog=catalog) as memory:
        expected = {"willow942": 1, "elm398": 1}
        assert _indexed_words(memory.store, expected) == expected
        ledger = MemoryEntryOriginLedger(lambda _: memory.store.path)
        report = forget_memory_entries(
            config=config,
            agent_id=forget_agent,
            session_ids=["target"],
            store=memory.store,
            origins=ledger,
        )
        assert [t.session_id for t in ledger.list_session_tombstones(forget_agent)] == ["target"]
        assert _indexed_words(memory.store, expected) == expected
        assert report.artifacts["indexChunks"] == report.artifacts["indexSources"] == 0
        memory.store.reindex(memory.workspace, force=True)
        assert _indexed_words(memory.store, expected) == expected
