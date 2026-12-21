"""Publish current-only profile replacements through the normal guarded write path."""

import errno
import os

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.bootstrap import build_workspace_context
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.curation import UPSERT_USER_DIRECTIVE, CurationPolicy, MemoryCurator
from memory_remains.host import HostKit, SessionState
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver
from memory_remains.tools.common import MemoryToolInputError

_HISTORY = "<!-- observed: 2025-02-20 | status: superseded -->\n\n- Prefer stoneamber.\n"
_MARKER = "<!-- observed: 2026-03-01 | status: active -->\n\n"
_OLD = "Prefer mintquartz."
_NEW = "Prefer jadepearl."
_NEIGHBOR = "- Always include duskonyx.\n"


def _policy():
    return CurationPolicy.for_layout(user_directive_mode="current")


def _open(root, *, reindex=True):
    config = MemoryConfig(
        root,
        store_path=root.parent / "index.sqlite",
        flags=FeatureFlags(vector_search=False),
    )
    return Memory.from_workspace(root, config=config, initialize=False, reindex=reindex)


def _assert_refreshed(memory, root):
    raw = memory.get("USER.md")["text"]
    source = (root / "USER.md").read_text()
    assert raw == source.removesuffix("\n")
    assert source.startswith(_HISTORY) and source.endswith(_NEIGHBOR)
    assert raw.splitlines().count(f"- {_NEW}") == 1
    assert _OLD not in raw and "status: active" not in raw

    prompt = build_workspace_context(root).prompt_text
    assert _NEW in prompt and "duskonyx" in prompt
    assert _OLD not in prompt and "stoneamber" not in prompt and "observed:" not in prompt
    assert not memory.search("mintquartz")["results"]
    assert not memory.search("stoneamber")["results"]
    for word in ("jadepearl", "duskonyx"):
        (hit,) = memory.search(word)["results"]
        assert hit["path"] == "USER.md"
        excerpt = memory.get(
            hit["path"], from_line=hit["startLine"], lines=hit["endLine"] - hit["startLine"] + 1
        )["text"]
        assert word in excerpt and _OLD not in excerpt and "stoneamber" not in excerpt


@pytest.mark.parametrize("marker", ["", _MARKER])
def test_one_profile_changes_in_place_and_reopens_with_fresh_citations(tmp_path, marker):
    root = tmp_path / "workspace"
    root.mkdir()
    profile = root / "USER.md"
    profile.write_text(f"{_HISTORY}\n{marker}- {_OLD}\n{_NEIGHBOR}")
    personal = root / "users" / "alice" / "USER.md"
    personal.parent.mkdir(parents=True)
    personal.write_bytes(b"- Private note.\r\n")
    with _open(root) as memory:
        assert memory.search("mintquartz")["results"]
        curator = memory.curator(policy=_policy())
        result = curator.upsert_user_directive(_NEW, supersede=_OLD)
        assert result.changed and result.action == "superseded" and not result.after_write_error
        _assert_refreshed(memory, root)
        assert not curator.upsert_user_directive(_NEW).changed
    for refresh in (False, True):
        with _open(root, reindex=refresh) as memory:
            _assert_refreshed(memory, root)
    assert personal.read_bytes() == b"- Private note.\r\n"
    assert {p for p in root.rglob("*") if p.is_file()} == {profile, personal}


def test_host_tools_apply_the_policy_and_refresh_the_index(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "USER.md").write_text(f"{_HISTORY}\n- {_OLD}\n{_NEIGHBOR}")
    session = SessionState.new(session_key="agent:main:main", session_id="profile-edit")
    with _open(root) as memory:
        kit = HostKit(memory, curation_policy=_policy())
        tool = next(spec for spec in kit.tools() if spec["name"] == UPSERT_USER_DIRECTIVE)
        assert "in place" in tool["description"]
        result = kit.dispatch(
            UPSERT_USER_DIRECTIVE,
            {"text": _NEW, "supersede": _OLD, "user_directive_mode": "history"},
            session=session,
        )
        assert result["action"] == "superseded"
        _assert_refreshed(memory, root)


@pytest.mark.parametrize("failure", ["stale", "refused", "hook"])
def test_current_dispatch_preserves_the_actual_publication_and_provenance(
    tmp_path, monkeypatch, failure
):
    root = tmp_path / "workspace"
    root.mkdir()
    profile = root / "USER.md"
    original = f"{_HISTORY}\n- {_OLD}\n"
    concurrent = original.replace("stoneamber", "externaledit")
    profile.write_text(original)
    ledger = MemoryArtifactProvenanceStore(tmp_path / "ledger.sqlite")
    ledger.record_write(
        workspace_dir=root,
        relative_path="USER.md",
        content_before="",
        content_after=original,
        origin_class="agent",
        observed_at=1234500,
        session_id="previous-owner",
    )
    previous = ledger.list(root)
    calls = []

    def after(result):
        calls.append(result.action)
        raise RuntimeError("refresh failed")

    def authorize():
        # Even a change confined to hidden history invalidates the prepared source.
        if failure == "stale":
            profile.write_text(concurrent)
        return "untrusted"

    observer = MemoryWriteProvenanceObserver(
        store=ledger,
        mutation_root=root,
        workspace_dir=root,
        resolve_origin_class=authorize,
        session_id="current-profile",
        now=lambda: 1234567,
    )
    curator = MemoryCurator(root, policy=_policy(), after_write=after)
    replace = os.replace

    def publish(src, dst):
        if dst == profile and failure == "refused":
            raise PermissionError(errno.EACCES, "publication refused")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", publish)

    def edit():
        return curator.dispatch(
            "upsert_user_directive", {"text": _NEW, "supersede": _OLD}, write_provenance=observer
        )

    if failure == "hook":
        result = edit()
        assert result["status"] == "ok" and result["afterWriteError"] == "refresh failed"
        assert calls == ["superseded"]
        assert profile.read_text() == original.replace(_OLD, _NEW)
        record = dict(ledger.list(root))["USER.md"]
        assert record.session_id == "current-profile" and record.origin_class == "untrusted"
    else:
        pattern = "changed during the write" if failure == "stale" else "publication refused"
        with pytest.raises(MemoryToolInputError, match=pattern):
            edit()
        assert not calls and MemoryArtifactProvenanceStore(ledger.path).list(root) == previous
        assert profile.read_text() == (concurrent if failure == "stale" else original)
    assert list(root.iterdir()) == [profile]


def test_index_failure_preserves_prior_generation_until_refresh(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    profile = root / "USER.md"
    profile.write_text(f"{_HISTORY}\n{_MARKER}- {_OLD}\n{_NEIGHBOR}")
    with _open(root) as memory:
        previous = memory.store.read_published_index()
        with memory.store.connect() as db:
            db.execute(
                "CREATE TRIGGER refuse_profile BEFORE INSERT ON chunks WHEN NEW.path='USER.md' "
                "BEGIN SELECT RAISE(ABORT, 'profile publication refused'); END"
            )
        curator = memory.curator(policy=_policy())
        result = curator.upsert_user_directive(_NEW, supersede=_OLD)
        assert result.changed and "profile publication refused" in result.after_write_error
        assert memory.store.read_published_index() == previous
        committed = profile.read_bytes()
        assert _NEW.encode() in committed and _OLD.encode() not in committed
        with memory.store.connect() as db:
            db.execute("DROP TRIGGER refuse_profile")
        memory.store.reindex(memory.workspace)
        _assert_refreshed(memory, root)
        assert profile.read_bytes() == committed
