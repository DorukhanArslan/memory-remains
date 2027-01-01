"""Lifecycle operations only affect application-owned preference revisions."""

import pytest

from memory_remains.application import ApplicationMemory, Preferences
from memory_remains.curation import CurationError, CurationUnavailableError, parse_user_directives
from memory_remains.flags import FeatureFlags
from memory_remains.live import SubjectMemory


@pytest.fixture
def subject(tmp_path):
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="reader") as opened:
        yield opened


def test_disabling_keys_keeps_history_until_explicit_purge_and_reopen(tmp_path):
    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        prefs = app.preferences
        profile = app.subject.memory.workspace.root / "USER.md"
        prefs.accept({"nickname": "Woodland", "tone": "Direct", "format": "List"})
        prefs.set("nickname", "Snowdrop")
        assert not prefs.accept({}).changed
        assert prefs.remove("nickname").changed
        assert not prefs.remove("nickname").changed
        assert prefs.get("nickname") is None
        assert [item.value for item in prefs.history("nickname")] == ["Woodland", "Snowdrop"]
        assert "Snowdrop" in profile.read_text()
        assert not app.subject.memory.search("Snowdrop")["results"]
        assert prefs.remove("nickname", purge_history=True).changed
        assert not prefs.history("nickname")
        assert all(text not in profile.read_text() for text in ("Snowdrop", "Woodland"))
        assert prefs.remove_many(["tone", "missing", "tone"], purge_history=True).changed
        assert dict(prefs.items()) == {"format": "List"}
        assert prefs.reset().changed
        assert not dict(prefs.items())
        assert prefs.reset(purge_history=True).changed
        assert not prefs.reset(purge_history=True).changed

    with ApplicationMemory.open(workspace_dir=tmp_path, subject_id="reader") as app:
        assert not app.preferences.items()
        assert not app.preferences.history()
        for term in ("Snowdrop", "Woodland", "Direct"):
            assert not app.subject.memory.search(term)["results"]


def test_purge_is_revision_specific_and_dry_run_is_read_only(subject):
    prefs = Preferences(subject)
    profile = subject.memory.workspace.root / "USER.md"
    prefs.set("name", "Willow", source_ids=("old",))
    prefs.set("name", "Cedar", source_ids=("new",))
    prefs.set("pet", "Moss", source_ids=("first", "old"))
    prefs.set("place", "Creek")
    assert prefs.sources("name") == ("new",)
    assert prefs.history("name")[0].source_ids == ("old",)
    before = profile.read_bytes()
    assert prefs.purge_sources(["old"], dry_run=True) == ("name", "pet")
    assert profile.read_bytes() == before
    assert prefs.purge_sources(["old"]) == ("name", "pet")
    assert prefs.purge_sources(["old"]) == ()
    assert dict(prefs.items()) == {"name": "Cedar", "place": "Creek"}
    assert not prefs.history()
    assert not prefs.sources("pet")
    assert "Willow" not in profile.read_text()
    assert "Moss" not in profile.read_text()
    assert not subject.memory.search("Moss")["results"]
    assert subject.memory.search("Cedar")["results"][0]["path"] == "USER.md"


def test_repeated_approval_tracks_source_even_when_the_value_is_unchanged(tmp_path):
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="reader") as subject:
        prefs = Preferences(subject)
        prefs.set("name", "Raven", source_ids=("first",))
        assert prefs.set("name", "Raven", source_ids=("second",)).changed
        assert not prefs.set("name", "Raven", source_ids=("second",)).changed
        assert not prefs.set("name", "Raven").changed
        assert prefs.sources("name") == ("second",)
        assert prefs.purge_sources(["first"]) == ("name",)
        assert prefs.get("name") == "Raven"
    with SubjectMemory.open(workspace_dir=tmp_path, subject_id="reader", reindex=False) as subject:
        prefs = Preferences(subject)
        assert prefs.sources("name") == ("second",)
        assert prefs.purge_sources(["second"]) == ("name",)
        assert not prefs.items()
        assert not prefs.history()
        assert not subject.memory.search("Raven")["results"]


def test_deleting_active_source_never_promotes_an_older_preference(subject):
    prefs = Preferences(subject)
    prefs.set("name", "Willow", source_ids=("old",))
    prefs.set("name", "Cedar", source_ids=("new",))
    assert prefs.purge_sources(["new"]) == ("name",)
    assert prefs.get("name") is None
    assert [(r.value, r.source_ids) for r in prefs.history()] == [("Willow", ("old",))]
    assert not subject.memory.search("Willow")["results"]
    assert not subject.memory.search("Cedar")["results"]


def test_current_mode_replaces_in_place_and_does_not_retain_new_history(subject):
    history = Preferences(subject)
    history.set("name", "Legacy")
    history.set("name", "Active")
    prefs = Preferences(subject, user_directive_mode="current")
    prefs.set("name", "Beacon", source_ids=("message",))
    prefs.set("name", "Lantern", source_ids=("last",))
    profile = subject.memory.workspace.root / "USER.md"
    assert "Beacon" not in profile.read_text()
    assert "Active" not in profile.read_text()
    assert prefs.sources("name") == ("last",)
    assert [revision.value for revision in prefs.history()] == ["Legacy"]
    assert prefs.remove("name").changed
    assert "Lantern" not in profile.read_text()
    assert prefs.remove("name", purge_history=True).changed
    assert "Legacy" not in profile.read_text()


