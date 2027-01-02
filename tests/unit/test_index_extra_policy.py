"""Explicit index selection, persisted scope and evergreen ranking for extra Markdown roots."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime
import os
from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig, MemoryIndexRoot
from memory_remains.index.hybrid import HybridVectorResult, merge_hybrid_results
from memory_remains.index.identity import resolve_configured_scope_hash
from memory_remains.index.temporal_decay import DAY_MS, TemporalDecayConfig


def _roots(workspace, *entries):
    return MemoryConfig(workspace, index_extra_paths=entries).index_extra_paths


def test_index_grants_snapshot_the_hosts_selection_and_deduplicate_lexical_aliases(tmp_path):
    base = tmp_path / "workspace"
    grant = {"path": " ../notes ", "pattern": r" stable\**\*.md ", "evergreen": True}
    grants = ["other", {"path": tmp_path / "notes", "pattern": "stable/**/*.md"}, grant]
    config = MemoryConfig(base, index_extra_paths=grants)
    grant.clear()
    grants.append("../private")
    assert config.index_extra_paths == (
        MemoryIndexRoot(str(base / "other")),
        MemoryIndexRoot(str(tmp_path / "notes"), "stable/**/*.md", True),
    )
    with pytest.raises(FrozenInstanceError):
        config.index_extra_paths[0].path = "/"
    assert replace(config, agent_id="alternate").index_extra_paths == config.index_extra_paths
    assert not base.exists()


@pytest.mark.skipif(os.sep != "/", reason="POSIX leading slash normalization")
def test_double_slash_alias_keeps_workspace_containment(tmp_path):
    root = tmp_path / "memory"
    assert _roots(tmp_path, "/" + str(root), root) == (MemoryIndexRoot(str(root)),)


def test_expand_home_and_preserve_a_symlink_as_a_lexical_root(tmp_path, monkeypatch):
    target = tmp_path / "private"
    target.mkdir()
    alias = tmp_path / "link"
    alias.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _roots(tmp_path / "other", "~/link", "~\\link", alias) == (
        MemoryIndexRoot(str(alias)),
    )


@pytest.mark.parametrize(
    "entries",
    [
        "notes", b"notes", {"path": "notes"}, [""], [" \ufeff "], ["bad\0name"],
        [None], [{"path": 1}], [{"pattern": "reports/**"}], [{"path": "notes", "patterns": []}],
        [{"path": "notes", "evergreen": 1}], [{"path": "notes", "evergreen": "false"}],
        [{"path": "notes", "pattern": False}], [{"path": "notes", "pattern": "  "}],
        [{"path": "notes", "pattern": "../private/*"}], [{"path": "notes", "pattern": "/abs/*"}],
        [{"path": "notes", "pattern": "bad\0glob"}],
    ],
)
def test_invalid_grants_cannot_fall_back_to_an_unrestricted_scan(tmp_path, entries):
    with pytest.raises((TypeError, ValueError)):
        MemoryConfig(tmp_path, index_extra_paths=entries)


def test_matches_requires_lexical_containment_even_when_there_is_no_pattern(tmp_path):
    (rule,) = _roots(tmp_path, "notes")
    assert rule.matches(tmp_path / "notes")
    assert rule.matches(tmp_path / "notes/topic.md")
    assert not rule.matches(tmp_path / "notes-backup/topic.md")
    assert not rule.matches(tmp_path / "notes/../private.md")


def test_pinned_scope_hash_keeps_utf16_order_for_pattern_objects_and_strings(tmp_path):
    # Normalize real grants locally, then use the pinned POSIX prefix verbatim.
    # Resolving /tmp on macOS would put /private/tmp in the persisted vector.
    workspace = tmp_path.resolve()

    def pinned_roots(*entries):
        rules = []
        for rule in _roots(workspace, *entries):
            relative = Path(rule.path).relative_to(workspace).as_posix()
            rules.append(replace(rule, path=f"/tmp/workspace/{relative}"))
        return tuple(rules)

    # manager-reindex-state.test.ts persists this vector with a 20 MiB media limit.
    rules = pinned_roots(
        {"path": "notes/备", "pattern": "reference/**/*.md"},
        {"path": "notes/阿", "pattern": "reference/**/*.md"},
    )
    for order in (rules, rules[::-1]):
        assert resolve_configured_scope_hash(
            extra_paths=order, max_file_bytes=20 * 1024 * 1024,
        ) == "64b0edd0082f34c4531b871e3fb2bc509ae1d6a7b37fa053afb5ec92a5906ee2"
    # JS code-unit order places the surrogate pair before the private-use BMP character.
    assert resolve_configured_scope_hash(
        extra_paths=pinned_roots("\ue000", "🤖")
    ) == "86b72663bdb03b11d7070eb74fa16aaea2bc323b601bf7ff8d5c00e932a7bb06"


def test_scope_changes_with_selection_but_not_recency(tmp_path):
    def scope(*entries):
        return resolve_configured_scope_hash(extra_paths=_roots(tmp_path, *entries))

    first = {"path": "notes", "pattern": "stable/**/*.md"}
    second = {"path": "notes", "pattern": "other/*.md"}
    assert scope() == "e861c1d291b583b9f4bf96233b72b9e6984cc92320671a0805e1063946e4b1a1"
    assert scope("notes") == scope({"path": "./notes", "evergreen": True}, tmp_path / "notes")
    assert scope(first, second) == scope(second, dict(first, evergreen=True))
    assert len({scope(), scope("notes"), scope("other"), scope(first),
                scope(second), scope(first, second)}) == 6


def _score(workspace, path, *entries, source="memory", indexed=True):
    now = int(datetime(2026, 2, 10, tzinfo=UTC).timestamp() * 1000)
    mtime = now - 30 * DAY_MS
    item = HybridVectorResult("id", path, 1, 1, source, "topic", 1.0)
    config = TemporalDecayConfig(enabled=True, extra_paths=_roots(workspace, *entries))
    return merge_hybrid_results(
        vector=[item], keyword=[], vector_weight=1, text_weight=0,
        temporal_decay=config, now_ms=now, workspace_dir=str(workspace),
        memory_source_mtimes={path: mtime} if indexed else None,
        session_source_mtimes={path: mtime} if indexed else None,
    )[0].score


@pytest.mark.parametrize("indexed", [True, False])
def test_evergreen_requires_a_matching_root_and_pattern_for_either_timestamp_source(tmp_path, indexed):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    rule = {"path": "../notes", "pattern": "stable/**/*.md", "evergreen": True}
    for path, expected in (
        ("../notes/stable/topic.md", 1.0),
        ("../notes/stable/deep/topic.md", 1.0),
        ("../notes/stable/.hidden/topic.md", 0.5),
        ("../notes/dated/topic.md", 0.5),
        ("../notes-other/stable/topic.md", 0.5),
    ):
        entry = workspace / path
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text("topic")
        then = datetime(2026, 1, 11, tzinfo=UTC).timestamp()
        os.utime(entry, (then, then))
        assert _score(workspace, path, rule, indexed=indexed) == expected
        assert _score(workspace, path, dict(rule, evergreen=False), indexed=indexed) == 0.5


@pytest.mark.parametrize("absolute", [False, True])
def test_evergreen_never_overrides_canonical_dates_or_session_activity(tmp_path, absolute):
    broad = {"path": tmp_path, "evergreen": True}

    def spelling(path):
        return str(tmp_path / path) if absolute else path

    assert _score(tmp_path, spelling("memory/2026-01-11.md"), broad) == 0.5
    assert _score(tmp_path, spelling("sessions/main/note.jsonl"), broad, source="sessions") == 0.5
    assert _score(tmp_path, spelling("extra/memory/2026-01-11.md"), broad) == 1.0


def test_exact_file_and_overlapping_rules_have_independent_recency_policies(tmp_path):
    broad = {"path": "notes", "pattern": "**/*.md"}
    stable = {"path": "notes", "pattern": "stable/*.md", "evergreen": True}
    assert _score(tmp_path, "notes/stable/a.md", broad, stable) == 1.0
    assert _score(tmp_path, "notes/other.md", broad, stable) == 0.5
    exact = dict(stable, path="notes/other.md")
    assert _score(tmp_path, "notes/other.md", exact) == 1.0
