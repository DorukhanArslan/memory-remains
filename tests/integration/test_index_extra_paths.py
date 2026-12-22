"""An index root is an independent host grant for Markdown search."""

from dataclasses import replace
import os

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.config import MemoryIndexRoot
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.index.identity import resolve_configured_scope_hash
from memory_remains.index.sqlite_store import (
    MemoryIndexRequiresFullReindexError,
    MemoryIndexSourceChangedError,
    SQLiteMemoryStore,
)
from memory_remains.tools.common import MemoryToolError
from memory_remains.tools.get_factory import create_memory_get_tool
from memory_remains.tools.memory_search import memory_search
from memory_remains.tools.search_factory import create_memory_search_tool
from memory_remains.workspace import MemoryWorkspace

NOTE = "../notes/team/ref.md"
WORD = "OrchidEmerald"
LOCAL = "memory/local.md"


def _setup(tmp_path, *, vector=False, text=True):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / LOCAL).write_text("LocalCobalt")
    notes = tmp_path / "notes"
    note = notes / "team/ref.md"
    note.parent.mkdir(parents=True)
    note.write_text(WORD)
    (notes / "other.md").write_text("ConfidentialCitrine")
    (notes / "team/image.png").write_bytes(b"Not text")
    (notes / "team/link.md").symlink_to(notes / "other.md")
    config = MemoryConfig(
        root, search_min_score=0,
        flags=FeatureFlags(vector_search=vector, text_search=text),
        index_extra_paths=[{"path": "../notes", "pattern": "team/*.md"}],
    )
    return config, note


def _open(config, *, provider=None, reindex=True):
    return Memory.from_workspace(
        config.workspace_dir, config=config, initialize=False,
        embedding_provider=provider, reindex=reindex,
    )


def _assert_tables(store, expected):
    published = store.read_published_index()
    for name in ("sources", "chunks", "fts", "paths"):
        assert {item["path"] for item in published[name]} == expected, name


