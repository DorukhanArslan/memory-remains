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


@pytest.mark.parametrize("corpus", ["sessions", "all"])
@pytest.mark.parametrize("stage", ["spawned", "grant"])
@pytest.mark.parametrize("replacement,visible", [
    ({}, False),
    ({"parentSessionKey": OTHER}, False),
    ({"spawnedBy": OTHER}, False),
    ({"childOwnerSessionKeys": [OTHER]}, False),
    ({"childOwnerSessionKeys": []}, False),
    ({"parentSessionKey": PARENT}, True),
    ({"spawnedBy": PARENT}, True),
    ({"childOwnerSessionKeys": [OTHER, PARENT]}, True),
    ({"parentSessionKey": PARENT, "status": "done", "endedAt": 1}, False),
], ids=["removed", "new-parent", "new-spawner", "new-owner", "empty", "parent", "spawner", "owners", "expired"])
def test_ownership_transition_during_search_applies_to_the_first_live_and_archive_hit(
    tmp_path, corpus, stage, replacement, visible,
):
    catalog, _ = _setup(tmp_path, _row(None, [PARENT]))
    # Use a time far enough after endedAt for the fallback relationship to expire.
    reader = MemorySessionCatalog(catalog.path, store_path=catalog.store_path, clock_ms=lambda: 3_600_000)
    writer = MemorySessionCatalog(catalog.path, store_path=catalog.store_path, clock_ms=lambda: 3_600_000)
    context = SessionVisibilityContext.from_catalog(reader, TREE)
    archive = catalog.store_path.parent / "former.jsonl.reset.2026-08-09T00-00-00.000Z"
    archive.write_text(json.dumps(_message("Cobalt archived history")) + "\n", encoding="utf-8")
    catalog.record_archive(archive.name, "former", session_key=CHILD)
    changed = False

    def change_owner():
        nonlocal changed
        if not changed:
            writer.upsert_session(CHILD, {"sessionId": "child", "status": "running", **replacement})
            changed = True

    def lookup(requester):
        previous = context.load_spawned_keys(requester)
        change_owner()
        return previous

    def grant(requester, target):
        if target == CHILD:
            change_owner()
        return None

    visibility = (replace(context, load_spawned_keys=lookup) if stage == "spawned"
                  else replace(context, scoped_access=grant))
    config = MemoryConfig(tmp_path / "workspace", flags=FeatureFlags(
        vector_search=False, temporal_decay=False, mmr=False,
    ))
    config.workspace_dir.mkdir()
    expected = {"parent.jsonl"}
    if visible:
        expected.update({"child.jsonl", archive.name})
    with Memory.from_workspace(config.workspace_dir, config=config, initialize=False, reindex=True,
                               session_catalog=reader, session_visibility=visibility) as memory:
        for _ in range(2):
            hits = memory.search("cobalt", corpus=corpus, agent_session_key=PARENT, min_score=0)["results"]
            assert changed
            assert {hit["path"].split("/")[-1] for hit in hits} == expected


@pytest.mark.parametrize("action", ["search", "send", "status"])
@pytest.mark.parametrize("replacement", [{"parentSessionKey": OTHER}, {"spawnedBy": OTHER},
                                         {"childOwnerSessionKeys": [OTHER]}, {}])
def test_prepared_action_cannot_reuse_a_stale_spawned_key(tmp_path, action, replacement):
    catalog, context = _setup(tmp_path, _row("spawnedBy", None))
    writer = MemorySessionCatalog(catalog.path, store_path=catalog.store_path)

    def lookup(requester):
        previous = context.load_spawned_keys(requester)
        writer.upsert_session(CHILD, {"sessionId": "child", "status": "running", **replacement})
        return previous

    result = resolve_session_tool_access(
        replace(context, load_spawned_keys=lookup),
        requester_session_key=PARENT, target_session_key=CHILD, action=action,
    )
    assert result["reasonCode"] == "tree_visibility_restricted"


def test_search_preserves_an_independent_spawned_lookup_without_a_bound_catalog():
    context = SessionVisibilityContext(
        policy=TREE,
        load_catalog=lambda: {CHILD: {"sessionId": "child"}},
        load_spawned_keys=lambda requester: SessionOwnershipLookup((CHILD,)),
    )
    row = {"source": "sessions", "path": "sessions/main/child.jsonl"}
    assert filter_memory_search_hits_by_session_visibility(
        [row], context=context, requester_session_key=PARENT, agent_id="main",
    ) == [row]


@pytest.mark.parametrize("action", ["history", "search", "send", "status"])
@pytest.mark.parametrize("override", [{"key": OTHER}, {"agentId": "peer"}, {}])
@pytest.mark.parametrize("reader", ["catalog", "host", "host-independent-owner"])
def test_contradictory_description_cannot_supply_child_authority(tmp_path, action, override, reader):
    row = {**_row("spawnedBy", [PARENT]), **override}
    if reader == "catalog":
        _, context = _setup(tmp_path, row)
    else:
        keys = (CHILD,) if reader == "host-independent-owner" else ()
        context = SessionVisibilityContext(
            policy=TREE, load_catalog=lambda: {CHILD: row},
            load_spawned_keys=lambda requester: SessionOwnershipLookup(keys),
        )
    result = resolve_session_tool_access(
        context, requester_session_key=PARENT, target_session_key=CHILD, agent_id="main", action=action,
    )
    if not override:
        assert result == {"allowed": True, "expectedSessionId": "child"}
    elif reader == "host-independent-owner":
        assert result == {"allowed": True}
    else:
        assert not result["allowed"]


@pytest.mark.parametrize("change", [{"key": OTHER}, {"agentId": "peer"}, {"childOwnerSessionKeys": [OTHER]}, {}])
def test_custom_grant_refresh_cannot_convert_a_list_decision_into_unverified_authority(change):
    current = {CHILD: _row(None, [PARENT])}

    def unrelated_grant(requester, target):
        current[CHILD] = {"sessionId": "child", **change}
        return None

    context = SessionVisibilityContext(
        policy=TREE, load_catalog=lambda: dict(current),
        load_spawned_keys=lambda requester: SessionOwnershipLookup(()),
        scoped_access=unrelated_grant,
    )
    row = {"source": "sessions", "path": "sessions/main/child.jsonl"}
    assert not filter_memory_search_hits_by_session_visibility(
        [row], context=context, requester_session_key=PARENT, agent_id="main",
    )
