"""Queued recalls retain the source authority in effect when the hit surfaced."""

from threading import Event

import pytest

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.tools.memory_search import MemorySearchRecallOwner, MemorySearchToolContext

NOW = 1_794_614_400_000
SOURCE = {"agentId": "main", "sessionId": "original"}


def _hit(line, **fields):
    return {
        "path": "memory/2026-11-13.md", "source": "memory", "startLine": line, "endLine": line,
        "score": 0.8, "snippet": f"Recorded preference {line}.", **fields,
    }


def _submit(owner, store, query, hits):
    owner.submit(
        context=MemorySearchToolContext(recall=owner), store=store, config=store.config,
        query=query, results=hits, now_ms=NOW,
    )


def _lines(root):
    entries = read_recall_store(recall_store_path(root), NOW)["entries"]
    return sorted(entry["startLine"] for entry in entries.values())


@pytest.mark.parametrize("agent,routing,admit", [
    ("other", "shared", False), (" MaIn ", "shared", True),
    ("Main", "separate", False), ("Main", "unmapped", False),
])
def test_only_a_matching_agent_fence_supplies_the_ledger(tmp_path, agent, routing, admit):
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    databases = {"main": tmp_path / "origins.sqlite"}
    if routing != "unmapped":
        databases[agent] = databases["main"] if routing == "shared" else tmp_path / "other.sqlite"
    ledger = MemoryEntryOriginLedger(databases.__getitem__)
    if routing == "separate":
        ledger.record_session_tombstones(agent, [SOURCE["sessionId"]])
    store = SQLiteMemoryStore(config, None, revision_fence=ledger.revision_fence(agent))
    events = []
    owner = MemorySearchRecallOwner(config, on_event=events.append)
    _submit(owner, store, "preferences", [_hit(1, sessionOrigin=SOURCE)])
    owner.wait(timeout=15)
    assert [row.session_id for row in ledger.list("main")] == (["original"] if admit else [])
    assert [event["type"] for event in events] == (["memory.recall.recorded"] if admit else [])
    assert _lines(tmp_path) == ([1] if admit else [])


@pytest.mark.parametrize("binding", ["unbound", "forgotten", "rebound", "explicit"])
def test_rebinding_a_fence_cannot_authorize_queued_session_hits(tmp_path, binding):
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    initial = MemoryEntryOriginLedger(lambda _: tmp_path / "initial.sqlite")
    replacement = MemoryEntryOriginLedger(lambda _: tmp_path / "replacement.sqlite")
    # Neither the old ledger nor the replacement alone can admit an in-flight hit.
    denied = replacement if binding == "rebound" else initial
    denied.record_session_tombstones("main", ["original"])
    explicit = MemoryEntryOriginLedger(lambda _: tmp_path / "explicit.sqlite")
    store = SQLiteMemoryStore(config, None)
    if binding != "unbound":
        store.revision_fence = initial.revision_fence("main")

    waiting, release, expired = Event(), Event(), Event()
    events = []

    def observe(event):
        events.append((event["query"], [row["startLine"] for row in event["results"]]))
        if event["query"] == "first":
            waiting.set()
            if not release.wait(15):
                expired.set()

    bound = binding == "explicit"
    owner = MemorySearchRecallOwner(config, origins=explicit if bound else None, on_event=observe)
    # Keep the sole worker busy until the second search has returned and its fence has changed.
    _submit(owner, store, "first", [_hit(1)])
    try:
        assert waiting.wait(15)
        _submit(owner, store, "second", [
            _hit(2), _hit(3, sessionOrigin=SOURCE), _hit(4, path="USER.md", sessionOrigin=SOURCE),
        ])
        store.revision_fence = replacement.revision_fence("main")
    finally:
        release.set()
    owner.wait(timeout=15)
    assert not expired.is_set()
    assert _lines(tmp_path) == ([1, 2, 3] if bound else [1, 2])
    expected = [("first", [1]), ("second", [2, 3]), ("second", [4])] if bound else [
        ("first", [1]), ("second", [2]),
    ]
    assert events == expected
    assert initial.list("main") == replacement.list("main") == []
    assert [row.session_id for row in explicit.list("main")] == (["original"] if bound else [])
