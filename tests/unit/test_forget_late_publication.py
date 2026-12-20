"""A refresh can read the old Markdown after Forget's first index purge."""

from contextlib import closing

import pytest

from memory_remains import Memory, MemoryConfig
from memory_remains.consolidation import forget
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.embeddings import FakeEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.publication import CHUNK_DETAILS_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


def _cache(store):
    with closing(store.connect()) as db:
        return db.execute("SELECT * FROM memory_embedding_cache ORDER BY hash").fetchall()


@pytest.mark.parametrize("split", [False, True], ids=["shared", "split"])
@pytest.mark.parametrize("interrupt", [False, True], ids=["success", "interrupted"])
@pytest.mark.parametrize("cache_only", [False, True], ids=["published", "cache-only"])
def test_forget_cleans_late_publication(tmp_path, monkeypatch, split, interrupt, cache_only):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    note = root / "MEMORY.md"
    note.write_text("- Session ID: target; User: Remember cedar913target.\n")
    (root / "memory/kept.md").write_text("Keep maple428anchor.\n")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()
    ledger = MemoryEntryOriginLedger(lambda _: path)

    def open_store():
        return SQLiteMemoryStore(
            config, FakeEmbeddingProvider(8), revision_fence=ledger.revision_fence("main")
        )

    def apply(store):
        return forget.forget_memory_entries(
            config=config, agent_id="main", origins=ledger, session_ids=["target"], store=store
        )

    store = open_store()
    store.reindex(MemoryWorkspace(root))
    with closing(store.connect()) as db:
        target_hash = db.execute(
            f"SELECT hash FROM {CHUNK_DETAILS_TABLE} JOIN chunks ON id=chunk_id "
            "WHERE path='MEMORY.md'"
        ).fetchone()[0]

    def indexed():
        with closing(store.connect()) as db:
            query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
            return (
                db.execute(query, ("cedar913target",)).fetchone()[0],
                db.execute(query, ("maple428anchor",)).fetchone()[0],
                db.execute(
                    "SELECT COUNT(*) FROM memory_embedding_cache WHERE hash=?", (target_hash,)
                ).fetchone()[0],
            )

    commit = forget.commit_memory_content

    def publish_before_rewrite(*args, **kwargs):
        assert indexed() == (0, 1, 0)
        writer = open_store()
        if cache_only:
            # Real embeddings commit separately, even when the final publication rolls back.
            def reject(*args, **kwargs):
                raise RuntimeError("failed publication")

            monkeypatch.setattr(writer, "_on_index_publication_write", reject)
            with pytest.raises(RuntimeError, match="failed publication"):
                writer.reindex(MemoryWorkspace(root), force=True)
        else:
            writer.reindex(MemoryWorkspace(root), force=True)
        assert indexed() == (int(not cache_only), 1, 1)
        commit(*args, **kwargs)
        if interrupt:
            raise InterruptedError("after source rewrite")

    assert indexed() == (1, 1, 1)
    with monkeypatch.context() as race:
        race.setattr(forget, "commit_memory_content", publish_before_rewrite)
        if interrupt:
            with pytest.raises(InterruptedError, match="after source rewrite"):
                apply(store)
        else:
            apply(store)
    assert "cedar913target" not in note.read_text()
    if interrupt:
        store = open_store()
        assert indexed() == (int(not cache_only), 1, 1)
        apply(store)
    assert indexed() == (0, 1, 0)
    assert all(
        "cedar913target" not in row["text"] for row in store.read_published_index()["chunks"]
    )
    store.reindex(MemoryWorkspace(root), force=True)
    assert indexed() == (0, 1, 0)
    retained = _cache(store)
    assert retained
    assert not any(apply(store).artifacts.values())
    assert _cache(store) == retained
    assert indexed() == (0, 1, 0)


