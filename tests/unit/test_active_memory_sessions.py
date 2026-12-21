"""Active Memory prompts are neither conversation sources nor search candidates."""
from __future__ import annotations

from dataclasses import replace
import json
import sqlite3

import pytest

from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.identity import INDEX_SOURCES_TABLE
from memory_remains.index.publication import PreparedChunk, PreparedIndexRevision, PreparedSource
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_corpus import MemoryRemainsSessionCorpus, is_memory_session_indexable
from memory_remains.session_visibility import (
    SessionVisibilityContext, SessionVisibilityPolicy, filter_memory_search_hits_by_session_visibility,
)
from memory_remains.workspace import MemoryWorkspace


RECALL_ID = "active-memory-x91-012abCde"
RECALL_KEY = "agent:main:direct:alice:active-memory:0123456789ab"
ORDINARY = "agent:main:direct:ordinary"
ARCHIVE = ".jsonl.reset.2026-08-09T00-00-00.000Z"
PROMPT = "Cobalt internal scheduling prompt"
FACT = "Cobalt account renewal"


@pytest.mark.parametrize("entry,archived,expected", [
    ({"sessionId": RECALL_ID}, None, False),
    ({"sessionId": RECALL_ID.upper()}, None, False),
    ({"sessionKey": RECALL_KEY}, None, False),
    ({"sessionKey": "\ufeff " + RECALL_KEY.upper() + "\n"}, None, False),
    ({"pluginOwnerId": "active-memory"}, None, False),
    ({}, RECALL_KEY, False),
    ({"sessionKey": None}, RECALL_KEY, False),
    ({"sessionKey": ORDINARY}, RECALL_KEY, True),
    ({"sessionKey": ""}, RECALL_KEY, True),
    ({"sessionId": RECALL_ID + "\n"}, None, True),
    ({"sessionId": "active-memory-\u212a-12345678"}, None, True),
    ({"sessionId": "active-memory--12345678"}, None, True),
    ({"sessionId": "active-memory-xx-1234567g"}, None, True),
    ({"sessionId": RECALL_ID + "0"}, None, True),
    ({"sessionId": "ordinary-" + RECALL_ID}, None, True),
    ({"sessionKey": RECALL_KEY + ":child"}, None, True),
    ({"sessionKey": RECALL_KEY[:-1]}, None, True),
    ({"sessionKey": "agent:main:explicit:active-memory-notes"}, None, True),
    ({"pluginOwnerId": "ACTIVE-MEMORY"}, None, True),
    ({"pluginOwnerId": "other-plugin"}, None, True),
    ({"sessionKind": "subagent"}, None, True),
    ({"sessionKind": "heartbeat"}, None, False),
    ({"generatedByCronRun": True}, None, False),
    ({"lineProvenance": [{"originClass": "system"}]}, None, False),
])
def test_admission(entry, archived, expected):
    assert is_memory_session_indexable(entry, archived) is expected


def _event(text):
    return {"type": "message", "message": {
        "role": "user", "content": text, "__openclaw": {"senderIsOwner": True},
    }}


def _session(catalog, key, session_id, text=PROMPT, *, known=True, plugin=None):
    entry = {"sessionId": session_id, "chatType": "direct"}
    if plugin:
        entry["pluginOwnerId"] = plugin
    catalog.upsert_session(key, entry, provenance_known=known)
    catalog.append_events(session_id, [_event(text)])


def _archive(catalog, name, identity, key, text=PROMPT):
    path = catalog.store_path.parent / (name + ARCHIVE)
    path.write_text(json.dumps(_event(text)) + "\n", encoding="utf-8")
    catalog.record_archive(path.name, identity, session_key=key, path=path)
    return path


class _Provider:
    provider_id = "fixture"
    model = "local"
    dimensions = 2

    def __init__(self):
        self.documents = []

    def embed_query(self, query):
        return [1.0, 0.0]

    def embed_documents(self, texts):
        self.documents.extend(texts)
        return [[1.0, 0.0] for _ in texts]


