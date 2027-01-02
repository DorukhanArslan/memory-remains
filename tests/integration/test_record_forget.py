"""Trace explicit derivatives to external references without adopting unrelated files."""

import os
from uuid import uuid4

import pytest

from memory_remains.application import ApplicationMemory, NativePostgresStorage
from memory_remains.embeddings import FakeEmbeddingProvider


@pytest.fixture(params=("sqlite", "postgres"))
def storage(request, tmp_path):
    if request.param == "sqlite":
        yield {"workspace_dir": tmp_path}
        return
    dsn = os.environ.get("MEMORY_REMAINS_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MEMORY_REMAINS_TEST_POSTGRES_DSN to run on a disposable database")
    import psycopg

    with psycopg.connect(dsn) as conn:
        schema = "cascade_" + uuid4().hex
        conn.execute(f"CREATE SCHEMA {schema}")
        conn.execute(f"SET search_path={schema}, public")
        storage = NativePostgresStorage(conn, tenant_id="demo")
        storage.initialize()
        yield {"storage": storage}
        conn.rollback()


def test_mixed_source_retirement_and_replay(storage):
    def open_app(subject="reader"):
        return ApplicationMemory.open(
            **storage,
            subject_id=subject,
            embedding_provider=FakeEmbeddingProvider(),
            search_mode="hybrid",
            embedding_fallback="keyword",
        )

    with open_app("neighbor") as app:
        app.remember("Private violet", reference_id="a", session_id="chat")
    with open_app() as app:
        app.remember("Violet", reference_id="a", session_id="chat")
        app.remember("Yellow", reference_id="b", session_id="chat")
        app.remember(
            "Violet and yellow", reference_id="summary", session_id="chat", source_ids=("a", "b")
        )
        app.remember(
            "Violet summary", reference_id="second", session_id="chat", source_ids=("summary",)
        )
        app.preferences.set("tone", "violet", source_ids=["second"])
        app.preferences.set("color", "yellow", source_ids=["b"])
        app.records.sync()
        before = app.forget(reference_id="a", cascade=True, dry_run=True)
        assert set(before.deleted) == {"a", "summary", "second"}
        assert before.preserved == ("b",)
        assert before.mixed == ("second", "summary")
        assert app.records.get("a")
        assert app.preferences.get("tone") == "violet"
        after = app.forget(reference_id="a", cascade=True)
        assert after.preferences == ("tone",)
        assert after.deleted == before.deleted
        assert not app.forget(reference_id="a", cascade=True).deleted
    with open_app() as app:
        capable = "storage" not in storage or storage["storage"].backend("reader").lease.vectors
        assert app.records.sync(rebuild=True).embedded == int(capable)
        assert [r.reference_id for r in app.records.recent()] == ["b"]
        assert app.preferences.get("tone") is None
        assert app.preferences.get("color") == "yellow"
        assert "violet" not in app.recall("Violet", session_id="new").background.lower()
        with pytest.raises(ValueError, match="forgotten"):
            app.remember("Violet", reference_id="a", session_id="chat")
        with pytest.raises(ValueError, match="forgotten"):
            app.remember("Copy", reference_id="copy", session_id="chat", source_ids=["a"])
    with open_app("neighbor") as neighbor:
        assert neighbor.records.get("a")


def test_daily_publication_and_dreaming_after_forget(storage):
    def open_app():
        return ApplicationMemory.open(**storage, subject_id="user", dreaming=True)

    with open_app() as app:
        app.remember("The boat is cobalttopaz.", reference_id="boat", session_id="chat")
        with pytest.raises(PermissionError):
            app.publish_daily("boat", resolver=lambda ids: {})
        app.publish_daily("boat", resolver=lambda ids: {"boat": "The boat is cobalttopaz."})
        app.subject.memory.curator().append_daily_note("Unrelated diamond.")
        assert not app.recall(
            "cobalttopaz", session_id="other", resolver=lambda ids: {}, include_notes=True
        ).background
    with open_app() as app:
        assert app.subject.memory.search("cobalttopaz")["results"]
        assert app.forget(reference_id="boat", dry_run=True).core.artifacts
        app.forget(reference_id="boat")
        app.subject.memory.store.reindex(app.subject.memory.workspace)
    with open_app() as app:
        assert not app.recall("cobalttopaz", session_id="other").background
        assert app.subject.memory.search("diamond")["results"]
        for path in app.subject.memory.workspace.root.rglob("*"):
            if path.suffix in {".md", ".json"}:
                assert "cobalttopaz" not in path.read_text(), path


