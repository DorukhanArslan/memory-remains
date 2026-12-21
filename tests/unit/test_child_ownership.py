"""A child owner list supersedes obsolete session relationships."""

from dataclasses import replace
import json

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import (
    SessionOwnershipLookup,
    SessionVisibilityContext,
    SessionVisibilityPolicy,
    filter_memory_search_hits_by_session_visibility,
    read_visible_session_source,
    resolve_session_tool_access,
    session_visibility_decision,
)
from memory_remains.tools.common import MemoryToolError


PARENT = "agent:main:subagent:parent"
OTHER = "agent:main:subagent:other"
CHILD = "agent:main:subagent:child"
TREE = SessionVisibilityPolicy(visibility="tree")
LEGACY = ("parentSessionKey", "spawnedBy", "ownerSessionKey", None)
OWNERS = (None, [], [PARENT], [OTHER], [OTHER, PARENT])


def _row(legacy, owners):
    return {
        "key": CHILD, "agentId": "main", "sessionId": "child", "status": "running",
        **({legacy: PARENT} if legacy else {}),
        **({"childOwnerSessionKeys": owners} if owners is not None else {}),
    }


def _message(text):
    return {"type": "message", "message": {
        "role": "user", "content": text, "__openclaw": {"senderIsOwner": True},
    }}


def _setup(tmp_path, entry):
    locator = tmp_path / "state/agents/main/sessions/sessions.json"
    locator.parent.mkdir(parents=True)
    catalog = MemorySessionCatalog(tmp_path / "sessions.sqlite", store_path=locator, clock_ms=lambda: 10000)
    catalog.upsert_session(PARENT, {"sessionId": "parent"})
    catalog.upsert_session(CHILD, entry)
    catalog.append_events("parent", [_message("Cobalt public control")])
    catalog.append_events("child", [_message("Cobalt child history")])
    return catalog, SessionVisibilityContext.from_catalog(catalog, TREE)


def _history(catalog, context):
    return read_visible_session_source(
        catalog, context, requester_session_key=PARENT, target_session_key=CHILD, agent_id="main",
    )


@pytest.mark.parametrize("legacy", LEGACY)
@pytest.mark.parametrize("owners", OWNERS)
@pytest.mark.parametrize("scope", ["self", "tree", "agent", "all"])
def test_row_owner_evidence(legacy, owners, scope):
    decision = session_visibility_decision(
        _row(legacy, owners), policy=SessionVisibilityPolicy(visibility=scope),
        requester_session_key=PARENT, requester_agent_id="main", main_session_key="agent:main:main",
    )
    owner = bool(legacy) if owners is None else PARENT in owners
    allowed = scope in {"agent", "all"} or (scope == "tree" and owner)
    assert decision["allowed"] is allowed
    if not allowed:
        assert decision["reasonCode"] == f"{scope}_visibility_restricted"


@pytest.mark.parametrize("legacy", LEGACY)
@pytest.mark.parametrize("owners", OWNERS)
def test_history_uses_explicit_owners_with_protocol_v4_empty_list_compatibility(tmp_path, legacy, owners):
    catalog, context = _setup(tmp_path, _row(legacy, owners))
    expected = PARENT in owners if owners else bool(legacy)
    result = _history(catalog, context)
    if expected:
        assert result["events"] == [_message("Cobalt child history")]
        assert result["access"] == {"allowed": True, "expectedSessionId": "child"}
    else:
        assert result["events"] == []
        assert result["access"]["reasonCode"] == "tree_visibility_restricted"


@pytest.mark.parametrize("action", ["search", "send", "status"])
@pytest.mark.parametrize("owners", [[], [OTHER], [PARENT], [OTHER, PARENT]])
def test_non_history_ownership_never_uses_the_empty_list_exception(tmp_path, owners, action):
    catalog, context = _setup(tmp_path, _row("spawnedBy", owners))
    context = replace(context, load_spawned_keys=lambda requester: SessionOwnershipLookup((CHILD,)))
    result = resolve_session_tool_access(
        context, requester_session_key=PARENT, target_session_key=CHILD, action=action,
    )
    if PARENT in owners:
        assert result == {"allowed": True, "expectedSessionId": "child"}
    else:
        assert result["reasonCode"] == "tree_visibility_restricted"


@pytest.mark.parametrize("value", [None, PARENT, "prefix:" + PARENT, {PARENT: True}, [1, None], [PARENT.upper()]])
def test_invalid_or_inexact_owner_evidence_cannot_reactivate_legacy_relationships(tmp_path, value):
    entry = {**_row("parentSessionKey", None), "childOwnerSessionKeys": value}
    catalog, context = _setup(tmp_path, entry)
    assert not _history(catalog, context)["events"]
    assert not context.load_spawned_keys(PARENT).keys


