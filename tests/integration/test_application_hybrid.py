"""Exercise record retrieval with a small deterministic embedding provider."""

import pytest

from memory_remains.application import ApplicationMemory, MemoryRecord


class Provider:
    provider_id = "local"
    model = "demo"
    output_dimensions = 2
    max_inputs_per_request = 2

    def __init__(self):
        self.documents = []
        self.queries = []

    def embed_documents(self, texts):
        assert len(texts) <= 2
        self.documents.extend(texts)
        return [[1.0, 0.0] if "boat" in t else [0.0, 1.0] for t in texts]

    def embed_query(self, query):
        self.queries.append(query)
        return [1.0, 0.0]


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_lazy_authorized_embedding_and_revocation(tmp_path, mode):
    provider = Provider()
    with ApplicationMemory.open(
        workspace_dir=tmp_path, subject_id="one", embedding_provider=provider, search_mode=mode
    ) as app:
        app.remember("boat", reference_id="r1", session_id="one")
        app.remember("boat denied", reference_id="r2", session_id="one")
        app.remember("boat excluded", reference_id="r3", session_id="one")
        assert not provider.documents
        options = dict(
            session_id="two",
            exclude_ids=["r3"],
            resolver=lambda refs: {"r1": "boat", "r3": "boat excluded"},
            strict_min_score=True,
            min_score=0.6,
        )
        assert app.recall("yacht", **options).selected_ids == ("r1",)
        assert app.recall("yacht", **options).selected_ids == ("r1",)
        assert provider.documents == ["boat"]
        assert provider.queries == ["yacht", "yacht"]
        assert not app.recall("yacht", session_id="two", resolver=lambda refs: {}).background
        assert provider.documents == ["boat"]
        assert not app.recall("yacht", **dict(options, min_score=1.0, allowed_ids=[])).background
        assert not list((app.subject.memory.workspace.root / "memory").glob("*.md"))


def test_scope_and_strict_diagnostics(tmp_path):
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="one",
        embedding_provider=Provider(),
        search_mode="hybrid",
    ) as app:
        app.remember("boat", reference_id="row", session_id="one")
        result = app.recall(
            "yacht", session_id="two", min_score=1.0, strict_min_score=True, include_notes=False
        )
        assert not result.background
        assert result.decisions[0].reason == "below_threshold"
        assert result.decisions[0].score == pytest.approx(0.7)
        assert not app.recall("yacht", session_id="two", allowed_ids={"foreign"}).selected_ids


def test_embedding_failure_policy_and_recovery(tmp_path):
    class Broken(Provider):
        def embed_documents(self, texts):
            raise RuntimeError("offline")

    for fallback in ("error", "keyword"):
        with ApplicationMemory.open(
            workspace_dir=tmp_path,
            subject_id="one",
            embedding_provider=Broken(),
            search_mode="hybrid",
            embedding_fallback=fallback,
        ) as app:
            app.remember("boat", reference_id="r", session_id="one")
            if fallback == "error":
                with pytest.raises(RuntimeError, match="offline"):
                    app.recall("boat", session_id="two", include_notes=False)
            else:
                assert app.recall("boat", session_id="two", include_notes=False).selected_ids == (
                    "r",
                )
                with pytest.raises(RuntimeError, match="permission"):
                    app.recall(
                        "boat",
                        session_id="two",
                        resolver=lambda ids: (_ for _ in ()).throw(RuntimeError("permission")),
                    )


def test_persistent_incremental_sync_and_owner_invalidation(tmp_path):
    provider = Provider()
    items = [MemoryRecord(str(i), f"boat {i}", "chat") for i in range(5)]

    def open_app():
        return ApplicationMemory.open(
            workspace_dir=tmp_path,
            subject_id="reader",
            embedding_provider=provider,
            search_mode="semantic",
        )

    with open_app() as app:
        assert app.records.sync(items).embedded == 5
        assert app.records.sync(items).embedded == 0
        assert app.records.sync([MemoryRecord("1", "boat changed", "chat")]).embedded == 1
        assert app.records.sync(deletes=["2"]).embedded == 0
    with open_app() as app:
        assert app.records.sync().embedded == 0
        assert len(provider.documents) == 6
        assert app.records.sync(rebuild=True).embedded == 4
        provider.model = "revision"
        assert app.records.sync().embedded == 4
        provider.provider_id = "alternative"
        assert app.records.sync().embedded == 4
        provider.output_dimensions = 3
        with pytest.raises(ValueError):
            app.records.sync()


def test_focused_prefix_and_shared_attribute(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        app.remember("Bicycle color is green", reference_id="bike", session_id="a")
        assert not app.recall(
            "Truck color", session_id="b", focused=True, include_notes=False
        ).selected_ids
        assert app.recall(
            "Bicycles", session_id="b", focused=True, include_notes=False
        ).selected_ids == ("bike",)
        assert app.recall("Truck color", session_id="b", include_notes=False).selected_ids == (
            "bike",
        )


def test_two_independent_terms_can_support_a_weak_vector_in_a_tiny_index(tmp_path):
    class Near(Provider):
        def embed_query(self, text):
            return [0.8, 0.6]

    with ApplicationMemory.open(
        workspace_dir=tmp_path, subject_id="one", search_mode="hybrid", embedding_provider=Near()
    ) as app:
        app.remember("boat launch", reference_id="dock", session_id="a")
        options = dict(session_id="b", strict_min_score=True, min_score=0.6)
        assert not app.recall("boat launch location", **options).selected_ids
        assert app.recall("boat launch location", focused=True, **options).selected_ids == ("dock",)


def test_duplicate_authorized_text_only_embedded_once(tmp_path):
    provider = Provider()
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        search_mode="semantic",
        embedding_provider=provider,
    ) as app:
        app.records.sync([MemoryRecord(ref, "boat", "s") for ref in ("a", "b")])
        assert provider.documents == ["boat"]
        app.records.remove("a")
        assert app.recall("yacht", session_id="s").selected_ids == ("b",)


def test_strict_and_source_rejection_are_not_refilled_as_recent(tmp_path):
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="user",
        embedding_provider=Provider(),
        search_mode="hybrid",
    ) as app:
        app.remember("boat", session_id="a", reference_id="a")
        assert not app.recall(
            "yacht", session_id="b", recent_limit=1, min_score=1, strict_min_score=True
        ).selected_ids


def test_scoped_direct_keyword_search_checks_ancestors(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="user") as app:
        app.remember("boat", session_id="a", reference_id="a")
        app.remember("boat summary", session_id="b", reference_id="b", source_ids=["a"])
        assert not app.records.search("boat", allowed_ids=["b"])


def test_undeclared_dimension_change_invalidates_persisted_vectors(tmp_path):
    class Dynamic:
        provider_id = "test"
        model = "dynamic"
        width = 2

        def embed_documents(self, texts):
            return [[1.0] * self.width for _ in texts]

        def embed_query(self, query):
            return [1.0] * self.width

    provider = Dynamic()
    for size in (2, 3):
        provider.width = size
        with ApplicationMemory.open(
            workspace_dir=tmp_path,
            subject_id="one",
            embedding_provider=provider,
            search_mode="semantic",
        ) as app:
            app.remember("orchid", reference_id="a", session_id="s")
            assert app.recall("flower", session_id="t").selected_ids == ("a",)
