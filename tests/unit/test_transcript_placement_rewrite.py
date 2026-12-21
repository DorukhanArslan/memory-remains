"""Background result references must follow the active branch after a rewrite."""

from copy import deepcopy
from threading import Event
from types import SimpleNamespace

import pytest

from memory_remains.host.provider_overflow import _RecoverySession, _truncate
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.transcript_rewrite import (
    TranscriptSessionManager,
    rewrite_transcript_entries_in_session_manager,
)

PLACEMENT = "openclaw.background-result-placement"


def _manager():
    manager = TranscriptSessionManager()
    first = manager.append_message({"role": "user", "content": "question"})
    tool = manager.append_message(
        {
            "role": "toolResult",
            "toolCallId": "lookup",
            "content": [{"type": "text", "text": "long output " * 2500}],
        }
    )
    result = manager.append_message(
        {
            "role": "assistant",
            "provider": "openclaw",
            "model": "automation-result",
            "openclawModelPlacement": "pending",
            "excludeFromContext": True,
            "content": [{"type": "text", "text": "background report"}],
        }
    )
    return manager, [first, tool, result]


def _rewrite(manager, target):
    return rewrite_transcript_entries_in_session_manager(
        session_manager=manager,
        replacements=[{"entryId": target, "message": {"role": "toolResult", "content": []}}],
    )


@pytest.mark.parametrize("after", [None, 0, 1, 2])
@pytest.mark.parametrize("results", [[2], [1, 2], [0]])
def test_marker_references_follow_rewritten_messages(after, results):
    manager, ids = _manager()
    data = {
        "afterEntryId": ids[after] if after is not None else None,
        "resultEntryIds": [ids[i] for i in results],
    }
    marker = manager.append_custom_entry(PLACEMENT, data)
    before = deepcopy(manager.get_branch())
    change = _rewrite(manager, ids[1])
    assert change.changed and change.rewritten_entries == 1
    branch = manager.get_branch()
    current = [entry["id"] for entry in branch]
    assert current[0] == ids[0] and set(current).isdisjoint([*ids[1:], marker])
    assert branch[-1]["data"] == {
        "afterEntryId": current[after] if after is not None else None,
        "resultEntryIds": [current[i] for i in results],
    }
    assert branch[2]["message"] == before[2]["message"]
    assert manager.get_entries()[:4] == before


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "invalid",
        {},
        {"resultEntryIds": ["id"]},
        {"afterEntryId": 1, "resultEntryIds": ["id"]},
        {"afterEntryId": False, "resultEntryIds": ["id"]},
        {"afterEntryId": None},
        {"afterEntryId": None, "resultEntryIds": "id"},
        {"afterEntryId": None, "resultEntryIds": []},
        {"afterEntryId": None, "resultEntryIds": ["id", ""]},
        {"afterEntryId": "id", "resultEntryIds": [None]},
        {"afterEntryId": "id", "resultEntryIds": [1]},
    ],
)
def test_invalid_placement_aborts_the_whole_rewrite(data):
    manager, ids = _manager()
    manager.append_custom_entry(PLACEMENT, {"afterEntryId": ids[1], "resultEntryIds": [ids[2]]})
    leaf = manager.append_custom_entry(PLACEMENT, data)
    stored = deepcopy(manager.get_persisted_entries())
    with pytest.raises(ValueError, match="Invalid background result placement marker"):
        _rewrite(manager, ids[1])
    assert manager.get_leaf_id() == leaf
    assert manager.get_persisted_entries() == stored


@pytest.mark.parametrize("after,expected", [("", None), ("external", "external"), (" ", " ")])
def test_repeated_rewrites_keep_order_duplicates_and_external_ids(after, expected):
    manager, ids = _manager()
    marker = manager.append_custom_entry(
        PLACEMENT,
        {
            "afterEntryId": after,
            "resultEntryIds": ["external", ids[2], " ", ids[2]],
            "extra": True,
        },
    )
    manager.append_custom_entry(PLACEMENT, {"afterEntryId": marker, "resultEntryIds": [ids[2]]})
    for target in (1, 0):
        _rewrite(manager, manager.get_branch()[target]["id"])
        _, _, result, one, two = manager.get_branch()
        assert one["data"] == {
            "afterEntryId": expected,
            "resultEntryIds": ["external", result["id"], " ", result["id"]],
        }
        assert two["data"] == {"afterEntryId": one["id"], "resultEntryIds": [result["id"]]}


