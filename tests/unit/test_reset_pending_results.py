"""An explicitly retained reset tail must not release unplaced background results."""

import asyncio
from copy import deepcopy

import pytest

from memory_remains.compaction_replay import ReplayModel
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostModelResult, HostSessionRunner, ProviderTurnExecutor, SessionState
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_context import (
    build_session_context,
    is_session_history_prelude,
    iterate_session_context_messages,
)
from memory_remains.session_context_window import (
    iterate_session_context_entries,
    select_reset_kept_entries,
)
from memory_remains.tool_result_projection import session_context_entries

PLACEMENT = "openclaw.background-result-placement"
RESET = {"id": "reset", "type": "reset", "firstKeptEntryId": "start"}
START = {"id": "start", "type": "message", "message": {"role": "user", "content": "Begin."}}


def _result(key, **changes):
    message = {
        "role": "assistant",
        "provider": "openclaw",
        "model": "automation-result",
        "excludeFromContext": True,
        "openclawModelPlacement": "pending",
        "content": [{"type": "text", "text": f"Result {key}."}],
        **changes,
    }
    return {"type": "message", "id": key, "message": message}


def _marker(*ids, key="marker"):
    return {"id": key, "type": "custom", "customType": PLACEMENT,
            "data": {"afterEntryId": None, "resultEntryIds": list(ids)}}


def _texts(messages):
    return [m["content"][0]["text"] for m in messages
            if m["role"] == "assistant" and m["content"][0]["text"].startswith("Result ")]


def _selected(entries):
    return [e["id"] for e, _ in iterate_session_context_entries(entries) if e["type"] == "message"]


@pytest.mark.parametrize("changes", [
    {"provider": "OpenClaw"}, {"provider": None}, {"provider": "other"},
    {"model": "Automation-Result"}, {"model": None}, {"model": "other"},
    {"role": "user"}, {"excludeFromContext": 1}, {"excludeFromContext": "true"},
    {"excludeFromContext": False}, {"openclawModelPlacement": "Pending"},
    {"openclawModelPlacement": True}, {"openclawModelPlacement": "done"},
])
def test_reset_retains_ordinary_messages_without_a_placement(changes):
    ordinary = _result("ordinary", **changes)
    display_only = _result("display")
    del display_only["message"]["openclawModelPlacement"]
    assert _selected([START, ordinary, display_only, RESET]) == ["start", "ordinary", "display"]


@pytest.mark.parametrize("data", [
    None, [], {}, {"resultEntryIds": ["c"]},
    {"afterEntryId": False, "resultEntryIds": ["c"]},
    {"afterEntryId": 0, "resultEntryIds": ["c"]},
    {"afterEntryId": None}, {"afterEntryId": None, "resultEntryIds": "c"},
    {"afterEntryId": None, "resultEntryIds": []},
    *[{"afterEntryId": "start", "resultEntryIds": ["c", item]}
      for item in ("", None, False, {}, [], 3, "start", "missing", "ordinary")],
])
def test_malformed_or_partly_unresolved_placement_retains_no_pending_rows(data):
    entries = [START, _result("c"), _result("ordinary", provider="other"),
               {**_marker(), "data": data}, RESET]
    assert _selected(entries) == ["start", "ordinary"]


@pytest.mark.parametrize(("markers", "expected"), [
    ([], []),
    ([_marker("d")], ["d"]),
    ([_marker("d", "c", "d")], ["c", "d"]),
    ([_marker("d"), _marker("d", key="again")], ["d"]),
    ([_marker("d"), _marker("c", key="again")], ["c", "d"]),
    ([_marker("d"), _marker("c", "unknown", key="broken")], ["d"]),
    ([{**_marker("c"), "customType": PLACEMENT + ".other"}], []),
    ([{**_marker("c"), "type": "custom_message"}], []),
])
def test_only_existing_retained_results_survive_once_in_source_order(markers, expected):
    tail = [START, _result("c"), _result("d"), *markers]
    branch = [*tail, RESET]
    prior = deepcopy(branch)
    assert [entry["id"] for entry in select_reset_kept_entries(tail)] == ["start", *expected]
    assert _selected(branch) == ["start", *expected]
    assert session_context_entries(branch) == [RESET, START, *[_result(key) for key in expected]]
    messages = list(iterate_session_context_messages(branch))
    assert all(is_session_history_prelude(m) for m in messages)
    assert _texts(messages) == [f"Result {key}." for key in expected]
    assert branch == prior