@pytest.mark.parametrize("owners,allowed", [([PARENT], True), ([OTHER], False), ([], False)])
@pytest.mark.parametrize("key", ["agent:peer:subagent:child", "agent:peer:acp:child", "agent:peer:direct:user"])
def test_cross_agent_child_rules_do_not_widen_peer_policy(key, owners, allowed):
    result = session_visibility_decision(
        {**_row("spawnedBy", owners), "key": key, "agentId": "peer"},
        policy=SessionVisibilityPolicy(visibility="tree", agent_to_agent_enabled=False),
        requester_session_key=PARENT, requester_agent_id="main",
    )
    assert result["allowed"] is (allowed and "direct" not in key)


def test_owner_evidence_preserves_independent_main_scope_and_incognito_rules(tmp_path):
    catalog, context = _setup(tmp_path, _row("spawnedBy", [OTHER]))
    main = "agent:main:main"
    main_access = dict(requester_session_key=main, target_session_key=CHILD)
    assert resolve_session_tool_access(context, **main_access)["allowed"]
    assert not resolve_session_tool_access(context, sandboxed=True, **main_access)["allowed"]
    grant = replace(context, scoped_access=lambda requester, target: "child")
    assert _history(catalog, grant)["events"]
    assert not resolve_session_tool_access(
        grant, requester_session_key=PARENT, target_session_key=CHILD, session_read_scope_key=OTHER,
    )["allowed"]
    assert not session_visibility_decision(
        {**_row(None, [PARENT]), "key": "agent:main:subagent:incognito-temp"},
        policy=TREE, requester_session_key=PARENT,
    )["allowed"]


@pytest.mark.parametrize("legacy", ["parentSessionKey", "spawnedBy", None])
def test_live_and_archived_search_obey_current_owner_after_reopen(tmp_path, legacy):
    catalog, context = _setup(tmp_path, _row(legacy, [PARENT]))
    archive = catalog.store_path.parent / "prior.jsonl.reset.2026-08-09T00-00-00.000Z"
    archive.write_text(json.dumps(_message("Cobalt archived history")) + "\n", encoding="utf-8")
    catalog.record_archive(archive.name, "prior", session_key=CHILD)
    config = MemoryConfig(tmp_path / "workspace", flags=FeatureFlags(
        vector_search=False, temporal_decay=False, mmr=False,
    ))
    config.workspace_dir.mkdir()
    for first in (True, False):
        with Memory.from_workspace(config.workspace_dir, config=config, initialize=False, reindex=first,
                                   session_catalog=catalog, session_visibility=context) as memory:
            for owners in ([OTHER], [], [OTHER, PARENT], [OTHER], [PARENT]):
                catalog.upsert_session(CHILD, _row(legacy, owners))
                hits = memory.search("cobalt", corpus="sessions", agent_session_key=PARENT, min_score=0)["results"]
                expected = {"parent.jsonl"}
                if PARENT in owners:
                    expected.update({"child.jsonl", archive.name})
                assert {hit["path"].split("/")[-1] for hit in hits} == expected


def test_live_owner_revocation_takes_priority_over_stale_spawned_lookup(tmp_path):
    catalog, context = _setup(tmp_path, _row("spawnedBy", [PARENT]))
    def lookup(requester):
        previous = context.load_spawned_keys(requester)
        catalog.upsert_session(CHILD, _row("spawnedBy", [OTHER]))
        return previous

    assert not filter_memory_search_hits_by_session_visibility(
        [{"source": "sessions", "path": "sessions/main/child.jsonl"}],
        context=replace(context, load_spawned_keys=lookup), requester_session_key=PARENT, agent_id="main",
    )


@pytest.mark.parametrize("rotate", [False, True])
def test_child_transcript_checks_ownership_and_identity_after_read(tmp_path, monkeypatch, rotate):
    catalog, context = _setup(tmp_path, _row("parentSessionKey", [PARENT]))
    read = catalog.read_transcript

    def revoke(*args, **kwargs):
        result = read(*args, **kwargs)
        entry = _row("parentSessionKey", [PARENT] if rotate else [OTHER])
        if rotate:
            entry["sessionId"] = "new-child"
        catalog.upsert_session(CHILD, entry)
        return result

    monkeypatch.setattr(catalog, "read_transcript", revoke)
    with pytest.raises(MemoryToolError, match="changed after access was granted"):
        _history(catalog, context)


@pytest.mark.parametrize("mode,grant,visible", [
    ("tree", None, False), ("agent", None, True), ("tree", "child", True),
])
@pytest.mark.parametrize("archive", [True, False])
def test_search_callback_revocation_respects_independent_access(tmp_path, mode, grant, visible, archive):
    catalog, context = _setup(tmp_path, _row("parentSessionKey", [PARENT]))
    name = "child.jsonl"
    if archive:
        name += ".reset.2026-08-09T00-00-00.000Z"
        catalog.record_archive(name, "child", session_key=CHILD)
    row = {"source": "sessions", "path": "sessions/main/" + name}

    def revoke(requester, target):
        catalog.upsert_session(CHILD, _row("parentSessionKey", [OTHER]))
        return grant

    result = filter_memory_search_hits_by_session_visibility(
        [row], requester_session_key=PARENT, agent_id="main",
        context=replace(context, scoped_access=revoke, policy=SessionVisibilityPolicy(visibility=mode)),
    )
    assert bool(result) is visible
