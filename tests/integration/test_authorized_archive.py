"""Exercise authorized transcript selection without a model or external services."""

from threading import Lock

import pytest

from memory_remains.application import ApplicationMemory, BatchEmbeddingProvider, MemoryRecord


def test_rank_then_return_chronologically_without_unapproved_history(tmp_path):
    records = [
        MemoryRecord("new", "Project fern changed", "today"),
        MemoryRecord("duplicate", "Project fern changed", "today"),
        MemoryRecord("old", "Project fern earlier", "yesterday"),
    ]
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="user") as app:
        app.remember("Project fern", session_id="a", reference_id="outside")
        options = dict(records=records, session_id="request")
        assert app.recall_authorized("project fern", **options) == (records[2], records[0])
        assert app.recall_authorized("project fern", **options, chronological=False) == (
            records[0],
            records[2],
        )
        assert not app.recall_authorized("project fern", **options, token_budget=1)
        assert not app.recall_authorized("project fern", records=[], session_id="request")
        assert app.records.get("outside")


def test_session_denies_before_reading_or_resolving(tmp_path):
    def denied(*args):
        pytest.fail("Private session touched the archive")

    def rows():
        yield denied()

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="user") as app:
        options = dict(records=rows(), is_current=denied, resolver=denied)
        with app.session(session_id="request", private=True) as session:
            assert not session.recall_authorized("project", **options)
        assert not app.recall_authorized("project", session_id="dashboard:incognito-x", **options)
        assert not app.records.recent()


def test_private_denied_incomplete_and_retired_ancestors_never_reach_store_or_encoder(tmp_path):
    calls = []

    def encode(texts):
        calls.extend(texts)
        return [[1.0, 0.0] for text in texts]

    def resolve(ids):
        assert "private" not in ids
        return {
            "ok": "project valid",
            "stale": "changed",
            "child": "project summary",
            "next": "project digest",
        }

    provider = BatchEmbeddingProvider(encode, model="local", output_dimensions=2)
    with ApplicationMemory.open(
        workspace_dir=tmp_path, subject_id="user", embedding_provider=provider, search_mode="hybrid"
    ) as app:
        app.forget(reference_id="retired")
        records = [
            MemoryRecord("ok", "project valid", "old"),
            MemoryRecord("private", "project secret", "dashboard:incognito-x"),
            MemoryRecord("denied", "project denied", "old"),
            MemoryRecord("stale", "project outdated", "old"),
            MemoryRecord("child", "project summary", "old", source_ids=["denied"]),
            MemoryRecord("next", "project digest", "old", source_ids=["child"]),
            MemoryRecord("retired", "project retired", "old"),
            MemoryRecord("orphan", "project orphan", "old", source_ids=["missing"]),
        ]
        with app.session(session_id="request") as session:
            assert session.recall_authorized("query", records=records, resolver=resolve) == (
                records[0],
            )
        assert calls == ["project valid", "query"]
        assert app.records.recent() == [records[0]]
        assert not app.recall_authorized("query", session_id="request", records=records[-2:])
        assert calls == ["project valid", "query"]


def test_revocation_before_write_and_after_search(tmp_path):
    record = MemoryRecord("id", "project secret", "source")
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="user") as app:
        options = dict(session_id="request", records=[record])
        assert not app.recall_authorized("project", **options, is_current=lambda: False)
        assert not app.records.get("id")
        current = True

        def revoke(text):
            nonlocal current
            current = False
            return 1

        assert not app.recall_authorized(
            "project", **options, count_tokens=revoke, is_current=lambda: current
        )
        versions = iter([{"id": record.text}, {}])
        assert not app.recall_authorized("project", **options, resolver=lambda _: next(versions))
        app.forget(reference_id="id")
        assert not app.recall_authorized("project", **options)
        assert not app.records.get("id")


