"""Lane one of the optional Active Memory plugin, including the local memory provider."""

from dataclasses import replace

import pytest

from memory_remains import Memory
from memory_remains.active_memory.trigger import (
    TriggerCandidate,
    build_trigger_recall_context,
    local_trigger_candidates,
    merge_trigger_candidates,
    select_strong_trigger_matches,
)
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.privacy import enter_session, leave_session


def _note(phrase="flight", **kwargs):
    return replace(TriggerCandidate("note", " Travel light. ", phrase, eligible=True), **kwargs)


def test_phrase_threshold_scoring_and_script_boundaries():
    assert not select_strong_trigger_matches("preflight", [_note()])
    assert not select_strong_trigger_matches("x", [_note("x", score=1)])
    assert not select_strong_trigger_matches("flight", [_note("flight booking", score=1)])
    assert not select_strong_trigger_matches("flight", [_note(score=float("nan"))])
    (only,) = select_strong_trigger_matches("FLIGHT", [_note("noise|flight flight", score=-1)])
    assert only.match_score == pytest.approx(0.68)
    (partial,) = select_strong_trigger_matches(
        "changing a flight booking", [_note("flight booking policy", score=2)]
    )
    assert partial.match_score == pytest.approx((0.8 * 2 / 3 + 0.2) * 0.8 + 0.2)
    assert select_strong_trigger_matches("a\u822a\u73edb", [_note("a;\u822a\u73ed\nother")])
    assert select_strong_trigger_matches("\U00020000", [_note("\U00020000")])


def test_all_projects_trust_ties_and_injection_limit():
    candidates = [
        TriggerCandidate("first", "Untrusted", "flight", 1),
        _note(provider_id="other"),
        _note(reference_id="z"),
        _note(fragment="L10"),
        _note(fragment="L2"),
        _note(project_keys=("a", "b"), reference_id="project", score=1),
    ]
    matches = select_strong_trigger_matches("flight", candidates, ("a",))
    assert [(m.reference_id, m.fragment) for m in matches] == [
        ("note", "L2"),
        ("note", "L10"),
        ("z", ""),
    ]
    assert (
        select_strong_trigger_matches("flight", candidates, ("a", "b"))[0].reference_id == "project"
    )


def test_context_citations_escape_and_safe_utf16_budget():
    assert build_trigger_recall_context([]) is None
    context = build_trigger_recall_context(
        select_strong_trigger_matches(
            "flight", [_note(excerpt=" <fact> ", citations=("A", "B")), _note()]
        )
    )
    assert "- &lt;fact&gt; (Source: A, B)\n- Travel light. (Source: markdown:note)" in context
    excerpt = "x" * 1797 + "\U0001f4a1"
    context = build_trigger_recall_context(
        select_strong_trigger_matches("flight", [_note(excerpt=excerpt)])
    )
    assert "- " + "x" * 1797 + "\n" in context


def test_local_catalog_and_keyword_scores_are_memory_only(tmp_path, monkeypatch):
    (tmp_path / "MEMORY.md").write_text("Choose window seats. <!-- trigger: flight -->\n")
    (tmp_path / "USER.md").write_text("Flight loyalty member. <!-- trigger: flight -->\n")
    daily = tmp_path / "memory"
    daily.mkdir()
    (daily / "2026-01-01.md").write_text("Flight secret. <!-- trigger: flight -->\n")
    with Memory.from_workspace(tmp_path, initialize=False) as memory:
        monkeypatch.setattr(
            type(memory.store), "search", lambda *a, **kw: pytest.fail("embedding path")
        )
        by_path = {c.reference_id: c for c in local_trigger_candidates(memory, "flight")}
        assert set(by_path) == {"MEMORY.md", "USER.md"}
        assert by_path["USER.md"].score > by_path["MEMORY.md"].score == 0
        matches = select_strong_trigger_matches("flight", by_path.values())
        assert len(matches) == 2
        assert matches[0].citations == ("USER.md#L1",)
        assert matches[0].provider_id == "memory-core"
        assert matches[1].excerpt.strip() == "Choose window seats."
        assert "<!--" not in build_trigger_recall_context(matches)
        (tmp_path / "MEMORY.md").unlink()
        (tmp_path / "USER.md").write_text("Replaced.")
        assert local_trigger_candidates(memory, "flight") == ()


def test_local_denies_private_sessions_and_disabled_sources_before_search(tmp_path, monkeypatch):
    (tmp_path / "MEMORY.md").write_text("Flight booking. <!-- trigger: flight -->\n")
    with Memory.from_workspace(tmp_path, initialize=False) as memory:

        def deny(*args, **kwargs):
            pytest.fail("should not even read the index")

        monkeypatch.setattr(type(memory.store), "_search_connection", deny)
        token = enter_session(True)
        try:
            assert not local_trigger_candidates(memory, "flight")
        finally:
            leave_session(token)
        denied = replace(memory, source_policy={"sources": ["memory"], "searchSources": []})
        assert not local_trigger_candidates(denied, "flight")