def test_forget_fences_a_refresh_prepared_during_the_rewrite(tmp_path, monkeypatch):
    """A refresh paused before publication must not restore the old file."""
    from memory_remains.index.sqlite_store import MemoryIndexSourceChangedError

    root = tmp_path / "workspace"
    root.mkdir()
    note = root / "MEMORY.md"
    note.write_text("- Session ID: target; User: Remove cedar913target.\n")
    config = MemoryConfig(root, store_path=tmp_path / "index.sqlite")
    store = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda _: store.path)
    workspace = MemoryWorkspace(root)
    store.reindex(workspace)
    writer = SQLiteMemoryStore(config, None)
    publish = writer.publish_prepared_index
    commit = forget.commit_memory_content
    prepared = []

    def pause(*args, **kwargs):
        prepared.append((args, kwargs))
        raise InterruptedError("prepared publication")

    def rewrite(*args, **kwargs):
        with pytest.raises(InterruptedError, match="prepared publication"):
            writer.reindex(workspace, force=True)
        commit(*args, **kwargs)

    monkeypatch.setattr(writer, "publish_prepared_index", pause)
    monkeypatch.setattr(forget, "commit_memory_content", rewrite)
    forget.forget_memory_entries(
        config=config, agent_id="main", origins=ledger, session_ids=["target"], store=store
    )
    [(args, kwargs)] = prepared
    with pytest.raises(MemoryIndexSourceChangedError, match="index changed"):
        publish(*args, **kwargs)
    assert store.count_chunks() == 0 and note.read_text() == ""


@pytest.mark.parametrize("split", [False, True], ids=["shared", "split"])
def test_retry_removes_late_quote_after_its_only_citation_was_deleted(tmp_path, monkeypatch, split):
    root = tmp_path / "workspace"
    note = root / "MEMORY.md"
    corpus = root / "memory/.dreams/session-corpus/2026-08-26.txt"
    corpus.parent.mkdir(parents=True)
    quote = "User: Remember cedar913target for the next meeting."
    note.write_text(f"- Candidate: {quote}\n")
    corpus.write_text(f"[main/sessions/main/target#L1] {quote}\n")
    (root / "memory/kept.md").write_text("Keep maple428anchor.\n")
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()

    def open_store():
        ledger = MemoryEntryOriginLedger(lambda _: path)
        return SQLiteMemoryStore(config, None, revision_fence=ledger.revision_fence("main"))

    def apply(store):
        return forget.forget_memory_entries(
            config=config,
            agent_id="main",
            origins=store.revision_fence.ledger,
            session_ids=["target"],
            store=store,
        )

    def check(store, expected):
        with closing(store.connect()) as db:
            query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
            assert db.execute(query, ("cedar913target",)).fetchone() == (len(expected),)
            assert db.execute(query, ("maple428anchor",)).fetchone() == (1,)
        assert {r.path for r in store.search("cedar913target")} == expected
        assert [r.path for r in store.search("maple428anchor")] == ["memory/kept.md"]

    store = open_store()
    store.reindex(MemoryWorkspace(root))
    old_paths = {"MEMORY.md", corpus.relative_to(root).as_posix()}
    check(store, old_paths)
    commit = forget.commit_memory_content

    def race(source, **kwargs):
        if source == note:
            check(store, set())
            open_store().reindex(MemoryWorkspace(root), force=True)
        commit(source, **kwargs)
        if source == corpus:
            raise InterruptedError("after deleting the only citation")

    with monkeypatch.context() as hook:
        hook.setattr(forget, "commit_memory_content", race)
        with pytest.raises(InterruptedError, match="only citation"):
            apply(store)
    assert not note.read_text().strip() and not corpus.exists()
    reopened = open_store()
    check(reopened, old_paths)
    apply(reopened)
    check(reopened, set())
    reopened.reindex(MemoryWorkspace(root), force=True)
    assert not any(apply(reopened).artifacts.values())
    check(reopened, set())


