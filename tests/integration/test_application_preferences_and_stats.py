"""Application-level preference edits and safe event snapshots."""

import pytest

from memory_remains.application import ApplicationMemory
from memory_remains.application.stats import TurnStats
from memory_remains.curation import CurationError


@pytest.fixture
def app(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="sample") as app:
        yield app


def test_stats_collect_only_safe_completed_events(app):
    stats = TurnStats()
    stats({"type": "memory.recall.recorded", "query": "private"})
    stats({"type": "memory.recall.skipped"})
    stats({"type": "memory.promotion.applied", "applied": 3, "path": "private"})
    stats({"type": "memory.promotion.applied", "applied": True})
    stats({"type": "memory.promotion.applied", "applied": -1})
    for phase, outcome in [
        ("light", "completed"),
        ("rem", "cancelled"),
        ("private", "completed"),
        ("deep", "completed"),
        ("light", "completed"),
    ]:
        stats({"type": "memory.dream.completed", "phase": phase, "outcome": outcome})
    expected = {"phases": ["light", "deep", "light"], "promotions": 3, "recalls": 1}
    assert stats.snapshot() == expected
    stats.snapshot()["phases"].clear()
    with app.session(session_id="private", private=True):
        stats({"type": "memory.recall.recorded"})
        hidden = TurnStats()
        assert stats.snapshot() == {"phases": [], "promotions": 0, "recalls": 0}
    hidden({"type": "memory.recall.recorded"})
    assert hidden.snapshot() == {"phases": [], "promotions": 0, "recalls": 0}
    assert stats.snapshot() == expected


def test_patch_per_field_and_override(app):
    prefs = app.preferences
    prefs.patch(
        {"color": "blue", "length": "short", "alerts": "off"},
        sources={"color": ["a"], "length": ["b", "c"]},
    )
    prefs.patch({"alerts": "on", "length": "short"})
    assert prefs.snapshot().sources == {"color": ("a",), "length": ("b", "c")}
    assert prefs.snapshot(allowed_ids=["a", "b"]).values == {"color": "blue", "alerts": "on"}
    assert prefs.snapshot(allowed_ids=[]).values == {"alerts": "on"}
    prefs.patch({"color": "green", "alerts": None})
    assert prefs.snapshot().sources == {"length": ("b", "c")}
    assert prefs.snapshot().values == {"color": "green", "length": "short"}
    assert prefs.history("color")[0].source_ids == ("a",)
    assert prefs.history("alerts")[-1].value == "on"
    assert not prefs.patch({}).changed
    assert not prefs.patch({"length": "short"}).changed
    assert prefs.patch({"length": "short"}, sources={"length": []}).changed
    assert not prefs.snapshot().sources


def test_patch_rejects_bad_batch_without_partial_write(app):
    prefs = app.preferences
    prefs.patch({"color": "violet"})
    app.forget(reference_id="dead")
    with pytest.raises(CurationError):
        prefs.patch({"color": None, "name": "Brook"}, sources={"name": ["dead"]})
    with pytest.raises(ValueError):
        prefs.patch({"color": "red"}, sources={"other": ["a"]})
    with pytest.raises(ValueError):
        prefs.patch({"color": None}, sources={"color": ["a"]})
    with pytest.raises(ValueError):
        prefs.patch({"color": "red", "name": " "})
    assert prefs.snapshot().values == {"color": "violet"}
    assert not prefs.history()


def test_private_snapshot_and_patch_are_inert(app):
    app.preferences.set("detail", "brief")
    with app.session(session_id="hidden", private=True) as session:
        bound = session.preferences
        assert not app.preferences.snapshot().values
        assert not app.preferences.patch({"detail": "long"}).changed
    assert not bound.snapshot().values
    assert not bound.patch({"detail": None}).changed
    assert app.preferences.get("detail") == "brief"


