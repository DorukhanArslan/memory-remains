"""Public behavior at the boundaries shared by archive, search and preference edits."""

import pytest

from memory_remains.application import ApplicationMemory, BatchEmbeddingProvider, MemoryRecord
from memory_remains.curation import CurationError


@pytest.mark.parametrize("resolve_text", [False, True])
def test_archive_checks_live_access_before_each_encoder_and_after_budgeting(resolve_text):
    events = []
    row = MemoryRecord("id", "fern", "earlier")

    def current():
        events.append("current")
        return True

    def resolve(ids):
        events.append("resolve")
        return {row.reference_id: row.text}

    def encode(texts):
        events.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    def count(text):
        events.append("budget")
        return 1

    provider = BatchEmbeddingProvider(encode, "local", 2)
    with ApplicationMemory.temporary(embedding_provider=provider, search_mode="hybrid") as app:
        selected = app.recall_authorized(
            "plant",
            session_id="now",
            records=[row],
            resolver=resolve if resolve_text else None,
            is_current=current,
            count_tokens=count,
        )
    assert selected == (row,)
    grant = ["resolve", "current"] if resolve_text else ["current"]
    before_encoding = ["current", *grant] if resolve_text else grant
    assert events == [
        "current",
        *grant,
        *grant,
        *before_encoding,
        "fern",
        *before_encoding,
        "plant",
        "budget",
        *grant,
    ]


@pytest.mark.parametrize("limit", [False, -1, 2**63])
def test_invalid_limits_fail_before_search_or_resolution(limit):
    def denied(ids):
        pytest.fail("Invalid requests must stop before contacting the host")

    with ApplicationMemory.temporary() as app:
        app.remember("fern", reference_id="doc", session_id="earlier")
        with pytest.raises(ValueError):
            app.records.search("fern", limit=limit, resolver=denied)
        with pytest.raises(ValueError):
            app.recall("fern", session_id="now", candidate_limit=limit, resolver=denied)


@pytest.mark.parametrize("mode", ["current", "history"])
def test_clear_field_and_unrelated_replacement_in_one_edit(mode):
    with ApplicationMemory.temporary(user_directive_mode=mode) as app:
        prefs = app.preferences
        prefs.patch({"seat": "aisle", "meal": "salad"}, sources={"seat": ["flight"]})
        prefs.patch({"seat": None, "meal": "soup", "missing": None})
        assert prefs.snapshot().values == {"meal": "soup"}
        assert not prefs.snapshot().sources
        assert [r.source_ids for r in prefs.history("seat")] == (
            [("flight",)] if mode == "history" else []
        )
        assert not prefs.patch({"seat": None}).changed


@pytest.mark.parametrize("mode", ["history", "current"])
def test_duplicate_active_fields_fail_closed_before_clearing(mode):
    with ApplicationMemory.temporary(user_directive_mode=mode) as app:
        prefs = app.preferences
        prefs.set("seat", "aisle")
        path = app.subject.memory.workspace.root / "USER.md"
        first = path.read_text()
        imported = first + "\n" + first.replace("aisle", "window")
        path.write_text(imported)
        with pytest.raises(CurationError, match="Ambiguous preference"):
            prefs.patch({"seat": None})
        assert path.read_text() == imported