@pytest.mark.parametrize("split", [False, True], ids=["shared", "split"])
@pytest.mark.parametrize(
    "retries", [[["first", "second"]], [["first"], ["second"]]], ids=["full", "subset"]
)
def test_retry_preserves_clean_rows_published_on_reopen(tmp_path, monkeypatch, split, retries):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    first = root / "MEMORY.md"
    second = root / "memory/second.md"
    first.write_text("- Session ID: first; User: Remove unwanted473.\n- Keep retained447.\n")
    second.write_text("- Session ID: second; User: Remove unwanted871.\n- Keep retained862.\n")
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    path = tmp_path / "origins.sqlite" if split else config.resolved_store_path()

    def open_memory():
        ledger = MemoryEntryOriginLedger(lambda _: path)
        return Memory.from_workspace(
            root, config=config, revision_fence=ledger.revision_fence("main")
        )

    def apply(memory, selected, *, dry_run=False):
        return forget.forget_memory_entries(
            config=config,
            agent_id="main",
            origins=memory.store.revision_fence.ledger,
            session_ids=selected,
            store=memory.store,
            dry_run=dry_run,
        )

    def check(memory, *, cleaned):
        expected = {
            "unwanted473": [] if cleaned else ["MEMORY.md"],
            "unwanted871": [] if cleaned else ["memory/second.md"],
            "retained447": ["MEMORY.md"],
            "retained862": ["memory/second.md"],
        }
        with closing(memory.store.connect()) as db:
            query = "SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?"
            for term, paths in expected.items():
                assert db.execute(query, (term,)).fetchone() == (len(paths),), term
        for term, paths in expected.items():
            assert [r["path"] for r in memory.search(term)["results"]] == paths, term
        if cleaned:
            assert first.read_text() == "- Keep retained447.\n"
            assert second.read_text() == "- Keep retained862.\n"

    commit = forget.commit_memory_content

    def interrupt_after_rewrites(*args, **kwargs):
        commit(*args, **kwargs)
        if "unwanted" not in first.read_text() + second.read_text():
            raise InterruptedError("after both source rewrites")

    with open_memory() as memory, monkeypatch.context() as hook:
        check(memory, cleaned=False)
        hook.setattr(forget, "commit_memory_content", interrupt_after_rewrites)
        with pytest.raises(InterruptedError, match="after both source rewrites"):
            apply(memory, ["first", "second"])

    # Opening the workspace publishes clean rows before Forget can finish its pending purge.
    for selected in retries:
        with open_memory() as memory:
            check(memory, cleaned=True)
            preview = apply(memory, selected, dry_run=True)
            report = apply(memory, selected)
            check(memory, cleaned=True)
            assert preview.artifacts == report.artifacts
            assert report.artifacts["indexChunks"] == 0
    with open_memory() as memory:
        check(memory, cleaned=True)


@pytest.mark.parametrize("interrupt", [False, True], ids=["final-purge", "retry"])
def test_mixed_publication_keeps_clean_note_and_removes_stale_corpus(
    tmp_path, monkeypatch, interrupt
):
    """A single refresh can see the rewritten note and the old corpus."""
    root = tmp_path / "workspace"
    note = root / "MEMORY.md"
    corpus = root / "memory/.dreams/session-corpus/2026-08-26.txt"
    corpus.parent.mkdir(parents=True)
    quote = "User: Remove unwanted473 from the notes."
    kept = b"Keep retained447.\r\nTruncated \xe2\x98"
    note.write_bytes(f"- Candidate: {quote}\r\n".encode() + kept)
    corpus.write_text(f"[main/sessions/main/target#L1] {quote}\n")
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    store = SQLiteMemoryStore(config, None, revision_fence=ledger.revision_fence("main"))
    workspace = MemoryWorkspace(root)
    store.reindex(workspace)

    def apply():
        return forget.forget_memory_entries(
            config=config, agent_id="main", origins=ledger, session_ids=["target"], store=store
        )

    commit = forget.commit_memory_content

    def publish_between_rewrites(source, **kwargs):
        commit(source, **kwargs)
        if source == note:
            assert note.read_bytes() == kept
            store.reindex(workspace, force=True)
            assert [r.path for r in store.search("unwanted473")] == [
                corpus.relative_to(root).as_posix()
            ]
        elif interrupt:
            raise InterruptedError("after corpus deletion")

    with monkeypatch.context() as hook:
        hook.setattr(forget, "commit_memory_content", publish_between_rewrites)
        if interrupt:
            with pytest.raises(InterruptedError, match="after corpus deletion"):
                apply()
        else:
            apply()
    if interrupt:
        apply()
    assert note.read_bytes() == kept and not corpus.exists()
    assert store.search("unwanted473") == []
    assert [r.path for r in store.search("retained447")] == ["MEMORY.md"]
    assert not any(apply().artifacts.values())
