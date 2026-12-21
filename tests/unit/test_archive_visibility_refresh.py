"""Session authority may change while the host identifies archived transcripts."""

from dataclasses import replace
import json

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_visibility import (
    SessionVisibilityContext,
    SessionVisibilityPolicy,
    filter_memory_search_hits_by_session_visibility,
)
from memory_remains.tools.memory_search import MemorySearchToolContext


ANCHOR = "agent:main:telegram:direct:owner"
PEER = "agent:main:telegram:direct:friend"
HELPER = ANCHOR + ":active-memory:123456abcdef"
RESET = "previous.jsonl.reset.2026-08-11T08-00-00.000Z"
ARCHIVE_PATH = "sessions/main/" + RESET


def _catalog(tmp_path, owner):
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite")
    for key, sid in [(ANCHOR, "current"), (PEER, "peer")]:
        catalog.upsert_session(key, {"sessionId": sid, "chatType": "direct"})
    catalog.record_archive(RESET, "previous", session_key=owner)
    return catalog


def _recall(corpus):
    return {"anchorSessionKey": ANCHOR, "scope": "same-agent-private", "corpus": corpus}


def _hit(path, source="sessions"):
    return {
        "path": path,
        "source": source,
        "startLine": 1,
        "endLine": 2,
        "score": 1,
        "snippet": "Synthetic input.",
    }


def _filter(context, hits, requester=ANCHOR, recall=None):
    return filter_memory_search_hits_by_session_visibility(
        hits,
        context=context,
        agent_id="main",
        requester_session_key=requester,
        conversation_recall=recall,
    )


def _during_inventory(catalog, change, visibility="self"):
    context = SessionVisibilityContext.from_catalog(
        catalog, SessionVisibilityPolicy(visibility=visibility)
    )
    calls = []

    def load(names, agent):
        rows = context.load_archives(names, agent)
        calls.append((names, agent))
        change()
        return rows

    return replace(context, load_archives=load), calls


@pytest.mark.parametrize("requester", [ANCHOR, HELPER], ids=["direct", "helper"])
@pytest.mark.parametrize("corpus", ["sessions", "configured"])
@pytest.mark.parametrize(
    "owner,target,change",
    [
        (ANCHOR, ANCHOR, "group"),
        (PEER, ANCHOR, "channel"),
        (PEER, PEER, "group"),
        (PEER, ANCHOR, "alias"),
        (PEER, PEER, "alias"),
        (PEER, ANCHOR, "remove"),
        (PEER, PEER, "remove"),
        (ANCHOR, ANCHOR, "unchanged"),
        (PEER, PEER, "unchanged"),
    ],
    ids=[
        "reset-anchor",
        "destination",
        "source",
        "destination-alias",
        "source-alias",
        "removed-destination",
        "removed-source",
        "safe-reset",
        "safe-peer",
    ],
)
def test_private_recall_uses_metadata_after_archive_lookup(
    tmp_path, requester, corpus, owner, target, change
):
    catalog = _catalog(tmp_path, owner)
    # A different connection commits the change while the archive reader is working.
    writer = MemorySessionCatalog(catalog.path)
    sid = "current" if target == ANCHOR else "peer"

    def change_access():
        if change == "alias":
            writer.upsert_session(
                "agent:main:telegram:group:shared", {"sessionId": sid, "chatType": "group"}
            )
        elif change == "remove":
            writer.remove_session(target)
        elif change != "unchanged":
            writer.upsert_session(target, {"sessionId": sid, "chatType": change})

    context, calls = _during_inventory(catalog, change_access)
    note = _hit("memory/entry.md", "memory")
    first = _hit(ARCHIVE_PATH)
    second = {**first, "startLine": 3, "endLine": 4}
    rows = _filter(context, [first, note, second], requester, _recall(corpus))
    assert calls == [([RESET], "main")]
    expected = [note] if corpus == "configured" else []
    if change == "unchanged":
        expected = [first, *expected, second]
    assert rows == expected


