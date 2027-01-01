"""A previously approved row is never evidence of permission on a later turn."""

from memory_remains.application import ApplicationMemory, BatchEmbeddingProvider, MemoryRecord


def test_missing_parent_in_current_snapshot_is_not_resolved_from_storage(tmp_path):
    sent = []

    def encode(texts):
        sent.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    options = dict(
        workspace_dir=tmp_path,
        subject_id="case",
        embedding_provider=BatchEmbeddingProvider(encode, "fixture", 2),
        search_mode="hybrid",
    )
    with ApplicationMemory.open(**options) as app:
        app.remember("A previous approval", reference_id="root", session_id="first")
    with ApplicationMemory.open(**options) as app:
        current = MemoryRecord("derived", "Private fern note", "second", source_ids=["root"])
        result = app.recall_authorized("fern", session_id="third", records=[current])
        assert sent == []
        assert result == ()
        assert app.records.get("derived") is None
        assert app.records.get("root") is not None


def test_revoked_archive_result_is_not_released_after_budgeting(tmp_path):
    current = True

    def count_tokens(_text):
        nonlocal current
        current = False
        return 1

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="case") as app:
        row = MemoryRecord("original", "Red maple", "first")
        result = app.recall_authorized(
            "maple",
            session_id="later",
            records=[row],
            is_current=lambda: current,
            count_tokens=count_tokens,
        )
        assert not current
        assert result == ()


def test_changed_ancestor_text_invalidates_derived_claim_even_if_id_stays(tmp_path):
    source = MemoryRecord("source", "The project has approval", "first")
    summary = MemoryRecord("summary", "Approved fern launch", "second", source_ids=["source"])
    rows = [summary, source]
    approved = {row.reference_id: row.text for row in rows}

    def count_tokens(_text):
        approved["source"] = "The project was cancelled"
        return 1

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="case") as app:
        options = dict(session_id="later", records=rows, resolver=lambda refs: approved)
        assert app.recall_authorized("fern", **options) == (summary,)
        assert not app.recall_authorized("fern", **options, count_tokens=count_tokens)
        assert approved["source"] != source.text