def test_local_filters_projects_and_rechecks_origin_before_reindex(tmp_path):
    ledger = MemoryArtifactProvenanceStore(tmp_path / "origins.sqlite")
    text = "Flight booking. <!-- project: example.org/A; example.org/B --> <!-- trigger: flight -->"
    (tmp_path / "MEMORY.md").write_text(text)
    projects = ("example.org/A", "example.org/B")
    with Memory.from_workspace(tmp_path, initialize=False, artifact_provenance=ledger) as memory:
        assert not local_trigger_candidates(memory, "flight", projects[:1])
        (hit,) = local_trigger_candidates(memory, "flight", projects)
        assert hit.project_keys == projects
        assert hit.eligible and hit.score > 0
        ledger.record_write(
            workspace_dir=tmp_path,
            relative_path="MEMORY.md",
            content_before=text,
            content_after=text,
            origin_class="untrusted",
            observed_at=123,
        )
        assert not local_trigger_candidates(memory, "flight", projects)
    with Memory.from_workspace(tmp_path, initialize=False, artifact_provenance=ledger) as memory:
        assert not local_trigger_candidates(memory, "flight", projects)


def test_provider_duplicates_prefer_eligible_then_scored_copies_of_same_revision():
    scored = _note(score=0.8)
    second = _note(revision="newer")
    assert merge_trigger_candidates(
        [_note(eligible=False, score=1), _note(), scored, second, _note(eligible=False, score=2)]
    ) == (scored, second)


def test_message_is_prepared_once_only_after_usable_trigger(monkeypatch):
    from memory_remains.active_memory import trigger

    prepared = []
    lower = trigger.lowercase

    def track(text):
        prepared.append(text)
        return lower(text)

    monkeypatch.setattr(trigger, "lowercase", track)
    message = "Booking a flight"
    assert not select_strong_trigger_matches(message, [_note(";| ;\n"), _note("! x")])
    assert message not in prepared
    select_strong_trigger_matches(message, [_note(), _note("flight;booking")])
    assert prepared.count(message) == 1


def test_curated_lookup_survives_unavailable_keyword_search(tmp_path, monkeypatch):
    import sqlite3

    (tmp_path / "MEMORY.md").write_text("Flight booking. <!-- trigger: flight -->")
    with Memory.from_workspace(tmp_path, initialize=False) as memory:

        def unavailable(*args, **kwargs):
            raise sqlite3.OperationalError("lexical provider unavailable")

        monkeypatch.setattr(type(memory.store), "search_memory_keywords", unavailable)
        (hit,) = local_trigger_candidates(memory, "flight")
        assert hit.score == 0 and hit.eligible


def test_scored_hits_can_extend_the_curated_window(tmp_path, monkeypatch):
    from memory_remains.active_memory import trigger

    monkeypatch.setattr(trigger, "_CURATED_LIMIT", 1)
    (tmp_path / "MEMORY.md").write_text("Window seats. <!-- trigger: flight -->")
    (tmp_path / "USER.md").write_text("Flight booking. <!-- trigger: flight -->")
    with Memory.from_workspace(tmp_path, initialize=False) as memory:
        assert len(local_trigger_candidates(memory, "unrelated")) == 1
        hits = local_trigger_candidates(memory, "flight")
        assert [h.reference_id for h in hits] == ["MEMORY.md", "USER.md"]
        assert hits[1].score > 0


def test_local_rejects_invalid_project_annotation_and_symlink_replacement(tmp_path):
    (tmp_path / "MEMORY.md").write_text(
        "Flight booking. <!-- project: ; --> <!-- trigger: flight -->"
    )
    note = tmp_path / "USER.md"
    note.write_text("Flight booking. <!-- trigger: flight -->")
    with Memory.from_workspace(tmp_path, initialize=False) as memory:
        (hit,) = local_trigger_candidates(memory, "flight")
        assert hit.reference_id == "USER.md"
        target = note.rename(tmp_path / "moved")
        note.symlink_to(target)
        assert not local_trigger_candidates(memory, "flight")


def test_local_provider_declines_managers_without_a_trusted_sqlite_catalog(tmp_path):
    from unittest.mock import Mock

    from memory_remains.application.native_core import NativeCore

    with Memory.from_workspace(tmp_path, initialize=False) as memory:
        backend = Mock(spec=NativeCore)
        assert local_trigger_candidates(replace(memory, store=backend), "flight") == ()
        backend.search.assert_not_called()