@pytest.mark.parametrize("tail", [
    [_marker("c"), _result("c")],
    [_result("c"), _result("c"), _marker("c")],
    [_result("c"), {"type": "session_info", "id": "c"}, _marker("c")],
    [_result("c"), _marker("c"), _marker("c")],
    [_result("c"), {"type": "reset", "id": "old"}, _marker("c")],
    [_result("c"), {"type": "branch_summary", "id": "summary"}, _marker("c")],
])
def test_ambiguous_ids_forward_references_and_cross_boundary_markers_are_ignored(tail):
    assert _selected([START, *tail, RESET]) == ["start"]


def test_markers_do_not_move_results_across_the_retained_window_or_active_reset():
    assert _selected([_result("c"), START, _marker("c"), RESET]) == ["start"]
    assert _selected([START, _result("c"), RESET, _marker("c")]) == ["start"]
    assert _selected([_result("c"), START, _result("c"), _marker("c"), RESET]) == ["start"]
    nested = [START, _result("c"), _marker("c"), {"type": "reset", "id": "old"},
              _result("d"), _marker("d", key="new"), RESET]
    assert _selected(nested) == ["start", "c", "d"]


def test_markers_never_add_results_to_current_or_compacted_context():
    entries = [START, _result("c"), _marker("c")]
    assert _selected(entries) == ["start"]
    compact = {**RESET, "type": "compaction"}
    assert _selected([*entries, compact]) == ["start"]
    assert _selected([START, RESET, _result("c"), _marker("c")]) == ["start"]


@pytest.mark.parametrize("use_provider", [False, True])
@pytest.mark.parametrize(("placed", "expected"), [
    ((), []), (("d",), ["Result d."]), (("d", "c", "d"), ["Result c.", "Result d."]),
])
def test_only_the_current_owners_placement_reaches_model_and_reopened_catalog(
    tmp_path, use_provider, placed, expected,
):
    path = tmp_path / "sessions.sqlite"
    owner = MemorySessionCatalog(path)
    key = "agent:main:thread"
    state = SessionState.new(session_key=key, session_id="shared")
    root = tmp_path / "workspace"
    runner = HostSessionRunner.open(
        root, catalog=owner, session=state,
        config=MemoryConfig(root, flags=FeatureFlags(vector_search=False)),
        now_ms=lambda: 1_794_182_400_000, flush_config={"enabled": False},
    )

    def seed(catalog, session_key, ids):
        entries = [START, _result("c"), _result("d")]
        if ids:
            entries.append(_marker(*ids))
        entries.append(RESET)
        catalog.upsert_session(session_key, {"sessionId": "shared"})
        catalog.append_events("shared", entries, session_key=session_key)
        return entries

    source = seed(owner, key, placed)
    peer = MemorySessionCatalog(path, agent_id="other")
    peer_key = "agent:other:thread"
    seed(peer, peer_key, ("c",))
    seen = []

    async def stream(request):
        seen.append(_texts(request["messages"]))
        return {
            "role": "assistant", "content": [{"type": "text", "text": "Done."}],
            "provider": "openai", "model": "gpt-5.4", "api": "openai-responses",
            "stopReason": "stop", "timestamp": 1_794_182_400_000,
        }

    async def summarize(_request):
        pytest.fail("Unexpected compaction")

    async def direct(turn):
        assert _texts(turn.messages) == expected
        seen.append(_texts(turn.model_request()["messages"]))
        return HostModelResult()

    try:
        executor = ProviderTurnExecutor(
            ReplayModel("openai", "openai-responses", "gpt-5.4"), 128_000, stream, summarize,
        ) if use_provider else direct
        result = asyncio.run(runner.run_turn("Continue.", execute=executor))
    finally:
        runner.kit.close()
    assert result.transcript_committed and not result.failures
    assert seen == [expected] and _texts(result.messages) == expected
    reopened = MemorySessionCatalog(path).read_continuation("shared", session_key=key)
    assert reopened["events"][:len(source)] == source
    assert reopened["visibleEvents"][:len(source)] == source
    assert _texts(reopened["context"]["messages"]) == _texts(reopened["llmMessages"]) == expected
    assert _texts(build_session_context(source)["messages"]) == expected
    other = peer.read_continuation("shared", session_key=peer_key)
    assert _texts(other["llmMessages"]) == ["Result c."]


@pytest.mark.parametrize("mode", ["late", "swapped", "in-place", "same"])
def test_lazy_hydration_cannot_introduce_an_unselected_pending_result(mode):
    item = _result("c")
    if mode in {"late", "in-place"}:
        item["message"] = {"role": "assistant"}
    markers = [_marker("c")] if mode in {"swapped", "same"} else []

    def hydrate(entry):
        if entry.get("id") != "c":
            return entry
        if mode == "in-place":
            entry.update(_result("c"))
            return entry
        return _result("d" if mode == "swapped" else "c")

    messages = list(iterate_session_context_messages([START, item, *markers, RESET], hydrate))
    assert _texts(messages) == (["Result c."] if mode == "same" else [])