def _setup(tmp_path, provider=None, *, text=True):
    state = tmp_path / "state"
    locator = state / "agents/main/sessions/sessions.json"
    locator.parent.mkdir(parents=True)
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite", store_path=locator, clock_ms=lambda: 1000)
    root = tmp_path / "workspace"
    root.mkdir()
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(
        vector_search=provider is not None, text_search=text, mmr=False, temporal_decay=False,
    ))
    workspace = MemoryWorkspace(root, session_catalog=catalog)
    store = SQLiteMemoryStore(config, provider)
    store.bind_session_catalog(workspace)
    return catalog, workspace, store


def _paths(rows):
    return {(row.source, row.path) for row in rows}


@pytest.mark.parametrize("mode", ["id", "key", "plugin", "archive-key", "archive-id", "unknown-archive-id"])
def test_prompt_never_reaches_projection_embedding_or_reopened_index(tmp_path, monkeypatch, mode):
    provider = _Provider()
    catalog, workspace, store = _setup(tmp_path, provider)
    corpus = MemoryRemainsSessionCorpus(tmp_path / "state", catalog=catalog)
    _session(catalog, ORDINARY, "ordinary", FACT)
    identity = RECALL_ID if mode.endswith("id") else "opaque"
    if mode == "unknown-archive-id":
        path = catalog.store_path.parent / (RECALL_ID + ARCHIVE)
        path.write_text(json.dumps(_event(PROMPT)) + "\n", encoding="utf-8")
    elif mode.startswith("archive"):
        _archive(catalog, "opaque-file", identity, RECALL_KEY if mode == "archive-key" else ORDINARY)
    else:
        _session(catalog, RECALL_KEY if mode == "key" else "agent:main:direct:other", identity,
                 plugin="active-memory" if mode == "plugin" else None)
    assert len(corpus.discover_entries()) == 2
    read = catalog.read_transcript

    def observe(session_id, **options):
        assert session_id == "ordinary"
        return read(session_id, **options)

    monkeypatch.setattr(catalog, "read_transcript", observe)
    assert [file.session_id for file in corpus.discover_files()] == ["ordinary"]
    store.reindex(workspace)
    assert provider.documents and all(PROMPT not in text for text in provider.documents)
    for reader in (store, SQLiteMemoryStore(store.config, provider)):
        assert _paths(reader.search("cobalt")) == {("sessions", "sessions/main/ordinary.jsonl")}
        with reader.connect() as db:
            assert db.execute("SELECT path FROM chunks").fetchall() == [("sessions/main/ordinary.jsonl",)]


@pytest.mark.parametrize("mode", ["id", "key", "plugin", "filename"])
def test_standalone_file_store_excludes_helpers_without_editing_files(tmp_path, mode):
    corpus = MemoryRemainsSessionCorpus(tmp_path)
    corpus.sessions_dir.mkdir(parents=True)
    key = RECALL_KEY if mode == "key" else "agent:main:worker"
    name = (RECALL_ID if mode == "filename" else "worker") + ".jsonl"
    row = {"sessionFile": name, "sessionId": RECALL_ID if mode == "id" else "worker"}
    if mode == "plugin":
        row["pluginOwnerId"] = "active-memory"
    (corpus.sessions_dir / "sessions.json").write_text(json.dumps({
        key: row, ORDINARY: {"sessionFile": "ordinary.jsonl"},
    }), encoding="utf-8")
    for filename in (name, "ordinary.jsonl"):
        (corpus.sessions_dir / filename).write_text(json.dumps(_event(PROMPT)), encoding="utf-8")
    assert [file.session_key for file in corpus.discover_files()] == [ORDINARY]
    assert PROMPT in (corpus.sessions_dir / name).read_text(encoding="utf-8")