def test_extra_grants_control_indexing_without_implying_file_reads(tmp_path):
    config, note = _setup(tmp_path, vector=True)
    sent = []

    class Provider(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            sent.extend(texts)
            return super().embed_documents(texts)

    with _open(config, provider=Provider()) as memory:
        assert set(sent) == {WORD, "LocalCobalt"}
        _assert_tables(memory.store, {NOTE, LOCAL})
        tool = create_memory_search_tool(config, memory.store, dreaming_enabled=False)
        assert "configured extra paths" in tool.description
        result = tool.execute("search", {"query": WORD})["details"]["results"]
        hit, = (row for row in result if row["path"] == NOTE)
        assert hit["provenance"]["originClass"] == "untrusted"
        assert hit["citation"] == NOTE + "#L1"
        assert hit["source"] == "memory"
        assert WORD in hit["snippet"]
        request = {"path": str(note)}
        get = create_memory_get_tool(config)
        assert get.execute("get", request)["details"]["code"] == "MEMORY_PATH_NOT_ALLOWED"
        permitted = create_memory_get_tool(config, extra_paths=[note])
        assert permitted.execute("get", request)["details"]["text"] == WORD
        assert memory.store.index_identity() == {"status": "valid"}
        assert memory.store.read_index_meta()["scopeHash"] == resolve_configured_scope_hash(
            extra_paths=config.index_extra_paths
        )


@pytest.mark.parametrize("vector", [False, True])
@pytest.mark.parametrize("change", ["remove", "narrow", "move"])
def test_changed_scope_pauses_every_search_surface_and_requires_full_rebuild(tmp_path, vector, change):
    config, note = _setup(tmp_path, vector=vector)
    provider = FakeEmbeddingProvider() if vector else None
    replacement = {
        "remove": (),
        "narrow": [{"path": "../notes", "pattern": "team/other*.md"}],
        "move": [tmp_path / "absent"],
    }[change]
    revoked = replace(config, index_extra_paths=replacement)
    with _open(config, provider=provider) as memory:
        assert memory.store.search_path_candidates("ref.md", limit=1)[0].path == NOTE
        if provider:
            query = provider.embed_query(WORD)
            assert NOTE in {r.path for r in memory.store.search_vector_candidates(query, limit=5)}
        initial = memory.store.read_published_index()
        with _open(revoked, provider=provider, reindex=False) as disabled:
            store = disabled.store
            assert store.index_identity()["code"] == "scope"
            partial = []
            assert store.search(WORD, on_partial_results=partial.append) == []
            assert partial == [None]
            assert not store.search_memory_keywords(WORD)
            assert not store.search_path_candidates("ref.md", limit=1)
            if provider:
                assert not store.search_vector_candidates(query, limit=5)
            with pytest.raises(MemoryIndexRequiresFullReindexError):
                store.reindex_sources(disabled.workspace, sources={"memory"})
            assert store.read_published_index() == initial
            store.reindex(disabled.workspace)
            _assert_tables(store, {LOCAL})
            assert store.index_identity() == {"status": "valid"}
            assert not store.search_memory_keywords(WORD)
        assert memory.store.index_identity()["code"] == "scope"
        assert memory.store.search(WORD) == []
        assert note.read_text() == WORD


def test_read_only_keyword_reopen_never_borrows_a_broader_semantic_index(tmp_path):
    config, _ = _setup(tmp_path, vector=True)
    with _open(config, provider=FakeEmbeddingProvider()) as original:
        index = original.store.read_published_index()
    with _open(replace(config, flags=None), reindex=False) as matching:
        assert [hit.path for hit in matching.store.search(WORD)] == [NOTE]
    with _open(replace(config, flags=None, index_extra_paths=())) as narrower:
        assert narrower.store.index_identity()["code"] == "scope"
        assert not narrower.store.search(WORD)
        assert narrower.store.read_published_index() == index


@pytest.mark.parametrize("vector,text", [(True, False), (True, True), (False, True)])
def test_evergreen_changes_ranking_after_reopen_without_a_rebuild(tmp_path, vector, text):
    config, note = _setup(tmp_path, vector=vector, text=text)
    provider = FakeEmbeddingProvider() if vector else None
    os.utime(note, (1_600_000_000, 1_600_000_000))

    def score(store):
        return next(hit.score for hit in store.search(WORD) if hit.path == NOTE)

    with _open(config, provider=provider) as memory:
        old = score(memory.store)
        before = memory.store.read_published_index()
    policy = replace(config.index_extra_paths[0], evergreen=True)
    with _open(replace(config, index_extra_paths=[policy]), provider=provider, reindex=False) as memory:
        assert memory.store.index_identity() == {"status": "valid"}
        assert score(memory.store) > old
        assert memory.store.read_published_index() == before


def test_extra_metadata_edit_and_selected_refresh_track_only_granted_paths(tmp_path):
    config, note = _setup(tmp_path)
    os.utime(note, (1_600_000_000, 1_600_000_000))
    with _open(config) as memory:
        store = memory.store
        options = dict(workspace=memory.workspace, sources={"memory"}, paths=[NOTE])
        old, = store.search(WORD)
        (config.workspace_dir / LOCAL).write_text("PendingLocalEdit")
        os.utime(note, None)
        assert store.reindex_sources(**options) == 1
        new, = store.search(WORD)
        assert new.score > old.score
        assert store.search("LocalCobalt")
        assert not store.search("PendingLocalEdit")
        note.write_text("ExtraRevision")
        store.reindex_sources(**options)
        assert store.search("ExtraRevision") and not store.search(WORD)
        note.unlink()
        assert store.reindex_sources(**options) == 0
        _assert_tables(store, {LOCAL})


@pytest.mark.parametrize("path", ["../notes/other.md", "../private.md", "../workspace/../notes/team/ref.md"])
def test_parent_traversal_is_limited_to_canonical_granted_names(tmp_path, path):
    config, _ = _setup(tmp_path)
    with _open(config) as memory, pytest.raises(ValueError, match="canonical"):
        memory.store.reindex_sources(memory.workspace, sources={"memory"}, paths=[path])


@pytest.mark.parametrize("alias", ["missing", "symlink", "ancestor", "hardlink"])
def test_no_cached_extra_hits_after_losing_the_live_path(tmp_path, alias):
    config, note = _setup(tmp_path, vector=True)
    provider = FakeEmbeddingProvider()
    with _open(config, provider=provider) as memory:
        store = memory.store
        if alias == "ancestor":
            note.parent.rename(tmp_path / "relocated")
            note.parent.symlink_to(tmp_path / "relocated", target_is_directory=True)
        elif alias == "hardlink":
            (tmp_path / "alias").hardlink_to(note)
        else:
            note.unlink()
            if alias == "symlink":
                note.symlink_to(tmp_path / "notes/other.md")
        assert not store.search_memory_keywords(WORD)
        assert not store.search_path_candidates("ref.md", limit=5)
        partial = []
        hits = store.search(WORD, on_partial_results=partial.append)
        assert all(hit.path != NOTE for group in [hits, *partial] for hit in (group or []))
        assert all(hit.path != NOTE for hit in store.search_vector_candidates(
            provider.embed_query(WORD), limit=2,
        ))
        store.reindex(memory.workspace)
        _assert_tables(store, {LOCAL})


def test_factory_and_direct_search_reject_mismatched_root_authority(tmp_path):
    config, _ = _setup(tmp_path)
    with _open(config) as memory:
        active = config
        tool = create_memory_search_tool(config, memory.store, get_config=lambda: active)
        active = replace(config, index_extra_paths=())
        with pytest.raises(MemoryToolError):
            tool.execute("revoked", {"query": WORD})
        with pytest.raises(MemoryToolError):
            create_memory_search_tool(active, memory.store)
        with pytest.raises(MemoryToolError):
            memory_search(active, memory.store, query=WORD)


def test_session_only_scope_does_not_scan_extra_files(tmp_path):
    config, _ = _setup(tmp_path)
    store = SQLiteMemoryStore(config, None)
    assert store.reindex(MemoryWorkspace(config.workspace_dir, index_sources=["sessions"])) == 0
    _assert_tables(store, set())


@pytest.mark.parametrize("change", ["agent", "workspace"])
def test_extra_roots_must_belong_to_the_index_owner(tmp_path, change):
    config, _ = _setup(tmp_path)
    workspace = MemoryWorkspace(
        tmp_path if change == "workspace" else config.workspace_dir,
        agent_id="peer" if change == "agent" else config.agent_id,
    )
    with pytest.raises(ValueError, match="workspace and agent"):
        SQLiteMemoryStore(config, None).reindex(workspace)


def test_an_extra_note_replaced_during_embedding_cannot_publish(tmp_path):
    config, note = _setup(tmp_path, vector=True)
    config = replace(config, index_extra_paths=[MemoryIndexRoot(str(note))])

    class RacingProvider(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            if WORD in texts:
                note.unlink()
                note.symlink_to(tmp_path / "notes/other.md")
            return super().embed_documents(texts)

    store = SQLiteMemoryStore(config, RacingProvider())
    with pytest.raises(MemoryIndexSourceChangedError):
        store.reindex(MemoryWorkspace(config.workspace_dir))
    _assert_tables(store, set())


@pytest.mark.parametrize("change", ["agent", "workspace", "store"])
def test_direct_search_must_use_the_granted_owner(tmp_path, change):
    config, _ = _setup(tmp_path)
    other = {
        "agent": {"agent_id": "different"},
        "workspace": {"workspace_dir": tmp_path},
        "store": {"store_path": tmp_path / "other.db"},
    }[change]
    with _open(config) as memory, pytest.raises(MemoryToolError):
        memory_search(replace(config, **other), memory.store, query=WORD)


@pytest.mark.parametrize("edit", ["delete", "replace_with_link"])
def test_early_hit_rechecked_after_embedding_even_at_the_same_revision(tmp_path, edit):
    config, note = _setup(tmp_path, vector=True)

    class Provider(FakeEmbeddingProvider):
        def embed_query(self, query):
            note.unlink()
            if edit != "delete":
                note.symlink_to(tmp_path / "notes/other.md")
            return super().embed_query(query)

    with _open(config, provider=Provider()) as memory:
        partial = []
        results = memory.store.search(WORD, on_partial_results=partial.append)
        assert [hit.path for hit in partial[0]] == [NOTE]
        assert partial[-1] is None
        assert all(hit.path != NOTE for hit in results)


@pytest.mark.parametrize("metadata", [None, "{}", "not-json"])
def test_missing_or_damaged_metadata_cannot_disclose_revoked_candidates(tmp_path, metadata):
    from memory_remains.index.sqlite_store import MEMORY_INDEX_META_KEY, MEMORY_INDEX_META_TABLE

    config, _ = _setup(tmp_path, vector=True)
    provider = FakeEmbeddingProvider()
    with _open(config, provider=provider) as memory:
        with memory.store.connect() as db:
            if metadata is None:
                db.execute(f"DELETE FROM {MEMORY_INDEX_META_TABLE} WHERE key=?", (MEMORY_INDEX_META_KEY,))
            else:
                db.execute(
                    f"UPDATE {MEMORY_INDEX_META_TABLE} SET value=? WHERE key=?",
                    (metadata, MEMORY_INDEX_META_KEY),
                )
        restricted = SQLiteMemoryStore(replace(config, index_extra_paths=()), provider)
        assert not restricted.search(WORD)
        assert not restricted.search_path_candidates("ref.md", limit=2)
        hits = restricted.search_vector_candidates(provider.embed_query(WORD), limit=5)
        assert all(hit.path != NOTE for hit in hits)


def test_shared_subject_config_rebases_extra_paths_to_its_own_notes(tmp_path):
    from memory_remains.live import SubjectMemory

    for name in ("alice", "bob"):
        notes = tmp_path / "subjects" / name / "docs"
        notes.mkdir(parents=True)
        (notes / "ref.md").write_text(name + WORD)
    shared = MemoryConfig(
        tmp_path, search_min_score=0, flags=FeatureFlags(vector_search=False),
        index_extra_paths=[{"path": "docs", "pattern": "ref*.md", "evergreen": True},
                           "subjects/alice/docs"],
    )
    bob = SubjectMemory.open(workspace_dir=tmp_path, subject_id="bob", config=shared, initialize=False)
    try:
        root = tmp_path / "subjects/bob"
        assert not bob.memory.search("alice" + WORD)["results"]
        assert [hit["path"] for hit in bob.memory.search("bob" + WORD)["results"]] == ["docs/ref.md"]
        assert bob.memory.config.index_extra_paths[0] == MemoryIndexRoot(
            str(root / "docs"), "ref*.md", True,
        )
        assert shared.index_extra_paths[0].path == str(tmp_path / "docs")
    finally:
        bob.close()


def test_subject_config_rejects_external_index_roots_before_open(tmp_path):
    from memory_remains.live import SubjectMemory

    config = MemoryConfig(tmp_path / "root", index_extra_paths=["../shared"])
    with pytest.raises(ValueError, match="index_extra_paths"):
        SubjectMemory.open(workspace_dir=config.workspace_dir, subject_id="bob", config=config)
    assert not config.workspace_dir.exists()