def test_migrate_legacy_sources_with_authorization(app):
    prefs = app.preferences
    prefs.accept(
        {
            "ui.name": "Alex",
            "ref.name": "a",
            "ui.color": "teal",
            "ref.color": "b",
            "ui.style": "short",
            "custom.color": "green",
        }
    )
    legacy = dict(prefix="ui.", legacy_source_prefix="ref.")
    allowed = prefs.snapshot(**legacy, allowed_ids=["a"])
    assert allowed.values == {"name": "Alex", "style": "short"}
    assert allowed.sources == {"name": ("a",)}
    edited = allowed.override({"style": "full", "name": "Alex"})
    assert edited.sources == {"name": ("a",)}
    assert not edited.override({"name": "Rowan"}).sources
    prefs.patch(edited.values, sources=edited.sources, **legacy)
    assert prefs.sources("ui.name") == ("a",)
    assert prefs.get("ref.name") is None
    assert prefs.get("ref.color") == "b"
    assert prefs.get("custom.color") == "green"
    assert not prefs.history("ref.name")
    app.forget(reference_id="b")
    assert prefs.snapshot(**legacy).values == {"name": "Alex", "style": "full"}


def test_legacy_ownership_must_be_unambiguous(app):
    prefs = app.preferences
    prefs.accept({"ui.color": "blue", "ref.color": "a"})
    prefs.set("ui.color", "red", source_ids=["b"])
    with pytest.raises(CurationError):
        prefs.snapshot(prefix="ui.", legacy_source_prefix="ref.")
    with pytest.raises(ValueError):
        prefs.patch({"color": "blue"}, prefix="ui.", legacy_source_prefix="ui.")


def test_legacy_manual_change_and_retry_keep_unrelated_sources(app):
    prefs = app.preferences
    legacy = dict(prefix="ui.", legacy_source_prefix="ref.")
    prefs.accept({"ui.name": "Robin", "ui.length": "short", "ref.name": "x", "ref.length": "y"})
    assert not prefs.patch({"name": "Robin"}, **legacy).changed
    assert prefs.snapshot(**legacy).sources == {"name": ("x",), "length": ("y",)}
    prefs.patch({"name": "Taylor"}, **legacy)
    assert prefs.snapshot(**legacy).sources == {"length": ("y",)}
    assert prefs.get("ui.name") == "Taylor"
    assert not prefs.history("ui.name")
    assert not prefs.get("ref.name")
    prefs.patch({"length": None}, **legacy)
    assert prefs.snapshot(**legacy).values == {"name": "Taylor"}
    assert not prefs.get("ref.length")


def test_conflict_on_second_field_leaves_first_unchanged(app):
    prefs = app.preferences
    path = app.subject.memory.workspace.root / "USER.md"
    path.write_text('- Preference[theme] = "manual"\n')
    prefs.set("color", "mauve")
    before = path.read_bytes()
    with pytest.raises(CurationError):
        prefs.patch({"color": "teal", "theme": "manual"})
    assert path.read_bytes() == before
    assert prefs.snapshot().values == {"color": "mauve"}


def test_stat_snapshot_after_automatic_dreaming(tmp_path):
    stats = TurnStats()
    with ApplicationMemory.open(
        workspace_dir=tmp_path, subject_id="sample", dreaming=True, on_event=stats
    ) as memory:
        memory.subject.memory.curator().append_daily_note("Focus on the ceramic collection.")
        memory.subject.memory.search("ceramic")
    assert stats.snapshot()["phases"] == ["light", "rem", "deep"]


def test_projected_live_matches_do_not_enter_counters(app):
    stats = TurnStats()
    rows = [
        dict(path="MEMORY.md", snippet="source=memory/day", private="denied", score=0.6),
        dict(path="memory/2026-01-01.md", snippet="approved"),
        dict(path="USER.md", snippet="nickname"),
        dict(path="/tmp/other", snippet="secret"),
    ]
    with app.session(session_id="private", private=True):
        assert stats.note_matches(rows) == []
    matches = stats.note_matches(rows)
    assert matches == [{"path": "MEMORY.md", "snippet": "source=memory/day", "score": 0.6}, rows[1]]
    assert stats.search_hits == 4 and stats.promoted_hits == 1
    assert "approved" not in repr(vars(stats))