def test_failed_workspace_cleanup_is_retryable(tmp_path, monkeypatch):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        app.remember("Blue", reference_id="b", session_id="s")
        app.preferences.set("color", "blue", source_ids=["b"])
        original = app.subject.memory.store.reindex
        with monkeypatch.context() as patch:

            def fail(*args, **kwargs):
                raise RuntimeError("retry")

            patch.setattr(app.subject.memory.store, "reindex", fail)
            with pytest.raises(RuntimeError):
                app.forget(reference_id="b")
        assert app.subject.memory.store.reindex == original
        app.forget(reference_id="b")
        assert not app.records.get("b")
        assert app.preferences.get("color") is None


def test_revoking_parent_blocks_nested_derivatives_before_provider(storage):
    class Spy(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            pytest.fail("derivative escaped its parent grant")

    with ApplicationMemory.open(
        **storage,
        subject_id="reader",
        embedding_provider=Spy(),
        search_mode="hybrid",
        embedding_fallback="keyword",
    ) as app:
        app.remember("Blue", reference_id="a", session_id="s")
        app.remember("Blue summary", reference_id="b", session_id="s", source_ids=["a"])
        app.remember("Blue summary copy", reference_id="c", session_id="s", source_ids=["b"])

        def resolver(ids):
            return {"b": "Blue summary", "c": "Blue summary copy"}

        assert not app.recall("Blue", session_id="s", resolver=resolver, recent_limit=3).background
        with pytest.raises(PermissionError):
            app.publish_daily("c", resolver=resolver)
        app.records.remove("b")
        assert "c" in app.forget(reference_id="a").deleted


def test_conflicting_parent_operations_are_rejected_before_publication(storage):
    from memory_remains.application import MemoryRecord

    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        with pytest.raises(ValueError, match="cycle"):
            app.records.upsert_many(
                [
                    MemoryRecord("a", "Blue", "s", source_ids=["b"]),
                    MemoryRecord("b", "Green", "s", source_ids=["a"]),
                ]
            )
        assert not app.records.recent()


def test_unresolved_or_changed_ancestry_fails_closed(storage):
    with ApplicationMemory.open(**storage, subject_id="user") as app:
        app.remember("Blue", reference_id="a", session_id="s")
        with pytest.raises(ValueError, match="missing"):
            app.remember("Copy", reference_id="c", session_id="s", source_ids=["b"])
        app.remember("Summary", reference_id="b", session_id="s", source_ids=["a"])
        with pytest.raises(ValueError, match="lineage"):
            app.remember("Summary", reference_id="b", session_id="s")
        assert not app.recall("Summary", session_id="s", allowed_ids=["b", "c"]).background


def test_eviction_cannot_detach_daily_or_preference_derivatives(storage):
    with ApplicationMemory.open(**storage, subject_id="user") as app:
        app.remember("Blue", reference_id="a", session_id="s")
        app.remember("Sapphire summary", reference_id="b", session_id="s", source_ids=["a"])
        app.publish_daily("b", resolver=lambda ids: {"a": "Blue", "b": "Sapphire summary"})
        app.preferences.set("color", "sapphire", source_ids=["b"])
        assert app.records.remove("b")
        assert app.records.get("b") is None
    with ApplicationMemory.open(**storage, subject_id="user") as app:
        app.forget(reference_id="a")
        assert not app.recall("sapphire", session_id="s").background
        assert app.preferences.get("color") is None


def test_unsafe_markdown_context_cannot_hide_a_published_copy(storage):
    with ApplicationMemory.open(**storage, subject_id="user") as app:
        app.subject.memory.curator().append_daily_note("Example\n\n```python")
        app.remember("Topaz", reference_id="a", session_id="s")
        with pytest.raises(ValueError, match="Markdown"):
            app.publish_daily("a", resolver=lambda ids: {"a": "Topaz"})
        app.forget(reference_id="a")
        assert not app.recall("Topaz", session_id="other").background


def test_eviction_preview_matches_removal_after_source_becomes_private(storage):
    from dataclasses import replace

    from memory_remains.live import SubjectMemory
    from memory_remains.session_visibility import SessionVisibilityContext

    aliases = {"first": {"sessionId": "old"}}
    visibility = SessionVisibilityContext(load_catalog=lambda: aliases)
    with ApplicationMemory.open(**storage, subject_id="reader") as owner:
        memory = replace(owner.subject.memory, session_visibility=visibility)
        app = ApplicationMemory(
            SubjectMemory(subject_id="reader", memory=memory), storage=storage.get("storage")
        )
        app.remember("Violet", reference_id="a", session_id="old")
        aliases["first"]["incognito"] = True
        assert app.records.get("a") is None
        with app.session(session_id="old"):
            for dry_run in (True, False):
                with pytest.raises(ValueError, match="administrative"):
                    app.forget(reference_id="a", cascade=False, dry_run=dry_run)
        with pytest.raises(ValueError, match="reference_id"):
            app.forget(reference_id="", cascade=False, dry_run=True)
        preview = app.forget(reference_id="a", cascade=False, dry_run=True)
        assert preview.deleted == ("a",)
        assert "Violet" not in repr(preview)
        assert app.records.get("a") is None
        assert app.forget(reference_id="a", cascade=False).deleted == preview.deleted
        assert not app.forget(reference_id="a", cascade=False, dry_run=True).deleted


def test_linked_preference_follows_private_source(tmp_path):
    from memory_remains import Memory
    from memory_remains.live import SubjectMemory
    from memory_remains.session_visibility import SessionVisibilityContext
    from memory_remains.curation import CurationError

    aliases = {"first": {"sessionId": "old"}}
    with Memory.from_workspace(
        tmp_path, session_visibility=SessionVisibilityContext(load_catalog=lambda: aliases)
    ) as memory:
        app = ApplicationMemory(SubjectMemory(subject_id="reader", memory=memory))
        app.remember("Violet", reference_id="a", session_id="old")
        app.preferences.set("color", "Violet", source_ids=["a"])
        assert app.preferences.get("color") == "Violet"
        aliases["first"]["incognito"] = True
        assert app.preferences.get("color") is None
        with pytest.raises(CurationError):
            app.preferences.set("tone", "formal", source_ids=["a"])
        assert not app.recall("Violet", session_id="other").background


def test_evicted_root_with_live_children_cannot_gain_parents(storage):
    with ApplicationMemory.open(**storage, subject_id="user") as app:
        for ref in ("a", "b"):
            app.remember("Source", reference_id=ref, session_id="s")
        app.remember("Summary", reference_id="c", session_id="s", source_ids=["b"])
        app.records.remove("b")
        with pytest.raises(ValueError, match="lineage"):
            app.remember("New", reference_id="b", session_id="s", source_ids=["a"])


def test_catalog_cannot_be_bypassed_by_evicting_a_revoked_parent(tmp_path):
    from memory_remains import Memory
    from memory_remains.live import SubjectMemory
    from memory_remains.session_visibility import SessionVisibilityContext

    class Spy(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            pytest.fail("revoked source escaped through an evicted parent")

    aliases = {"first": {"sessionId": "old"}}
    with Memory.from_workspace(
        tmp_path, session_visibility=SessionVisibilityContext(load_catalog=lambda: aliases)
    ) as memory:
        app = ApplicationMemory(
            SubjectMemory(subject_id="reader", memory=memory),
            search_mode="hybrid",
            embedding_provider=Spy(),
        )
        app.remember("Blue", reference_id="a", session_id="old")
        app.remember("Blue summary", reference_id="b", session_id="other", source_ids=["a"])
        app.preferences.set("color", "Blue", source_ids=["a"])
        aliases["first"]["incognito"] = True
        app.records.remove("a")
        assert not app.recall("Blue", session_id="next").background


def test_authorized_parent_chain_can_be_introduced_in_one_batch(tmp_path):
    from memory_remains import Memory
    from memory_remains.application import MemoryRecord
    from memory_remains.live import SubjectMemory
    from memory_remains.session_visibility import SessionVisibilityContext

    with Memory.from_workspace(
        tmp_path, session_visibility=SessionVisibilityContext(load_catalog=lambda: {})
    ) as memory:
        app = ApplicationMemory(SubjectMemory(subject_id="reader", memory=memory))
        assert (
            app.records.upsert_many(
                [
                    MemoryRecord("a", "Alpha", "s"),
                    MemoryRecord("b", "Beta", "s", source_ids=["a"]),
                    MemoryRecord("c", "Gamma", "s", source_ids=["b"]),
                ]
            )
            == 3
        )
        assert app.records.get("c").source_ids == ("b", "a")


def test_batch_forget_overlapping_roots_and_missing_source(storage):
    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        for ref in ("a", "b", "other"):
            app.remember(ref, reference_id=ref, session_id="s")
        app.remember("Joined", reference_id="ab", source_ids=["a", "b"], session_id="s")
        app.remember("Mixed", reference_id="all", source_ids=["ab", "other"], session_id="s")
        app.preferences.set("tone", "formal", source_ids=["ab"])
        app.preferences.set("name", "Lex", source_ids=["missing"])
        app.preferences.set("color", "blue", source_ids=["other"])
        app.publish_daily("a", resolver=lambda ids: {"a": "a"})
        app.publish_daily("b", resolver=lambda ids: {"b": "b"})
        roots = ["a", "b", "missing", "b"]
        before = app.forget_many(reference_ids=roots, dry_run=True)
        assert before.deleted == ("a", "ab", "all", "b")
        assert before.mixed == ("all",)
        assert before.preserved == ("other",)
        assert before.host_cleanup == ("a", "b", "missing")
        assert set(before.preferences) == {"name", "tone"}
        assert not app.records.forgotten(roots)
        assert app.records.get("ab")
        assert app.preferences.get("name") == "Lex"
        assert app.forget_many(reference_ids=roots).deleted == before.deleted
        assert app.records.forgotten(roots + ["ab", "all"]) == set(roots + ["ab", "all"])
        assert app.records.get("other")
        assert dict(app.preferences.items()) == {"color": "blue"}
        assert not app.forget_many(reference_ids=roots).deleted
    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        for ref in ("missing", "ab", "all", "a", "b"):
            with pytest.raises(ValueError, match="forgotten"):
                app.remember("Replay", reference_id=ref, session_id="old")


def test_batch_validation_is_all_or_nothing(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        app.remember("Blue", reference_id="a", session_id="s")
        for roots in (["a", ""], "a", ["a", None]):
            with pytest.raises(ValueError):
                app.forget_many(reference_ids=roots)
        with app.session(session_id="private", private=True), pytest.raises(ValueError):
            app.forget_many(reference_ids=["a"])
        assert not app.forget_many(reference_ids=[]).deleted
        assert app.records.get("a")


def test_staged_retirement_uses_the_selected_backend_and_rolls_back_on_failure(storage, tmp_path):
    from memory_remains.application import stage_subject_update

    options = dict(workspace_dir=tmp_path, subject_id="reader")
    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        app.remember("Secret", reference_id="one", session_id="old")
        app.remember("Linked", reference_id="summary", session_id="old", source_ids=["one"])
    db = tmp_path / "subjects/reader/.application/records.sqlite3"
    update = dict(
        **options, profile_only=False, retire=["one", "missing"], storage=storage.get("storage")
    )
    with pytest.raises(RuntimeError, match="host failed"):
        with stage_subject_update(**update) as stage:
            stage.publish()
            raise RuntimeError("host failed")
    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        assert app.records.get("one")
        assert app.records.get("summary")
        assert not app.records.forgotten(["one", "summary", "missing"])
    with stage_subject_update(**update) as stage:
        ApplicationMemory(stage.subject).preferences.set("alias", "private", source_ids=["summary"])
        stage.publish()
    with ApplicationMemory.open(**storage, subject_id="reader") as app:
        assert app.records.forgotten(["one", "summary", "missing"]) == {"one", "summary", "missing"}
    with ApplicationMemory.open(**options) as projection:
        assert not projection.preferences.get("alias")
    if "storage" in storage:
        assert not db.exists()
