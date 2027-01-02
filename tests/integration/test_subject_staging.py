"""Replace host projections while retaining the live record store and its deletion fences."""

import pytest

from memory_remains.application import ApplicationMemory
from memory_remains.application.staging import stage_subject_update
from memory_remains.embeddings import FakeEmbeddingProvider


def _open(root):
    return ApplicationMemory.open(
        workspace_dir=root,
        subject_id="reader",
        embedding_provider=FakeEmbeddingProvider(),
        search_mode="hybrid",
    )


def _seed(root):
    with _open(root) as app:
        app.forget(reference_id="previously-retired")
        for ref in ("blue", "red"):
            app.remember(ref, reference_id=ref, session_id="s")
        app.remember("mixed", reference_id="both", source_ids=["blue", "red"], session_id="s")
        assert app.records.sync().embedded == 3
        app.subject.memory.curator().append_daily_note("blue", date="2026-11-01")
        app.preferences.set("tone", "old", source_ids=["both"])
        return app.subject.memory.workspace.root


def test_stage_preserves_surviving_vector_and_prior_retirements(tmp_path):
    root = _seed(tmp_path)
    retired = ["blue", "missing"]
    with stage_subject_update(
        workspace_dir=tmp_path, subject_id="reader", profile_only=False, retire=retired
    ) as stage:
        assert ApplicationMemory(stage.previous).preferences.get("tone") == "old"
        stage.subject.memory.curator().append_daily_note("red", date="2026-11-02")
        ApplicationMemory(stage.subject).preferences.set("tone", "old", source_ids=["both"])
        (stage.subject.memory.workspace.root / "discard.md").write_text("unapproved")
        stage.publish()
        assert not (root / "memory/2026-11-01.md").exists()
        assert (root / "memory/2026-11-02.md").is_file()
        assert not (root / "discard.md").exists()
        with pytest.raises(RuntimeError):
            stage.publish()
    with _open(tmp_path) as app:
        ids = ["blue", "both", "missing", "previously-retired"]
        assert app.records.forgotten(ids) == set(ids)
        assert [r.reference_id for r in app.records.recent()] == ["red"]
        assert app.records.sync().embedded == 0
        assert not app.preferences.get("tone")
        assert not app.subject.memory.search("blue")["results"]


def test_host_failure_rolls_back_publication_and_local_retirement(tmp_path):
    root = _seed(tmp_path)
    with pytest.raises(RuntimeError, match="host commit"):
        with stage_subject_update(
            workspace_dir=tmp_path, subject_id="reader", profile_only=False, retire=["blue"]
        ) as stage:
            stage.subject.memory.curator().append_daily_note("red", date="2026-11-02")
            stage.publish()
            raise RuntimeError("host commit")
    assert (root / "memory/2026-11-01.md").is_file()
    assert not (root / "memory/2026-11-02.md").exists()
    with _open(tmp_path) as app:
        assert app.preferences.get("tone") == "old"
        assert not app.records.forgotten(["blue", "both"])
        assert app.records.get("both")
        assert app.records.sync().embedded == 0


def test_profile_only_and_discard(tmp_path):
    root = _seed(tmp_path)
    options = dict(workspace_dir=tmp_path, subject_id="reader", profile_only=True)
    with stage_subject_update(**options) as update:
        ApplicationMemory(update.subject).preferences.set("tone", "new")
    with pytest.raises(RuntimeError):
        update.publish()
    with stage_subject_update(**options) as update:
        assert ApplicationMemory(update.previous).preferences.get("tone") == "old"
        update.publish()
    assert (root / "memory/2026-11-01.md").is_file()
    with _open(tmp_path) as app:
        assert not app.preferences.get("tone")
        assert app.records.get("both")
        with app.session(session_id="s", private=True), pytest.raises(ValueError):
            with stage_subject_update(**options):
                pytest.fail("private staging must be rejected")