def test_only_custom_placements_in_the_rewritten_suffix_are_interpreted():
    manager, ids = _manager()
    manager.append_custom_entry(PLACEMENT, {})
    assert not _rewrite(manager, "not-present").changed
    target = manager.append_message({"role": "user", "content": "revised"})
    data = {"afterEntryId": ids[0], "resultEntryIds": [], "extension": 3}
    manager.append_custom_entry(PLACEMENT + ".other", data)
    manager.append_custom_message_entry(PLACEMENT, "details", True, data)
    _rewrite(manager, target)
    branch = manager.get_branch()
    assert branch[3]["data"] == {}
    assert branch[-2]["data"] == branch[-1]["details"] == data


@pytest.mark.parametrize("valid", [True, False])
def test_overflow_recovery_publishes_only_complete_placements(tmp_path, valid):
    manager, ids = _manager()
    manager.append_custom_entry(
        PLACEMENT,
        {"afterEntryId": ids[1], "resultEntryIds": [ids[2]] if valid else []},
    )
    path = tmp_path / "catalog.sqlite"
    key = "agent:main:placement"
    catalog = MemorySessionCatalog(path)
    catalog.upsert_session(key, {"sessionId": "session"})
    catalog.append_events("session", manager.get_branch(), session_key=key)
    runner = SimpleNamespace(catalog=catalog, _cancel_requested=Event(), _clock=lambda: 1234)
    session = _RecoverySession(
        runner, SimpleNamespace(session_id="session", session_key=key), "turn"
    )
    before = session.read()
    if valid:
        assert _truncate(session, 8192, 4096).truncated
    else:
        with pytest.raises(ValueError, match="Invalid background result placement marker"):
            _truncate(session, 8192, 4096)
    reopened = MemorySessionCatalog(path).read_continuation("session", session_key=key)
    if not valid:
        assert reopened["version"] == before["version"]
        assert reopened["visibleEvents"] == before["visibleEvents"]
        return
    _, tool, result, marker = reopened["visibleEvents"]
    assert tool["id"] != ids[1] and result["id"] != ids[2]
    assert marker["data"] == {"afterEntryId": tool["id"], "resultEntryIds": [result["id"]]}


@pytest.mark.parametrize("display", [False, True])
@pytest.mark.parametrize("flag", [{}, *({"excludeFromContext": value} for value in [True, False, None, 1, "true"])])
def test_overflow_rewrite_preserves_custom_message_context_choice(tmp_path, display, flag):
    manager = TranscriptSessionManager()
    manager.append_message({"role": "user", "content": "question"})
    manager.append_message({
        "role": "toolResult",
        "toolCallId": "lookup",
        "content": [{"type": "text", "text": "long output " * 2500}],
    })
    receipt_id = manager.append_custom_message_entry("activity", "receipt text", display)
    manager.append_message({"role": "user", "content": "follow-up"})
    branch = manager.get_branch()
    branch[2].update(flag)

    path = tmp_path / "catalog.sqlite"
    key = "agent:main:custom"
    catalog = MemorySessionCatalog(path)
    catalog.upsert_session(key, {"sessionId": "session"})
    catalog.append_events("session", branch, session_key=key)
    runner = SimpleNamespace(catalog=catalog, _cancel_requested=Event(), _clock=lambda: 1234)
    session = _RecoverySession(runner, SimpleNamespace(session_id="session", session_key=key), "turn")
    assert _truncate(session, 8192, 4096).truncated
    reopened = MemorySessionCatalog(path).read_continuation("session", session_key=key)
    receipt = reopened["visibleEvents"][2]
    assert receipt["id"] != receipt_id
    assert receipt["content"] == "receipt text"
    assert receipt["display"] is display
    assert ("excludeFromContext" in receipt) == bool(flag)
    assert receipt.get("excludeFromContext") == flag.get("excludeFromContext")
    visible = flag.get("excludeFromContext") is not True
    assert [m["role"] for m in reopened["context"]["messages"]].count("custom") == int(visible)
    assert [m["role"] for m in reopened["llmMessages"]].count("user") == 2 + int(visible)
