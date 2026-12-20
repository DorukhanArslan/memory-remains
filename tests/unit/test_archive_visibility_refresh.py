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
