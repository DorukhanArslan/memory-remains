"""Keep historical USER.md directives recoverable outside automatic recall."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

from memory_remains import FeatureFlags, HostKit, Memory, MemoryConfig, SessionState
from memory_remains.bootstrap import build_workspace_context, load_workspace_bootstrap_files
from memory_remains.bootstrap._js import utf16_len
from memory_remains.curation import (
    CurationConflictError,
    CurationError,
    MemoryCurator,
    parse_user_directives,
    upsert_user_directive_text,
)
from memory_remains.embeddings import FakeEmbeddingProvider
from memory_remains.index.sqlite_store import MemoryIndexSourceChangedError, SQLiteMemoryStore

OLD = "Prefer rubyquartz."
NEW = "Prefer viridianopal."
PLAIN = "Always use plainonyx."
DAY = "2026-09-25"
HISTORY = f"<!-- observed: 2025-01-01 | status: superseded -->\n\n- {OLD}\n"
ACTIVE = f"<!-- observed: {DAY} | status: active -->\n\n- {NEW}\n"
PROFILE = f"# Profile\n\n- {PLAIN}\n\n{HISTORY}\n{ACTIVE}"


def _open(root: Path, **kwargs) -> Memory:
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    return Memory.from_workspace(root, config=config, initialize=False, **kwargs)


def _prompt(root: Path, **kwargs) -> str:
    return build_workspace_context(root, **kwargs).prompt_text


def _assert_current(memory: Memory) -> None:
    session = SessionState.new(session_key="agent:main:main", session_id="profile")
    turn = HostKit(memory).before_turn(session, ensure=False)
    assert NEW in turn.system_prompt
    assert OLD not in turn.system_prompt
    assert "observed:" not in turn.system_prompt
    assert not memory.search("rubyquartz")["results"]
    assert not memory.search("superseded")["results"]
    assert not memory.search("observed")["results"]
    current = memory.search("viridianopal")["results"]
    assert len(current) == 1 and NEW in current[0]["snippet"]
    assert OLD in memory.get("USER.md")["text"]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("ending", ["", "\n"])
def test_legacy_profile_preserves_source_and_line_citations(tmp_path, newline, ending):
    raw = (PROFILE.rstrip("\n") + ending).replace("\n", newline).encode()
    profile = tmp_path / "USER.md"
    profile.write_bytes(raw)
    with _open(tmp_path) as memory:
        _assert_current(memory)
        assert PLAIN in _prompt(tmp_path)
        assert len(parse_user_directives(profile.read_text())) == 2
        files = load_workspace_bootstrap_files(tmp_path)
        assert OLD in next(f.content for f in files if f.name == "USER.md")
        for word, line in [("plainonyx", 3), ("viridianopal", 11)]:
            hit, = memory.search(word)["results"]
            assert hit["startLine"] <= line <= hit["endLine"]
            content = memory.get(
                hit["path"], from_line=hit["startLine"], lines=hit["endLine"] - hit["startLine"] + 1,
            )["text"]
            assert word in content and OLD not in content and "observed:" not in content
    assert profile.read_bytes() == raw
    assert not (tmp_path / "memory").exists()


def test_sdk_supersession_reindexes_same_turn_and_after_reopen(tmp_path):
    with _open(tmp_path) as memory:
        curator = memory.curator()
        curator.upsert_user_directive(OLD, observed="2025-01-01")
        assert memory.search("rubyquartz")["results"]
        result = curator.upsert_user_directive(NEW, supersede=OLD, observed=DAY)
        assert result.action == "superseded" and result.after_write_error is None
        _assert_current(memory)
        assert (tmp_path / "USER.md").read_text() == HISTORY + "\n" + ACTIVE
        assert not curator.upsert_user_directive(NEW).changed
    for reindex in [False, True]:
        with _open(tmp_path, reindex=reindex) as reopened:
            _assert_current(reopened)


@pytest.mark.parametrize("kind", ["main", "cron"])
def test_project_filter_uses_original_boundaries_before_shortening_profile(tmp_path, kind):
    private = "example.org/Private"
    raw = (
        f"- Hidden. <!-- project: {private} -->\n\n{HISTORY.replace(OLD, OLD + ' <!-- project: ' + private + ' -->')}"
        f"  Keep this private detail.\n\n{ACTIVE}"
    )
    (tmp_path / "USER.md").write_text(raw)
    public = _prompt(tmp_path, session_kind=kind)
    assert "Hidden." not in public and "private detail" not in public
    assert OLD not in public and NEW in public and "observed:" not in public
    authorized = _prompt(tmp_path, session_kind=kind, active_project_keys=[private])
    assert "Hidden." in authorized and "private detail" in authorized
    assert OLD not in authorized and NEW in authorized and "observed:" not in authorized


def test_removing_a_private_neighbor_cannot_detach_the_history_marker(tmp_path):
    raw = "- Hidden. <!-- project: example.org/Private -->\n\n" + HISTORY + ACTIVE
    (tmp_path / "USER.md").write_text(raw)
    prompt = _prompt(tmp_path)
    assert "Hidden." not in prompt and OLD not in prompt and NEW in prompt


@pytest.mark.parametrize("wrapper", [
    "~~~md\n{}~~~\n", "```md\n{}```\n", "<pre>\n{}</pre>\n",
    "> {}\n", "    {}\n", "- Description.\n  {}\n",
])
def test_examples_do_not_become_directives_or_write_targets(tmp_path, wrapper):
    indent = wrapper.split("{}")[0].split("\n")[-1]
    example = wrapper.format(ACTIVE.rstrip("\n").replace("\n", "\n" + indent) + "\n")
    (tmp_path / "USER.md").write_text(example + "\n" + HISTORY)
    prompt = _prompt(tmp_path)
    assert NEW in prompt and "status: active" in prompt
    assert OLD not in prompt
    with pytest.raises(CurationError, match="no active directive"):
        upsert_user_directive_text(example, OLD, supersede=NEW, observed=DAY)


@pytest.mark.parametrize("invalid", [
    HISTORY.replace("2025-01-01", "2025-02-31"),
    HISTORY.replace("superseded", "archived"),
    HISTORY.replace("- Prefer", "Prefer"),
    HISTORY.replace("-->", "--> more text"),
    HISTORY.replace("\n\n", "\nindependent text\n"),
])
def test_unrecognized_history_is_user_text(tmp_path, invalid):
    (tmp_path / "USER.md").write_text(invalid + "\n" + ACTIVE)
    prompt = _prompt(tmp_path)
    assert OLD in prompt and NEW in prompt and "status: active" not in prompt
    with _open(tmp_path) as memory:
        assert memory.search("rubyquartz")["results"]


@pytest.mark.parametrize("path", ["MEMORY.md", "memory/daily.md", "memory/USER.md"])
def test_other_files_are_not_filtered(tmp_path, path):
    note = tmp_path / path
    note.parent.mkdir(exist_ok=True)
    note.write_text(HISTORY)
    with _open(tmp_path) as memory:
        assert [hit["path"] for hit in memory.search("rubyquartz")["results"]] == [path]
    if path == "MEMORY.md":
        assert OLD in _prompt(tmp_path)


def test_history_only_file_has_no_searchable_chunks_or_prompt(tmp_path):
    (tmp_path / "USER.md").write_text(HISTORY)
    with _open(tmp_path) as memory:
        assert memory.store.count_chunks() == 0
        assert OLD not in _prompt(tmp_path)
        assert OLD in memory.get("USER.md")["text"]
        memory.store.reindex(memory.workspace)
        assert memory.store.count_chunks() == 0


def test_plain_directives_preserve_manual_content_and_reject_ambiguous_edits(tmp_path):
    raw = f"# Manual profile\n\n- {NEW}\n"
    path = tmp_path / "USER.md"
    path.write_text(raw)
    with _open(tmp_path) as memory:
        curator = memory.curator()
        assert NEW in _prompt(tmp_path) and memory.search("viridianopal")["results"]
        assert not curator.upsert_user_directive(NEW).changed
        with pytest.raises(CurationError):
            curator.upsert_user_directive(OLD, supersede=NEW)
        assert path.read_text() == raw
        for duplicate in [raw, ACTIVE]:
            path.write_text(raw + "\n" + duplicate)
            with pytest.raises(CurationError, match="matches 2 active directives"):
                curator.upsert_user_directive(OLD, supersede=NEW)
            assert path.read_text() == raw + "\n" + duplicate


def test_existing_plain_replacement_is_not_duplicated(tmp_path):
    raw = ACTIVE + f"\n- {PLAIN}\n"
    with pytest.raises(CurationError, match="already exists"):
        upsert_user_directive_text(raw, PLAIN, supersede=NEW, observed=DAY)


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_source_cap_counts_history_and_utf16_even_if_prompt_is_shorter(tmp_path, extra):
    base = "🪴\n\n" + ACTIVE
    updated, _ = upsert_user_directive_text(base, OLD, supersede=NEW, observed=DAY)
    filler = "x" * (4_000 + extra - utf16_len(updated.rstrip()))
    raw = filler + base
    path = tmp_path / "USER.md"
    path.write_text(raw)
    with _open(tmp_path) as memory:
        curator = memory.curator()
        if extra > 0:
            with pytest.raises(CurationError, match="4000-char cap"):
                curator.upsert_user_directive(OLD, supersede=NEW, observed=DAY)
            assert path.read_text() == raw
            assert NEW in _prompt(tmp_path)
        else:
            result = curator.upsert_user_directive(OLD, supersede=NEW, observed=DAY)
            assert result.chars == 4_000 + extra
            assert path.read_text() == filler + updated
            assert NEW not in _prompt(tmp_path)


def test_budget_is_spent_on_current_profile_before_truncation(tmp_path):
    raw = HISTORY.replace(OLD, OLD + "🪴" * 2200) + "\n" + ACTIVE
    path = tmp_path / "USER.md"
    path.write_text(raw)
    context = build_workspace_context(tmp_path)
    assert NEW in context.prompt_text and OLD not in context.prompt_text
    assert not context.truncated
    assert path.read_text() == raw


def test_concurrent_writers_cannot_both_supersede_the_same_target(tmp_path):
    with _open(tmp_path) as memory:
        curator = memory.curator()
        curator.upsert_user_directive(OLD)
        start = Barrier(2)

        def edit(value):
            start.wait(timeout=10)
            try:
                return curator.upsert_user_directive(value, supersede=OLD).changed
            except CurationError as error:
                assert "already superseded" in str(error)
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(edit, [NEW, PLAIN]))
        assert sorted(outcomes) == [False, True]
        directives = parse_user_directives((tmp_path / "USER.md").read_text())
        assert [item.status for item in directives] == ["superseded", "active"]
        assert directives[1].text in _prompt(tmp_path)
        assert OLD not in _prompt(tmp_path) and not memory.search("rubyquartz")["results"]


def test_conflicting_file_edit_is_preserved(tmp_path, monkeypatch):
    path = tmp_path / "USER.md"
    path.write_text(ACTIVE)
    assertion_read = MemoryCurator._read_target
    count = 0

    def external_edit(self, name):
        nonlocal count
        count += 1
        if count == 2:
            path.write_text(PROFILE)
        return assertion_read(self, name)

    with _open(tmp_path) as memory:
        monkeypatch.setattr(MemoryCurator, "_read_target", external_edit)
        with pytest.raises(CurationConflictError):
            memory.curator().upsert_user_directive(PLAIN, supersede=NEW)
        assert path.read_text() == PROFILE
        assert PLAIN in _prompt(tmp_path)


def test_embedding_inputs_and_published_chunks_exclude_old_history(tmp_path):
    path = tmp_path / "USER.md"
    path.write_text(PROFILE)

    class Capture(FakeEmbeddingProvider):
        def embed_documents(self, texts):
            assert all(OLD not in text and "observed:" not in text for text in texts)
            return super().embed_documents(texts)

    with Memory.from_workspace(tmp_path, embedding_provider=Capture(), initialize=False) as memory:
        with closing(memory.store.connect()) as db:
            rows = list(db.execute("SELECT text, start_line, end_line FROM chunks WHERE path='USER.md'"))
        assert any(NEW in text for text, *_ in rows)
        assert all(OLD not in text and not start <= 7 <= end for text, start, end in rows)


def test_history_only_change_still_invalidates_prepared_source(tmp_path, monkeypatch):
    path = tmp_path / "USER.md"
    path.write_text(PROFILE)
    with _open(tmp_path, reindex=False) as memory:
        prepare = SQLiteMemoryStore._prepare_source_chunks

        def race(entry, tokens, overlap):
            result = prepare(entry, tokens, overlap)
            path.write_text(PROFILE.replace(OLD, "External history update."))
            return result

        monkeypatch.setattr(SQLiteMemoryStore, "_prepare_source_chunks", staticmethod(race))
        with pytest.raises(MemoryIndexSourceChangedError):
            memory.store.reindex(memory.workspace)
        assert memory.store.count_chunks() == 0
        assert "External history update." in path.read_text()
        monkeypatch.undo()
        memory.store.reindex(memory.workspace)
        assert NEW in _prompt(tmp_path) and "External history update." not in _prompt(tmp_path)


def test_ordinary_refresh_replaces_an_unchanged_pre_projection_publication(tmp_path, monkeypatch):
    # Simulate rows and a raw digest published by an older installation.
    from memory_remains import curation

    path = tmp_path / "USER.md"
    path.write_text(PROFILE)
    with monkeypatch.context() as legacy:
        legacy.setattr(curation, "_hidden_profile_lines", lambda _: frozenset(), raising=False)
        with _open(tmp_path) as memory:
            assert memory.search("rubyquartz")["results"]
            source_time = path.stat().st_mtime_ns
    with _open(tmp_path) as memory:
        _assert_current(memory)
        before = memory.store.read_published_index()
        memory.store.reindex(memory.workspace)
        assert memory.store.read_published_index() == before
    assert path.stat().st_mtime_ns == source_time


def test_failed_publication_rolls_back_the_index_then_retries_without_rewriting(tmp_path):
    with _open(tmp_path) as memory:
        curator = memory.curator()
        curator.upsert_user_directive(OLD, observed="2025-01-01")
        before = memory.store.read_published_index()
        with memory.store.connect() as db:
            db.execute(
                "CREATE TRIGGER refuse_profile BEFORE INSERT ON chunks WHEN NEW.path='USER.md' "
                "BEGIN SELECT RAISE(ABORT, 'publication refused'); END"
            )
        result = curator.upsert_user_directive(NEW, supersede=OLD, observed=DAY)
        assert result.changed and "publication refused" in result.after_write_error
        assert memory.store.read_published_index() == before
        path = tmp_path / "USER.md"
        assert path.read_text() == HISTORY + "\n" + ACTIVE
        assert OLD not in _prompt(tmp_path)
        with memory.store.connect() as db:
            db.execute("DROP TRIGGER refuse_profile")
        memory.store.reindex(memory.workspace)
        _assert_current(memory)
        assert path.read_text() == HISTORY + "\n" + ACTIVE


def test_reactivated_text_is_visible_only_at_its_current_line(tmp_path):
    (tmp_path / "USER.md").write_text(PROFILE)
    with _open(tmp_path) as memory:
        curator = memory.curator()
        result = curator.upsert_user_directive(OLD, supersede=NEW, observed=DAY)
        assert result.action == "superseded"
        assert not memory.search("viridianopal")["results"]
        hit, = memory.search("rubyquartz")["results"]
        assert hit["startLine"] == 15
        assert _prompt(tmp_path).count(OLD) == 1
        assert memory.get("USER.md")["text"].count(OLD) == 2


def test_hidden_lines_break_heading_merges_and_recall_annotation_inheritance(tmp_path):
    old_markers = "<!-- trigger: rubyquartz --> <!-- importance: 10 -->"
    raw = "# Current profile\n" + HISTORY.replace(OLD, OLD + " " + old_markers) + ACTIVE
    (tmp_path / "USER.md").write_text(raw)
    with _open(tmp_path) as memory:
        hits = memory.search("viridianopal")["results"]
        assert len(hits) == 1 and hits[0]["startLine"] == 7
        assert not memory.search("rubyquartz")["results"]
        with closing(memory.store.connect()) as db:
            rows = db.execute("SELECT start_line, end_line FROM chunks WHERE path='USER.md'")
            assert all(end < 2 or start >= 7 for start, end in rows)


@pytest.mark.parametrize("newlines", ["\r\n", "\n"])
def test_bom_and_manual_text_survive_supersession(tmp_path, newlines):
    raw = ("\ufeff" + ACTIVE + "\nUnrelated paragraph.\n").replace("\n", newlines)
    path = tmp_path / "USER.md"
    path.write_bytes(raw.encode())
    with _open(tmp_path) as memory:
        curator = memory.curator()
        result = curator.upsert_user_directive(OLD, supersede=NEW, observed=DAY)
        assert result.action == "superseded"
        assert NEW not in _prompt(tmp_path) and OLD in _prompt(tmp_path)
        after = path.read_bytes().decode()
        assert after.startswith("\ufeff<!-- observed: " + DAY + " | status: superseded -->")
        assert after.endswith("Unrelated paragraph." + newlines)
        assert after.count(newlines) == after.count("\n")


def test_manual_history_with_a_bare_cr_remains_visible(tmp_path):
    raw = HISTORY.replace(OLD, OLD + "\r- Independent directive.")
    path = tmp_path / "USER.md"
    path.write_bytes(raw.encode())
    assert "Independent directive." in _prompt(tmp_path)
    with _open(tmp_path) as memory:
        assert memory.search("independent")["results"]
    assert path.read_bytes() == raw.encode()


@pytest.mark.parametrize("prefix", ["~~~md\n", "<pre>\n", "<!-- example\n"])
def test_cannot_silently_append_a_new_directive_inside_an_open_literal(tmp_path, prefix):
    path = tmp_path / "USER.md"
    path.write_text(prefix)
    with _open(tmp_path) as memory:
        with pytest.raises(CurationError):
            memory.curator().upsert_user_directive(NEW, observed=DAY)
    assert path.read_text() == prefix


def test_private_overlay_and_explicit_low_level_reads_keep_host_text():
    from memory_remains.bootstrap.budget import ContextFile, build_bootstrap_context_files
    from memory_remains.bootstrap.files import WorkspaceBootstrapFile
    from memory_remains.bootstrap.render import render_project_context

    file = WorkspaceBootstrapFile("USER.md", "/w/USER.md", PROFILE)
    assert OLD in build_bootstrap_context_files([file]).files[0].content
    personal = ContextFile("/w/users/alice/USER.md", PROFILE, personal_user=True)
    assert OLD in render_project_context([personal])
    assert OLD not in render_project_context([ContextFile("/w/USER.md", PROFILE)])


@pytest.mark.parametrize("continuation", ["  Except holidays.", "  - Exception.", "\n  More detail."])
def test_manual_continuations_cannot_be_attached_to_another_directive(tmp_path, continuation):
    raw = ACTIVE + continuation + "\n\n## Notes\n\nUnrelated.\n"
    path = tmp_path / "USER.md"
    path.write_text(raw)
    with _open(tmp_path) as memory:
        curator = memory.curator()
        with pytest.raises(CurationError, match="continuation"):
            curator.upsert_user_directive(OLD, supersede=NEW, observed=DAY)
        assert path.read_text() == raw
        assert curator.upsert_user_directive(PLAIN, observed=DAY).changed
        updated = path.read_text()
        assert updated.startswith(ACTIVE + continuation + "\n")
        assert updated.index(continuation) < updated.index(PLAIN) < updated.index("## Notes")