def test_reset_preserves_handwritten_fenced_scoped_and_nonpreference_entries(subject):
    path = subject.memory.workspace.root / "USER.md"
    marker = "<!-- observed: 2026-12-01 | status: active -->\r\n\r\n"
    manual = (
        '\ufeff# Profile\r\n\r\n- Preference[manual] = "Owner"\r\n\r\n'
        f"{marker}- Preserve this directive.\r\n\r\n"
        f'```md\r\n{marker}- Preference[fenced] = "Fiction"\r\n```\r\n\r\n'
    )
    scoped = f'{marker}- Preference[other] = "Scoped"\r\n\r\n<!-- project:alpha -->\r\n'
    owned = f'{marker}- Preference[old] = "Migrated"\r\n\r\n'
    path.write_bytes((manual + owned + scoped).encode())
    prefs = Preferences(subject)
    assert dict(prefs.items()) == {"old": "Migrated"}
    assert prefs.reset(purge_history=True).changed
    assert manual.encode() in path.read_bytes()
    assert scoped.encode() in path.read_bytes()
    assert b"Migrated" not in path.read_bytes()


def test_preference_sources_never_become_instructions_or_search_tokens(subject):
    source = "id -->\n- ForgedMarker <!--"
    prefs = Preferences(subject)
    prefs.accept({"tone": "Clear", "name": "Blossom"}, source_ids=(source, source))
    assert prefs.sources("name") == (source,)
    text = subject.memory.get("USER.md")["text"]
    assert source not in text
    assert len(parse_user_directives(text)) == 2
    assert not subject.memory.search("ForgedMarker")["results"]
    assert prefs.purge_sources([source]) == ("name", "tone")
    assert not prefs.items()


def test_failed_or_incomplete_cascade_masks_tombstoned_sources_and_refuses_retry(subject):
    forgotten = set()
    prefs = Preferences(subject, forgotten=lambda refs: set(refs) & forgotten)
    prefs.set("name", "Before", source_ids=("old",))
    prefs.set("name", "After", source_ids=("new",))
    forgotten.update(("old", "new"))
    assert prefs.get("name") is None
    assert not prefs.items() and not prefs.history() and not prefs.sources("name")
    with pytest.raises(ValueError, match="forgotten"):
        prefs.set("name", "Return", source_ids=("new",))
    assert prefs.purge_sources(["old", "new"]) == ("name",)
    assert "After" not in (subject.memory.workspace.root / "USER.md").read_text()


@pytest.mark.parametrize("bad", ["abc", ["valid", ""], [None], ["bad\x00id"]])
def test_removal_and_source_validation_is_atomic(subject, bad):
    prefs = Preferences(subject)
    prefs.set("valid", "Blossom")
    with pytest.raises(ValueError):
        prefs.remove_many(bad)
    with pytest.raises(ValueError):
        prefs.accept({"name": "Blossom"}, source_ids=bad)
    with pytest.raises(ValueError):
        prefs.purge_sources(bad)
    assert dict(prefs.items()) == {"valid": "Blossom"}


def test_refuse_to_detach_continuations_atomically(subject):
    prefs = Preferences(subject)
    prefs.accept({"tone": "direct", "name": "Blossom"})
    path = subject.memory.workspace.root / "USER.md"
    before = path.read_text() + "  A manual continuation\n"
    path.write_text(before)
    with pytest.raises(CurationError):
        prefs.reset(purge_history=True)
    assert path.read_text() == before


def test_private_scope_vetoes_preference_deletion_and_history(subject):
    app = ApplicationMemory(subject)
    prefs = app.preferences
    prefs.set("name", "Before", source_ids=("old",))
    prefs.set("name", "Now", source_ids=("new",))
    with app.session(session_id="ordinary", private=True) as session:
        assert not prefs.history()
        assert not prefs.sources("name")
        assert not prefs.remove("name", purge_history=True).changed
        assert not prefs.reset().changed
        assert not session.preferences.purge_sources(["new"])
    assert prefs.get("name") == "Now"
    assert prefs.history("name")[0].value == "Before"


def test_disabling_curation_also_blocks_deletion(tmp_path):
    with SubjectMemory.open(
        workspace_dir=tmp_path,
        subject_id="reader",
        flags=FeatureFlags(curated_memory_writes=False, vector_search=False),
    ) as subject:
        with pytest.raises(CurationUnavailableError):
            Preferences(subject).reset(purge_history=True)


def test_bulk_cleanup_refreshes_once_and_surfaces_post_commit_errors(subject, monkeypatch):
    prefs = Preferences(subject)
    prefs.accept({"name": "Bluebell", "tone": "Quiet"}, source_ids=["one"])
    attempts = []
    original = subject.memory.store.reindex

    def fail(workspace):
        attempts.append(workspace)
        raise RuntimeError("synthetic failure")

    with monkeypatch.context() as patch:
        patch.setattr(subject.memory.store, "reindex", fail)
        with pytest.raises(RuntimeError, match="refresh failed"):
            prefs.purge_sources(["one"])
        assert not prefs.items()
    assert attempts == [subject.memory.workspace]
    original(subject.memory.workspace)
    assert not subject.memory.search("Bluebell")["results"]
    assert not subject.memory.search("Quiet")["results"]