def test_batch_provider_lock_dimensions_and_cache_identity(tmp_path):
    calls = []
    lock = Lock()

    class Matrix:
        def __init__(self, n):
            self.n = n

        def tolist(self):
            return [[1.0, 0.0]] * self.n

    def encode(texts):
        assert lock.locked()
        assert len(texts) <= 2
        calls.extend(texts)
        return Matrix(len(texts))

    records = [MemoryRecord(str(i), f"fern {i}", "source") for i in range(3)]
    for revision, preprocessing, count in [
        ("1", "same", 4),
        ("1", "same", 1),
        ("2", "same", 4),
        ("2", "changed", 4),
    ]:
        calls.clear()
        provider = BatchEmbeddingProvider(
            encode,
            model="local",
            output_dimensions=2,
            lock=lock,
            max_inputs_per_request=2,
            revision=revision,
            preprocessing=preprocessing,
        )
        with ApplicationMemory.open(
            workspace_dir=tmp_path,
            subject_id="a",
            search_mode="hybrid",
            embedding_provider=provider,
        ) as app:
            assert app.recall_authorized(
                "plant", session_id="request", records=records, min_score=0.6
            )
        assert len(calls) == count
        assert not lock.locked()


def test_fallback_uses_separate_keyword_floor_without_relaxing_hybrid(tmp_path):
    lock = Lock()

    def broken(texts):
        assert lock.locked()
        raise RuntimeError("offline")

    record = MemoryRecord("id", "My project is Snowdrop.", "source")
    options = dict(session_id="r", records=[record], focused=True, min_score=0.6)
    for encoder in (
        broken,
        lambda texts: [[1.0, 0.0] if t == record.text else [0.0, 1.0] for t in texts],
    ):
        provider = BatchEmbeddingProvider(encoder, model="local", output_dimensions=2, lock=lock)
        with ApplicationMemory.open(
            workspace_dir=tmp_path,
            subject_id="user",
            embedding_provider=provider,
            search_mode="hybrid",
            embedding_fallback="keyword",
        ) as app:
            assert not app.recall_authorized("What is my project?", **options)
            result = app.recall_authorized("What is my project?", **options, keyword_min_score=0)
            assert result == ((record,) if encoder is broken else ())
            assert not lock.locked()


def test_invalid_vectors_and_resolver_errors_do_not_trigger_keyword_fallback(tmp_path):
    def denied(ids):
        raise PermissionError("denied")

    provider = BatchEmbeddingProvider(lambda _: [], model="bad", output_dimensions=2)
    options = dict(session_id="r", records=[MemoryRecord("a", "project", "s")])
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="user",
        embedding_provider=provider,
        search_mode="hybrid",
        embedding_fallback="keyword",
    ) as app:
        with pytest.raises(PermissionError):
            app.recall_authorized("project", **options, resolver=denied)
        assert not app.records.get("a")
        with pytest.raises(ValueError):
            app.recall_authorized("project", **options)


def test_forget_racing_with_snapshot_upsert_discards_selection(tmp_path, monkeypatch):
    record = MemoryRecord("subject", "plant fern", "source")
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        original = app.records.upsert_many

        def delayed(rows):
            app.forget(reference_id=record.reference_id)
            return original(rows)

        monkeypatch.setattr(app.records, "upsert_many", delayed)
        assert not app.recall_authorized("plant", records=[record], session_id="later")
        assert not app.records.get(record.reference_id)
        assert app.records.forgotten([record.reference_id]) == {record.reference_id}


def test_veto_after_write_prevents_embedding(tmp_path):
    calls = []

    def encode(texts):
        calls.extend(texts)
        return [[1.0, 0.0] for t in texts]

    provider = BatchEmbeddingProvider(encode, model="test", output_dimensions=2)
    record = MemoryRecord("id", "plant fern", "source")
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        search_mode="hybrid",
        embedding_provider=provider,
    ) as app:

        def resolve(ids):
            return {} if app.records.get("id") else {"id": record.text}

        assert not app.recall_authorized(
            "plant", records=[record], session_id="later", resolver=resolve
        )
        assert record.text not in calls