def _legacy(store, rows, *, archive_owner=None):
    """Publish real sources and chunks as an older SDK could, bypassing fresh admission."""
    vector = store.embeddings is not None
    model = store._index_provider()["model"] if vector else "fts-only"
    prepared = []
    for index, (source, path, count, prompt) in enumerate(rows):
        chunks = tuple(PreparedChunk(
            f"legacy-{index}-{line}", path, source, line, line,
            "Cobalt cobalt cobalt " + PROMPT if prompt else FACT,
            ([1, 0] if prompt else [0.8, 0.6]) if vector else [], "hash", model, 1,
        ) for line in range(1, count + 1))
        prepared.append(PreparedSource(path, source, "hash", 1, count, chunks,
                                       archive_session_id=archive_owner if ARCHIVE in path else None))
    meta = store._build_index_meta(2 if vector else None, provider=store._index_provider(),
                                   provider_key=store._provider_key())
    store.publish_prepared_index(PreparedIndexRevision(
        tuple(prepared), json.dumps(meta), workspace=str(store.config.workspace_dir),
    ), store.index_revision())


@pytest.mark.parametrize("mode", ["keyword", "vector", "hybrid"])
def test_prior_prompts_are_removed_before_candidate_limits_and_path_ranking(tmp_path, mode):
    provider = _Provider() if mode != "keyword" else None
    catalog, workspace, store = _setup(tmp_path, provider, text=mode != "vector")
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, RECALL_KEY, "recall-key")
    _session(catalog, "agent:main:worker", "recall-plugin", plugin="active-memory")
    archive = _archive(catalog, "archived", "prior-generation", RECALL_KEY)
    hidden = [
        "sessions/main/recall-key.jsonl", "sessions/main/recall-plugin.jsonl",
        "sessions/main/recall-key", "sessions/main/" + archive.name,
        f"sessions/main/{RECALL_ID}", f"sessions/main/{RECALL_ID}.jsonl",
        f"sessions/main/{RECALL_ID}{ARCHIVE}.{'a' * 32}.zst",
        f"sessions/main/{RECALL_ID}.jsonl.deleted.2026-08-09T00-00-00.000Z",
        f"sessions\\main\\{RECALL_ID}.jsonl",
    ]
    visible = {("sessions", "sessions/main/ordinary.jsonl"), ("memory", hidden[0]),
               ("sessions", "sessions/main/unidentified" + ARCHIVE)}
    _legacy(store, [("sessions", path, 201 if i == 0 else 1, True) for i, path in enumerate(hidden)]
            + [(source, path, 1, False) for source, path in sorted(visible)])
    reader = SQLiteMemoryStore(store.config, provider)
    reader.bind_session_catalog(workspace)
    partials = []
    results = reader.search("cobalt", max_results=3, on_partial_results=partials.append)
    assert _paths(results) == visible
    assert all(_paths(batch or []) <= visible for batch in partials)
    assert all(PROMPT not in row.snippet for row in results)
    assert _paths(reader.search_path_candidates(hidden[0], limit=1)) == {("memory", hidden[0])}
    for path in hidden:
        matches = reader.search_path_candidates(path, limit=1, sources={"sessions"})
        assert all(item.path not in hidden for item in matches)
    if provider:
        assert _paths(reader.search_vector_candidates([1.0, 0.0], limit=3)) == visible
        assert reader.search_vector_candidates([1.0, 0.0], candidate_ids=["legacy-0-1"], limit=1) == []
        assert not provider.documents
    with reader.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM chunks WHERE source='sessions' AND path=?",
                          (hidden[0],)).fetchone()[0] == 201
    reader.reindex(workspace)
    with reader.connect() as db:
        assert db.execute("SELECT path FROM chunks").fetchall() == [("sessions/main/ordinary.jsonl",)]
    assert catalog.read_transcript("recall-key") is not None and PROMPT in archive.read_text(encoding="utf-8")