@pytest.mark.parametrize("revoke", [False, True])
def test_tree_visibility_checks_current_child_ownership_after_archive_lookup(tmp_path, revoke):
    child = "agent:main:subagent:child"
    catalog = _catalog(tmp_path, child)
    catalog.upsert_session(child, {"sessionId": "child", "spawnedBy": ANCHOR, "status": "running"})

    def change_owner():
        if revoke:
            catalog.upsert_session(
                child, {"sessionId": "child", "spawnedBy": PEER, "status": "running"}
            )

    context, calls = _during_inventory(catalog, change_owner, "tree")
    rows = [_hit(ARCHIVE_PATH)]
    assert _filter(context, rows) == ([] if revoke else rows)
    assert calls == [([RESET], "main")]


def test_only_archived_hits_request_archive_inventory(tmp_path):
    catalog = _catalog(tmp_path, PEER)
    context = replace(
        SessionVisibilityContext.from_catalog(catalog),
        load_archives=lambda *_: pytest.fail("No archive names to resolve"),
    )
    live = [_hit("sessions/main/peer.jsonl")]
    assert _filter(context, live, recall=_recall("sessions")) == live


@pytest.mark.parametrize("revoke", [False, True])
def test_indexed_archive_search_withholds_content_if_destination_becomes_shared(tmp_path, revoke):
    catalog = _catalog(tmp_path, ANCHOR)
    word = "archiveviolet427"
    (tmp_path / RESET).write_text(
        json.dumps({"type": "message", "message": {"role": "user", "content": word}}) + "\n"
    )

    def change_destination():
        if revoke:
            catalog.upsert_session(ANCHOR, {"sessionId": "current", "chatType": "group"})

    visibility, calls = _during_inventory(catalog, change_destination)
    workspace = tmp_path / "workspace"
    config = MemoryConfig(
        workspace_dir=workspace, flags=FeatureFlags(vector_search=False), citation_mode="off"
    )
    with Memory.from_workspace(
        workspace, config=config, session_catalog=catalog, session_visibility=visibility
    ) as memory:
        response = memory.search(
            word,
            corpus="sessions",
            agent_session_key=ANCHOR,
            context=MemorySearchToolContext(conversation_recall=_recall("sessions")),
        )
    assert calls == [([RESET], "main")]
    assert response["debug"]["candidateHits"] == 1
    assert response["debug"]["withheldHits"] == int(revoke)
    assert [row["path"] for row in response["results"]] == ([] if revoke else ["sessions/" + RESET])
    assert (word in json.dumps(response["results"])) is (not revoke)


@pytest.mark.parametrize("corpus", ["sessions", "configured"])
@pytest.mark.parametrize("change", ["group", "direct", "id", "path", "unrelated", "unchanged"])
def test_reused_archive_name_cannot_authorize_an_old_hit(tmp_path, corpus, change):
    catalog = _catalog(tmp_path, PEER)
    writer = MemorySessionCatalog(catalog.path)
    group = "agent:main:telegram:group:shared"
    writer.upsert_session(group, {"sessionId": "shared", "chatType": "group"})

    def replace_archive():
        if change == "group":
            writer.record_archive(RESET, "previous", session_key=group)
        elif change == "direct":
            writer.record_archive(RESET, "previous", session_key=ANCHOR)
        elif change == "id":
            writer.record_archive(RESET, "replacement", session_key=PEER)
        elif change == "path":
            writer.record_archive(
                RESET, "previous", session_key=PEER, path=tmp_path / "other" / RESET
            )
        elif change == "unrelated":
            writer.record_archive(
                "other.jsonl.reset.2026-08-11T08-00-00.000Z", "other", session_key=group
            )

    context, calls = _during_inventory(catalog, replace_archive)
    archived = _hit(ARCHIVE_PATH)
    live = _hit("sessions/main/peer.jsonl")
    note = _hit("memory/entry.md", "memory")
    expected = [live, note] if corpus == "configured" else [live]
    if change in {"unchanged", "unrelated"}:
        expected = [archived, *expected, archived]
    assert _filter(context, [archived, live, note, archived], recall=_recall(corpus)) == expected
    assert calls == [([RESET], "main")]