@pytest.mark.parametrize(
    "name",
    [
        "subjects",
        "subjects/reader",
        "subjects/reader/memory",
        "subjects/reader/.application",
        "subjects/reader/USER.md",
    ],
)
def test_stage_does_not_follow_redirects(tmp_path, name):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace / name
    link.parent.mkdir(parents=True)
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        with stage_subject_update(
            workspace_dir=workspace, subject_id="reader", profile_only=False, retire=["blue"]
        ) as stage:
            stage.publish()
    assert not list(outside.iterdir())


@pytest.mark.parametrize("file", ["README.md", "memory/custom/notes.md", ".application/extra.txt"])
def test_full_replacement_refuses_unmanaged_files(tmp_path, file):
    root = _seed(tmp_path)
    unexpected = root / file
    unexpected.parent.mkdir(parents=True, exist_ok=True)
    unexpected.write_text("User content")
    with pytest.raises(ValueError, match="Unmanaged"):
        with stage_subject_update(
            workspace_dir=tmp_path, subject_id="reader", profile_only=False, retire=["blue"]
        ) as update:
            update.publish()
    assert unexpected.read_text() == "User content"
    assert (root / "memory/2026-11-01.md").is_file()
    with _open(tmp_path) as app:
        assert app.records.get("blue")
        assert not app.records.forgotten(["blue"])


def test_profile_refresh_cannot_republish_retired_source_history(tmp_path):
    root = _seed(tmp_path)
    with stage_subject_update(
        workspace_dir=tmp_path, subject_id="reader", profile_only=True
    ) as update:
        staged = ApplicationMemory(update.subject)
        staged.preferences.set("tone", "secret", source_ids=["previously-retired"])
        staged.preferences.set("tone", "recent")
        staged.preferences.set("color", "secret", source_ids=["previously-retired"])
        update.publish()
    assert "secret" not in (root / "USER.md").read_text()
    with _open(tmp_path) as app:
        assert dict(app.preferences.items()) == {"tone": "recent"}


def test_unsafe_staged_daily_file_preserves_live_files(tmp_path):
    root = _seed(tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("Unapproved text")
    with pytest.raises(ValueError):
        with stage_subject_update(
            workspace_dir=tmp_path, subject_id="reader", profile_only=False, retire=["blue"]
        ) as update:
            (update.subject.memory.workspace.root / "memory/2026-11-02.md").symlink_to(outside)
            update.publish()
    assert outside.read_text() == "Unapproved text"
    assert (root / "memory/2026-11-01.md").is_file()
    with _open(tmp_path) as app:
        assert app.records.get("blue")


def test_profile_only_refreshes_open_core_index_and_restores_on_rollback(tmp_path):
    with _open(tmp_path) as app:
        app.preferences.set("name", "Snowdrop")
        memory = app.subject.memory
        memory.curator().append_daily_note("Treehouse", date="2026-11-03")
        assert memory.search("Snowdrop")["results"]
        options = dict(workspace_dir=tmp_path, subject_id="reader", profile_only=True)
        with pytest.raises(RuntimeError, match="host commit"):
            with stage_subject_update(**options) as update:
                update.publish()
                assert not memory.search("Snowdrop")["results"]
                assert memory.search("Treehouse")["results"]
                raise RuntimeError("host commit")
        assert memory.search("Snowdrop")["results"]
        with stage_subject_update(**options) as update:
            ApplicationMemory(update.subject).preferences.set("name", "Sunrise")
            update.publish()
        assert not memory.search("Snowdrop")["results"]
        assert memory.search("Sunrise")["results"]
        assert memory.search("Treehouse")["results"]


def test_publication_checks_current_and_historical_sources_in_one_read(tmp_path, monkeypatch):
    from memory_remains.application import preferences

    with stage_subject_update(
        workspace_dir=tmp_path, subject_id="reader", profile_only=True
    ) as update:
        staged = ApplicationMemory(update.subject)
        staged.preferences.set("tone", "warm", source_ids=["earlier"])
        staged.preferences.set("tone", "formal", source_ids=["later"])
        reads = []
        parse = preferences._entries

        def track(content):
            rows = parse(content)
            reads.append({ref for row in rows for ref in row.revision.source_ids})
            return rows

        monkeypatch.setattr(preferences, "_entries", track)
        update.publish()
        assert reads == [{"earlier", "later"}]