def test_session_generation_owns_metadata_across_same_id_updates_and_migration(tmp_path):
    catalog, workspace, store = _setup(tmp_path)
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, "agent:main:other", "other-plugin", FACT, plugin="other-plugin")
    _session(catalog, "agent:main:migrated", "unknown", FACT, known=False, plugin="active-memory")
    _session(catalog, "agent:main:worker", "worker", plugin="active-memory")
    catalog.upsert_session("agent:main:worker", {"sessionId": "worker"})
    assert "pluginOwnerId" not in catalog.snapshot().entries["agent:main:worker"]
    historical = _archive(catalog, "historical", "worker", "agent:main:worker", FACT)
    _archive(catalog, "helper", "ordinary", RECALL_KEY)
    visible = {("sessions", "sessions/main/" + item) for item in (
        "ordinary.jsonl", "other-plugin.jsonl", "unknown.jsonl", historical.name,
    )}
    _legacy(store, [("sessions", "sessions/main/worker.jsonl", 1, True)]
            + [(source, path, 1, False) for source, path in sorted(visible)])
    assert _paths(store.search("cobalt")) == visible
    store.reindex(workspace)
    assert _paths(store.search("cobalt")) == visible
    memory = Memory.from_workspace(workspace.root, config=store.config, session_catalog=catalog,
                                   initialize=False, reindex=False)
    hits = memory.search("cobalt", corpus="sessions", agent_session_key=ORDINARY)["results"]
    assert {("sessions", hit["path"]) for hit in hits} == visible


@pytest.mark.parametrize("mode", ["keyword", "vector", "hybrid"])
def test_empty_transcript_preserves_file_results_without_catalog_access(tmp_path, monkeypatch, mode):
    provider = _Provider() if mode != "keyword" else None
    catalog, _, store = _setup(tmp_path, provider, text=mode != "vector")
    empty_path = "sessions/main/cobalt.jsonl"
    note = "memory/cobalt.md"
    _legacy(store, [("sessions", empty_path, 0, False), ("memory", note, 1, False)])
    with store.connect() as db:
        assert db.execute(
            f"SELECT chunk_count FROM {INDEX_SOURCES_TABLE} WHERE source='sessions'"
        ).fetchall() == [(0,)]
        assert db.execute("SELECT path FROM paths_fts WHERE source='sessions'").fetchall() == [(empty_path,)]

    def unavailable():
        pytest.fail("An empty transcript does not require a catalog lookup")

    monkeypatch.setattr(catalog, "_connect", unavailable)
    assert _paths(store.search("cobalt")) == {("memory", note)}
    assert _paths(store.search_path_candidates("cobalt", limit=1)) == {("memory", note)}
    assert not store.search_path_candidates(empty_path, limit=1, sources={"sessions"})
    if provider:
        assert _paths(store.search_vector_candidates([1, 0], limit=1)) == {("memory", note)}


def test_autocommit_path_read_cannot_admit_new_prompt_after_empty_snapshot(tmp_path, monkeypatch):
    catalog, _, store = _setup(tmp_path)
    _session(catalog, RECALL_KEY, "worker")
    path = "sessions/main/worker.jsonl"
    _legacy(store, [("sessions", path, 0, False)])
    query = store._query_path_hits
    published = []

    def publish_then_read(db, *args, **kwargs):
        assert not db.in_transaction
        _legacy(store, [("sessions", path, 1, True)])
        published.append(store.index_revision())
        return query(db, *args, **kwargs)

    monkeypatch.setattr(store, "_query_path_hits", publish_then_read)
    with store.connect() as db:
        assert not store.search_path_candidates(path, limit=1, db=db)
        assert db.execute("SELECT path FROM chunks").fetchall() == [(path,)]
    assert published == [store.index_revision()]


def test_identity_read_errors_do_not_admit_old_prompt_or_break_memory_only(tmp_path, monkeypatch):
    catalog, _, store = _setup(tmp_path)
    _session(catalog, RECALL_KEY, "worker")
    _legacy(store, [("sessions", "sessions/main/worker.jsonl", 1, True), ("memory", "MEMORY.md", 1, False)])

    def unavailable():
        raise sqlite3.OperationalError("session identity unavailable")

    monkeypatch.setattr(catalog, "_connect", unavailable)
    assert _paths(store.search("cobalt", sources={"memory"})) == {("memory", "MEMORY.md")}
    with pytest.raises(sqlite3.OperationalError, match="session identity unavailable"):
        store.search("cobalt", sources={"sessions"})