@pytest.mark.parametrize("expected", ["previous", "peer", "unrelated", None])
def test_a_grant_only_authorizes_the_named_transcript_generation(tmp_path, expected):
    catalog = _catalog(tmp_path, PEER)
    context = SessionVisibilityContext.from_catalog(
        catalog, SessionVisibilityPolicy(visibility="self")
    )
    context = replace(
        context, scoped_access=lambda caller, target: expected if target == PEER else None
    )
    archived, live = _hit(ARCHIVE_PATH), _hit("sessions/main/peer.jsonl")
    note = _hit("memory/entry.md", "memory")
    selected = {"previous": [archived, note], "peer": [note, live]}.get(expected, [note])
    assert _filter(context, [archived, note, live]) == selected


def test_archive_grant_cannot_infer_the_transcript_id_from_a_stem(tmp_path):
    catalog = _catalog(tmp_path, PEER)
    context = SessionVisibilityContext.from_catalog(
        catalog, SessionVisibilityPolicy(visibility="self")
    )
    context = replace(context, scoped_access=lambda *_: "peer")
    missing = _hit("sessions/main/peer.jsonl.reset.2026-08-11T08-00-00.000Z")
    assert _filter(context, [missing]) == []


@pytest.mark.parametrize("mode", ["sessions", "configured", "matched", "stale", "no-grant"])
def test_indexed_archive_search_checks_current_archive_owner_and_grant(tmp_path, mode):
    catalog = _catalog(tmp_path, PEER)
    writer = MemorySessionCatalog(catalog.path)
    group = "agent:main:telegram:group:shared"
    writer.upsert_session(group, {"sessionId": "shared", "chatType": "group"})
    word = "archivemap894"
    (tmp_path / RESET).write_text(
        json.dumps({"type": "message", "message": {"role": "user", "content": word}}) + "\n"
    )
    recall = _recall(mode) if mode in {"sessions", "configured"} else None

    def change_owner():
        if recall:
            writer.record_archive(RESET, "previous", session_key=group)

    visibility, calls = _during_inventory(catalog, change_owner)
    if mode in {"stale", "matched"}:
        grant = "previous" if mode == "matched" else "peer"
        visibility = replace(
            visibility, scoped_access=lambda caller, key: grant if key == PEER else None
        )
    workspace = tmp_path / "workspace"
    config = MemoryConfig(
        workspace_dir=workspace, flags=FeatureFlags(vector_search=False), citation_mode="off"
    )
    with Memory.from_workspace(
        workspace, config=config, session_catalog=catalog, session_visibility=visibility
    ) as memory:
        for _ in range(2):
            reply = memory.search(
                word,
                corpus="sessions",
                agent_session_key=ANCHOR,
                context=MemorySearchToolContext(conversation_recall=recall),
            )
            assert reply["debug"]["candidateHits"] == 1
            assert reply["debug"]["withheldHits"] == int(mode != "matched")
            assert (word in json.dumps(reply["results"])) is (mode == "matched")
    assert calls == [([RESET], "main")] * 2


@pytest.mark.parametrize("generation", ["live", "archive"])
@pytest.mark.parametrize("rotation", ["unchanged", "different-id", "different-owner"])
def test_scoped_grants_recheck_identity_after_access_callback(tmp_path, generation, rotation):
    catalog = _catalog(tmp_path, PEER)
    writer = MemorySessionCatalog(catalog.path)
    context = SessionVisibilityContext.from_catalog(
        catalog, SessionVisibilityPolicy(visibility="self")
    )
    calls = []

    def grant(requester, key):
        assert (requester, key) == (ANCHOR, PEER)
        calls.append(key)
        if generation == "archive":
            if rotation == "different-id":
                writer.record_archive(RESET, "new", session_key=PEER)
            if rotation == "different-owner":
                writer.record_archive(RESET, "previous", session_key=ANCHOR)
            return "previous"
        if rotation == "different-id":
            writer.upsert_session(PEER, {"sessionId": "replacement", "chatType": "direct"})
        if rotation == "different-owner":
            writer.remove_session(PEER)
        return "peer"

    hit = _hit(ARCHIVE_PATH if generation == "archive" else "sessions/main/peer.jsonl")
    context = replace(context, scoped_access=grant)
    assert _filter(context, [hit]) == ([hit] if rotation == "unchanged" else [])
    assert calls == [PEER]