def test_capture_final_authority_after_token_count_and_all_ancestors(tmp_path):
    rows = [
        MemoryRecord("new", "plant fern", "chat", source_ids=["summary"]),
        MemoryRecord("summary", "green", "chat", source_ids=["source"]),
        MemoryRecord("source", "leaf", "first"),
    ]
    vetted = {r.reference_id: r.text for r in rows}

    def revoke(text):
        del vetted["source"]
        return 1

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        options = dict(records=rows, session_id="later", resolver=lambda ids: vetted)
        (match,) = app.recall_authorized("plant", **options)
        assert match.reference_id == "new" and set(match.source_ids) == {"source", "summary"}
        assert not app.recall_authorized("plant", **options, count_tokens=revoke)
        assert not app.recall_authorized("plant", records=rows[:2], session_id="later")


def test_forget_in_final_resolver_cannot_return_a_retired_record(tmp_path):
    row = MemoryRecord("id", "plant fern", "source")
    done = False

    def count(text):
        nonlocal done
        done = True
        return 1

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:

        def resolve(ids):
            if done:
                app.forget(reference_id=row.reference_id)
            return {row.reference_id: row.text}

        assert not app.recall_authorized(
            "plant", records=[row], session_id="later", resolver=resolve, count_tokens=count
        )
        assert not app.records.get(row.reference_id)


def test_invalid_options_rejected_before_index_mutations(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        row = MemoryRecord("id", "project", "source")
        for invalid in (-1, 1.1, float("inf"), float("nan")):
            with pytest.raises(ValueError):
                app.recall_authorized(
                    "project", records=[row], session_id="request", keyword_min_score=invalid
                )
        with pytest.raises(ValueError, match="duplicate"):
            app.recall_authorized("project", records=[row, row], session_id="request")
        assert not app.records.get("id")


@pytest.mark.parametrize("mode", ["keyword", "hybrid"])
def test_keyword_floor_is_opt_in_for_record_search(tmp_path, mode):
    with ApplicationMemory.open(
        workspace_dir=tmp_path, subject_id="user", search_mode=mode, embedding_fallback="keyword"
    ) as app:
        app.remember("a project", reference_id="row", session_id="one")
        opts = dict(strict_min_score=True, min_score=0.6)
        assert not app.records.search("project", **opts)
        selected = app.records.search("project", **opts, keyword_min_score=0)
        assert [r.reference_id for r in selected] == ["row"]


def test_encoder_permission_error_does_not_weaken_search_policy(tmp_path):
    def blocked(texts):
        raise PermissionError("forbidden")

    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="user",
        search_mode="hybrid",
        embedding_provider=BatchEmbeddingProvider(blocked, "local", 2),
        embedding_fallback="keyword",
    ) as app:
        with pytest.raises(PermissionError, match="forbidden"):
            app.recall_authorized(
                "project",
                session_id="later",
                records=[MemoryRecord("a", "project", "earlier")],
                keyword_min_score=0,
            )


@pytest.mark.parametrize("grant", ["revision", "resolver"])
@pytest.mark.parametrize("count", [1, 2])
def test_grant_change_between_embedding_calls_stops_documents_and_query(tmp_path, grant, count):
    sent = []
    approved = [MemoryRecord(str(i), f"fern {i}", "source") for i in range(count)]
    texts = {r.reference_id: r.text for r in approved}

    def encode(batch):
        sent.append(list(batch))
        return [[1.0, 0.0] for _ in batch]

    options = (
        {"is_current": lambda: not sent}
        if grant == "revision"
        else {"resolver": lambda ids: {} if sent else texts}
    )
    provider = BatchEmbeddingProvider(encode, "local", 2, max_inputs_per_request=1)
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        search_mode="hybrid",
        embedding_provider=provider,
        embedding_fallback="keyword",
    ) as app:
        assert not app.recall_authorized("fern", session_id="q", records=approved, **options)
        # One document was authorized. No later document or query should leave.
        assert len(sent) == 1 and sent[0][0] in texts.values()