def test_query_embedding_may_change_ownership_after_partial_results(tmp_path, monkeypatch):
    provider = _Provider()
    catalog, _, store = _setup(tmp_path, provider)
    _session(catalog, ORDINARY, "worker")
    _legacy(store, [("sessions", "sessions/main/worker.jsonl", 1, True), ("memory", "MEMORY.md", 1, False)])

    def update(_query):
        catalog.upsert_session(ORDINARY, {"sessionId": "worker", "pluginOwnerId": "active-memory"})
        return [1.0, 0.0]

    monkeypatch.setattr(provider, "embed_query", update)
    partials = []
    assert _paths(store.search("cobalt", on_partial_results=partials.append)) == {("memory", "MEMORY.md")}
    assert any(partials) and all(_paths(batch or []) <= {("memory", "MEMORY.md")} for batch in partials)


def test_direct_reindex_remembers_the_source_owner_during_ordinary_use(tmp_path):
    catalog, workspace, bound = _setup(tmp_path)
    _session(catalog, ORDINARY, "worker")
    store = SQLiteMemoryStore(bound.config, None)
    store.reindex(workspace)
    assert store.search("cobalt")
    catalog.upsert_session(ORDINARY, {"sessionId": "worker", "pluginOwnerId": "active-memory"})
    assert not store.search("cobalt")
    catalog.upsert_session(ORDINARY, {"sessionId": "replacement"})
    assert not store.search("cobalt")
    assert not store.search_path_candidates("worker.jsonl", limit=1)


def test_unpublished_legacy_chunk_cannot_bypass_known_owner(tmp_path):
    catalog, _, store = _setup(tmp_path)
    _session(catalog, RECALL_KEY, "worker")
    _legacy(store, [("sessions", "sessions/main/worker.jsonl", 1, True)])
    with store.connect() as db:
        db.execute(f"DELETE FROM {INDEX_SOURCES_TABLE}")
        assert db.execute("SELECT COUNT(*) FROM chunks").fetchone() == (1,)
    assert not store.search("cobalt")
    assert not store.search_path_candidates("worker.jsonl", limit=1)


def test_bound_file_store_classifies_legacy_rows_and_reports_unreadable_metadata(tmp_path):
    catalog, workspace, bound = _setup(tmp_path)
    file_workspace = MemoryWorkspace(workspace.root, openclaw_state_dir=tmp_path / "state")
    locator = catalog.store_path
    locator.write_text(json.dumps({ORDINARY: {"sessionFile": "opaque.jsonl"}}), encoding="utf-8")
    store = SQLiteMemoryStore(bound.config, None)
    store.bind_session_catalog(file_workspace)
    _legacy(store, [("sessions", "sessions/main/opaque.jsonl", 1, True),
                    ("memory", "MEMORY.md", 1, False)])
    assert len(store.search("cobalt")) == 2
    locator.write_text(json.dumps({RECALL_KEY: {"sessionFile": "opaque.jsonl"}}), encoding="utf-8")
    assert _paths(store.search("cobalt")) == {("memory", "MEMORY.md")}
    locator.write_text("{", encoding="utf-8")
    assert _paths(store.search("cobalt", sources={"memory"})) == {("memory", "MEMORY.md")}
    with pytest.raises(json.JSONDecodeError):
        store.search("cobalt")


def test_failed_refresh_preserves_the_generation_without_serving_helper_rows(tmp_path, monkeypatch):
    provider = _Provider()
    catalog, workspace, store = _setup(tmp_path, provider)
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, RECALL_KEY, "worker")
    _legacy(store, [("sessions", "sessions/main/worker.jsonl", 1, True),
                    ("sessions", "sessions/main/ordinary.jsonl", 1, False)])
    revision = store.index_revision()

    def fail(texts):
        assert texts and all(PROMPT not in text for text in texts)
        raise ValueError("fixture unavailable")

    monkeypatch.setattr(provider, "embed_documents", fail)
    with pytest.raises(ValueError, match="fixture unavailable"):
        store.reindex(workspace, force=True)
    assert store.index_revision() == revision
    assert _paths(store.search("cobalt")) == {("sessions", "sessions/main/ordinary.jsonl")}