@pytest.mark.parametrize("placed", [False, True])
def test_hidden_pending_tool_frame_cannot_leave_an_orphan_or_reassign_its_result(placed):
    call = [{"type": "toolCall", "id": "lookup", "name": "get", "arguments": {}}]
    ordinary = _result("ordinary", provider="other", content=call)
    hidden = _result("pending", content=call)
    receipt = {"type": "message", "id": "tool",
               "message": {"role": "toolResult", "toolCallId": "lookup", "content": "receipt"}}
    markers = [_marker("pending")] if placed else []
    actual = _selected([START, ordinary, hidden, receipt, *markers, RESET])
    assert actual == ["start", "ordinary", *(["pending", "tool"] if placed else [])]


@pytest.mark.parametrize("key", ["", None, " ", "start", "c"])
def test_a_marker_with_no_unique_identity_is_ignored(key):
    assert _selected([START, _result("c"), _marker("c", key=key), RESET]) == ["start"]


@pytest.mark.parametrize("after", [None, "", " ", "start", "external", "shadow"])
def test_after_entry_is_an_opaque_position_and_never_authorizes_a_second_result(after):
    duplicate = {"type": "session_info", "id": "shadow"}
    placement = _marker("c")
    placement["data"]["afterEntryId"] = after
    tail = [START, duplicate, _result("c"), _result("d"), duplicate.copy(), placement]
    assert _selected([*tail, RESET]) == ["start", "c"]


@pytest.mark.parametrize("mode", ["ordinary", "same", "late", "in-place", "swapped"])
def test_lazy_hydration_skips_tool_payloads_of_hidden_assistants(mode):
    call = [{"type": "toolCall", "id": "lookup", "name": "get", "arguments": {}}]
    item = _result("c", content=call)
    placed = mode in {"same", "swapped"}
    if not placed:
        item["message"] = {"role": "assistant", "content": call}
    receipt = {"type": "message", "id": "tool",
               "message": {"role": "toolResult", "toolCallId": "lookup", "content": "receipt"}}
    markers = [_marker("c")] if placed else []
    read = []

    def hydrate(entry):
        read.append(entry["id"])
        if entry.get("id") != "c" or mode == "ordinary":
            return entry
        if mode == "in-place":
            entry.update(_result("c", content=call))
            return entry
        return _result("d" if mode == "swapped" else "c", content=call)

    entries = [START, item, receipt, *markers, RESET]
    stream = iterate_session_context_messages(entries, hydrate)
    assert next(stream)["role"] == "user"
    assert read == ["start"]
    keep = mode in {"ordinary", "same"}
    assert [message["role"] for message in stream] == (["assistant", "toolResult"] if keep else [])
    assert read == ["start", "c", *(["tool"] if keep else [])]


def test_identical_tool_objects_reused_by_two_frames_are_selected_by_occurrence():
    call = [{"type": "toolCall", "id": "lookup", "name": "get", "arguments": {}}]
    ordinary = _result("ordinary", provider="other", content=call)
    hidden = _result("pending", content=call)
    receipt = {"type": "message", "id": "tool",
               "message": {"role": "toolResult", "toolCallId": "lookup", "content": "receipt"}}
    tail = [START, ordinary, receipt, hidden, receipt]
    assert select_reset_kept_entries(tail) == [START, ordinary, receipt]
    assert _selected([*tail, RESET]) == ["start", "ordinary", "tool"]
    assert [m["role"] for m in iterate_session_context_messages([*tail, RESET])] == [
        "user", "assistant", "toolResult",
    ]


@pytest.mark.parametrize("mode", ["ordinary", "in-place", "copy"])
def test_hydration_of_an_earlier_row_never_validates_a_mixed_marker(mode):
    ordinary = _result("a", provider="other")
    entries = [START, ordinary, _result("b"), _marker("a", "b"), RESET]
    read = []

    def hydrate(entry):
        read.append(entry["id"])
        if entry["id"] == "a":
            if mode == "in-place":
                entry["message"].update(_result("a")["message"])
            elif mode == "copy":
                return _result("a")
        return entry

    messages = list(iterate_session_context_messages(entries, hydrate))
    assert _texts(messages) == (["Result a."] if mode == "ordinary" else [])
    assert read == ["start", "a"]