def test_retirement_during_first_batch_stops_later_submissions_without_resolver(tmp_path):
    sent = []
    rows = [MemoryRecord(str(i), f"project {i}", "source") for i in range(2)]

    def encode(batch):
        if not sent:
            remaining = next(r for r in rows if r.text not in batch)
            app.forget(reference_id=remaining.reference_id)
        sent.extend(batch)
        return [[1.0, 0.0] for _ in batch]

    provider = BatchEmbeddingProvider(encode, "local", 2, max_inputs_per_request=1)
    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        search_mode="hybrid",
        embedding_provider=provider,
        embedding_fallback="keyword",
    ) as app:
        selected = app.recall_authorized("project", session_id="q", records=rows)
        assert len(sent) == 1 and sent[0] in {r.text for r in rows}
        assert not selected


def test_raw_provider_denial_in_authorized_recall_is_not_a_keyword_fallback(tmp_path):
    class RefusingProvider:
        provider_id = model = "blocked"
        output_dimensions = 2

        def embed_documents(self, texts):
            raise PermissionError("access denied")

        def embed_query(self, query):
            raise PermissionError("access denied")

    with ApplicationMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        search_mode="hybrid",
        embedding_provider=RefusingProvider(),
        embedding_fallback="keyword",
    ) as app:
        rows = [MemoryRecord("a", "project fern", "source")]
        with pytest.raises(PermissionError, match="access denied"):
            app.recall_authorized("project", session_id="q", records=rows)
        # A legacy unscoped caller keeps its existing fallback policy.
        assert app.recall("project", session_id="q").selected_ids == ("a",)


def test_authorized_malformed_provider_response_cannot_trigger_keyword_fallback():
    from memory_remains.embeddings.openai_compatible import InvalidEmbeddingResponseError

    class InvalidProvider:
        provider_id = model = "invalid"
        output_dimensions = 2

        def embed_documents(self, texts):
            raise InvalidEmbeddingResponseError("invalid batch")

    with ApplicationMemory.temporary(
        search_mode="hybrid", embedding_provider=InvalidProvider(), embedding_fallback="keyword"
    ) as app:
        with pytest.raises(InvalidEmbeddingResponseError):
            app.recall_authorized(
                "project", session_id="q", records=[MemoryRecord("a", "project", "past")]
            )
        assert app.recall("project", session_id="q").selected_ids == ("a",)


def test_batch_adapter_uses_the_core_error_for_malformed_vectors():
    from memory_remains.embeddings.openai_compatible import InvalidEmbeddingResponseError

    provider = BatchEmbeddingProvider(lambda _: [[float("nan")]], "local", 1)
    with pytest.raises(InvalidEmbeddingResponseError):
        provider.embed_query("project")


def test_batch_conversion_denial_stops_even_unscoped_keyword_fallback():
    class Denied:
        def tolist(self):
            raise PermissionError("blocked")

    provider = BatchEmbeddingProvider(lambda _: Denied(), "local", 1)
    with ApplicationMemory.temporary(
        search_mode="hybrid", embedding_provider=provider, embedding_fallback="keyword"
    ) as app:
        app.remember("project", reference_id="a", session_id="past")
        with pytest.raises(PermissionError, match="blocked"):
            app.recall("project", session_id="q")


@pytest.mark.parametrize("denied", [True, False])
def test_wrapped_adapter_retains_refusal_and_invalid_result_policy(denied):
    from memory_remains.embeddings.openai_compatible import InvalidEmbeddingResponseError

    def encode(texts):
        if denied:
            raise PermissionError("denied")
        return []

    adapter = BatchEmbeddingProvider(encode, "local", 1)

    class Wrapped:
        def __getattr__(self, name):
            return getattr(adapter, name)

    with ApplicationMemory.temporary(
        search_mode="hybrid", embedding_provider=Wrapped(), embedding_fallback="keyword"
    ) as app:
        app.remember("project", reference_id="a", session_id="past")
        with pytest.raises(PermissionError if denied else InvalidEmbeddingResponseError):
            app.recall("project", session_id="q")