def test_custom_visibility_checks_exact_owner_and_live_archive_generations():
    rows = [{"source": "sessions", "path": "sessions/main/" + name, "endLine": 1} for name in (
        "ordinary.jsonl", "worker" + ARCHIVE, "ordinary" + ARCHIVE, "worker.jsonl",
    )]
    catalog = {
        ORDINARY: {"sessionId": "ordinary"},
        "agent:main:worker": {"sessionId": "worker", "pluginOwnerId": "active-memory"},
    }
    archives = [
        {"archiveName": "ordinary" + ARCHIVE, "sessionId": "ordinary", "sessionKey": RECALL_KEY},
        {"archiveName": "worker" + ARCHIVE, "sessionId": "worker", "sessionKey": ORDINARY},
    ]
    context = SessionVisibilityContext(load_catalog=lambda: catalog, load_archives=lambda *_: archives)
    assert filter_memory_search_hits_by_session_visibility(
        rows, context=context, agent_id="main", trusted_agent_scope=True,
    ) == rows[:2]


def test_visibility_rejects_untrusted_results_and_preserves_recall_requester(tmp_path):
    catalog, _, _ = _setup(tmp_path)
    anchor = "agent:main:direct:alice"
    _session(catalog, anchor, "anchor", FACT)
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, RECALL_KEY, "key")
    _session(catalog, "agent:main:worker", "worker", plugin="active-memory")
    catalog.upsert_session("agent:main:worker", {"sessionId": "worker", "chatType": "direct"})
    archive = _archive(catalog, "opaque", "prior", RECALL_KEY)
    rows = [{"source": "sessions", "path": "sessions/main/" + name, "endLine": 1} for name in (
        "ordinary.jsonl", "key.jsonl", "worker.jsonl", RECALL_ID + ".jsonl", archive.name,
    )]
    context = SessionVisibilityContext.from_catalog(catalog)
    assert filter_memory_search_hits_by_session_visibility(
        rows, context=context, agent_id="main", trusted_agent_scope=True,
    ) == rows[:1]
    assert filter_memory_search_hits_by_session_visibility(
        rows, context=context, agent_id="main", requester_session_key=RECALL_KEY,
        conversation_recall={"anchorSessionKey": anchor, "scope": "same-agent-private", "corpus": "sessions"},
    ) == rows[:1]


@pytest.mark.parametrize("mode", [
    "later-key", "earlier-key", "retained-key", "retained-ordinary", "plugin-update", "plugin-retain",
    "key-legacy", "plugin-legacy", "ordinary-legacy",
])
def test_conflicting_owners_and_extensionless_dotted_ids(tmp_path, mode):
    catalog, workspace, store = _setup(tmp_path)
    peer = "agent:main:worker"
    identity = "opaque.worker"
    session = {"sessionId": identity}
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, RECALL_KEY if mode in {"earlier-key", "retained-ordinary", "key-legacy"} else peer,
             identity, FACT if mode == "ordinary-legacy" else PROMPT,
             plugin="active-memory" if mode.startswith("plugin") else None)
    if mode == "later-key":
        catalog.upsert_session(RECALL_KEY, session)
    elif mode == "earlier-key":
        catalog.upsert_session(peer, session)
    elif mode == "plugin-update":
        catalog.upsert_session(peer, {**session, "pluginOwnerId": "other-plugin"})
    elif mode in {"retained-key", "retained-ordinary", "plugin-retain"}:
        catalog.retain_transcript(RECALL_KEY if mode == "retained-key" else peer, session, provenance_known=True)
    path = "sessions/main/" + identity + ("" if mode.endswith("-legacy") else ".jsonl")
    control = ("sessions", "sessions/main/ordinary.jsonl")
    _legacy(store, [("sessions", path, 1, mode != "ordinary-legacy"), (*control, 1, False)])
    reopened = MemorySessionCatalog(catalog.path, store_path=catalog.store_path)
    with Memory.from_workspace(workspace.root, config=store.config, session_catalog=reopened,
                               initialize=False, reindex=False) as memory:
        for fresh in (False, True):
            if fresh:
                memory.store.reindex(memory.workspace)
            observed = _paths(memory.store.search("cobalt"))
            if mode == "ordinary-legacy":
                assert observed == {control, ("sessions", path + (".jsonl" if fresh else ""))}
            else:
                assert observed == {control}
            hits = memory.search("cobalt", corpus="sessions", agent_session_key=ORDINARY)["results"]
            assert control[1] in {row["path"] for row in hits}
            assert all(PROMPT not in row["snippet"] for row in hits)


@pytest.mark.parametrize("change", ["none", "key", "retained", "plugin"])
def test_scoped_grant_cannot_override_helper_ownership_changed_by_the_callback(tmp_path, change):
    catalog, workspace, store = _setup(tmp_path)
    writer = MemorySessionCatalog(catalog.path, store_path=catalog.store_path)
    peer = "agent:main:direct:worker"
    _session(catalog, ORDINARY, "ordinary", FACT)
    _session(catalog, peer, "opaque", FACT if change == "none" else PROMPT)
    store.reindex(workspace)
    calls = []

    def grant(_, key):
        if key != peer:
            return None
        calls.append(key)
        if change == "plugin":
            writer.upsert_session(peer, {"sessionId": "opaque", "pluginOwnerId": "active-memory"})
        elif change == "key":
            writer.upsert_session(RECALL_KEY, {"sessionId": "opaque"})
        elif change == "retained":
            writer.retain_transcript(RECALL_KEY, {"sessionId": "opaque"}, provenance_known=True)
        return "opaque"

    context = SessionVisibilityContext.from_catalog(catalog, SessionVisibilityPolicy(visibility="self"))
    with Memory.from_workspace(workspace.root, config=store.config, session_catalog=catalog, initialize=False,
                               session_visibility=replace(context, scoped_access=grant), reindex=False) as memory:
        for _ in range(2):
            hits = memory.search("cobalt", corpus="sessions", agent_session_key=ORDINARY)["results"]
            assert calls
            assert any(hit["path"].endswith("/opaque.jsonl") for hit in hits) == (change == "none")
            assert any(hit["path"].endswith("/ordinary.jsonl") for hit in hits)


@pytest.mark.parametrize("indexed_owner", [False, True], ids=["pre-owner-table", "published-owner"])
@pytest.mark.parametrize("replace_bytes", [False, True], ids=["reused", "replaced"])
@pytest.mark.parametrize("identity,key", [("opaque", RECALL_KEY), (RECALL_ID, ORDINARY)])
def test_reopening_legacy_archive_cannot_discard_its_recall_owner(tmp_path, identity, key, replace_bytes, indexed_owner):
    catalog, workspace, store = _setup(tmp_path)
    _session(catalog, ORDINARY, "ordinary", FACT)
    worker = "agent:main:worker"
    _session(catalog, worker, "opaque", FACT)
    archive = _archive(catalog, "bounded", identity, key)
    hidden = "sessions/main/" + archive.name
    control = "sessions/main/ordinary.jsonl"
    _legacy(store, [("sessions", hidden, 1, True), ("sessions", control, 1, False)],
            archive_owner=identity if indexed_owner else None)
    if replace_bytes:
        archive.write_text(json.dumps(_event(FACT)) + "\n", encoding="utf-8")
    content = archive.read_bytes()
    original = catalog.snapshot()
    writer = MemorySessionCatalog(catalog.path, store_path=catalog.store_path)
    with pytest.raises(ValueError, match="Active Memory"):
        writer.record_archive(archive.name, "new", session_key=worker, path=archive)
    assert catalog.snapshot() == original
    assert archive.read_bytes() == content
    reopened = MemorySessionCatalog(catalog.path, store_path=catalog.store_path)
    with Memory.from_workspace(workspace.root, config=store.config, session_catalog=reopened,
                               initialize=False, reindex=False) as memory:
        for fresh in (False, True):
            if fresh:
                memory.store.reindex(memory.workspace)
            rows = memory.store.search("cobalt", sources={"sessions"})
            assert not memory.store.search_path_candidates(hidden, limit=1)
            assert control in {row.path for row in rows}
            assert all(row.path != hidden and PROMPT not in row.snippet for row in rows)
            hits = memory.search("cobalt", corpus="sessions", agent_session_key=ORDINARY)["results"]
            assert control in {row["path"] for row in hits}
            assert all(row["path"] != hidden and PROMPT not in row["snippet"] for row in hits)


def test_archive_recall_owner_protection_is_per_agent_and_name(tmp_path):
    catalog, workspace, store = _setup(tmp_path)
    _session(catalog, ORDINARY, "ordinary", FACT)
    archive = _archive(catalog, "prior", "opaque", ORDINARY)
    catalog.record_archive(archive.name, "opaque", session_key=RECALL_KEY)
    catalog.record_archive(archive.name, "opaque", session_key=RECALL_KEY, path=archive)
    with pytest.raises(ValueError, match="Active Memory"):
        catalog.record_archive(archive.name, "opaque")
    with pytest.raises(ValueError, match="Active Memory"):
        catalog.record_archive(archive.name, "opaque", session_key=ORDINARY, path=tmp_path / archive.name)
    peer = MemorySessionCatalog(catalog.path, agent_id="other", store_path=tmp_path / "other/sessions.json")
    peer.record_archive(archive.name, "peer")
    assert peer.archive_session_ids() == {archive.name: "peer"}
    replacement = _archive(catalog, "replacement", "opaque", ORDINARY, FACT)
    store.reindex(workspace)
    rows = store.search("cobalt")
    assert any(row.path.endswith("/" + replacement.name) for row in rows)
    assert all(PROMPT not in row.snippet for row in rows)


def test_changed_ordinary_archive_binding_hides_the_previous_generation_until_reindexed(tmp_path):
    catalog, workspace, store = _setup(tmp_path)
    _session(catalog, ORDINARY, "ordinary", FACT)
    archive = _archive(catalog, "shared", "former", "agent:main:legacy")
    path = "sessions/main/" + archive.name
    _legacy(store, [("sessions", path, 1, True)], archive_owner="former")
    archive.write_text(json.dumps(_event(FACT)) + "\n", encoding="utf-8")
    catalog.record_archive(archive.name, "new", session_key=ORDINARY, path=archive)
    assert not store.search("cobalt")
    assert not store.search_path_candidates(path, limit=1)
    store.reindex(workspace)
    rows = store.search("cobalt")
    assert any(row.path == path for row in rows)
    assert all(PROMPT not in row.snippet for row in rows)


@pytest.mark.parametrize("owner,visible", [(RECALL_ID, False), ("prior-owner", False), ("historical", True)])
def test_archive_without_current_catalog_metadata_uses_surviving_index_evidence(tmp_path, owner, visible):
    catalog, workspace, store = _setup(tmp_path)
    _session(catalog, ORDINARY, "ordinary", FACT)
    path = "sessions/main/historical" + ARCHIVE
    _legacy(store, [("sessions", path, 1, not visible), ("sessions", "sessions/main/ordinary.jsonl", 1, False)],
            archive_owner=owner)
    if owner == RECALL_ID:
        # A raw reader can recognize the published recall ID even without a catalog.
        raw = SQLiteMemoryStore(store.config, None)
        assert not raw.search_path_candidates(path, limit=1)
        assert all(PROMPT not in row.snippet for row in raw.search("cobalt"))
    with Memory.from_workspace(workspace.root, config=store.config, session_catalog=catalog,
                               initialize=False, reindex=False) as memory:
        hits = memory.search("cobalt", corpus="sessions", agent_session_key=ORDINARY)["results"]
        assert any(hit["path"] == path for hit in hits) == visible
        assert any(hit["path"].endswith("/ordinary.jsonl") for hit in hits)
        assert all(PROMPT not in row["snippet"] for row in hits)
