"""Durable projection checkpoints from OpenClaw's session-prompt-state and cache-ttl-checkpoint."""

import json

import pytest

from memory_remains import tool_result_projection as projection
from memory_remains.cache_ttl import (
    append_attempt_cache_ttl_if_needed,
    read_last_cache_ttl_timestamp,
)


def _entry(data):
    return {"type": "custom", "customType": "openclaw.cache-ttl", "data": data}


def _snapshot(pruned=(), ambiguous=(), frozen=()):
    return {
        "prunedToolResults": list(pruned),
        "ambiguousToolResultBaseKeys": list(ambiguous),
        "frozenToolResults": list(frozen),
    }


def _patch(added, removed):
    return {
        "cacheTtlDelta": {
            field: {
                "set": values,
                "remove": [v if isinstance(v, str) else v["key"] for v in removed[field]],
            }
            for field, values in added.items()
        }
    }


_BASE = _snapshot(
    [{"key": "a", "mode": "soft"}],
    ["x"],
    [{"key": "b", "sourceHash": "h1", "texts": ["first"]}],
)
_NEXT = _snapshot(
    [{"key": "a", "mode": "hard", "placeholder": "pruned"}],
    ["y"],
    [{"key": "b", "sourceHash": "h2", "texts": ["\u4fdd\u7559 🍵"]}],
)
_UPDATE = _patch(_NEXT, _snapshot(ambiguous=["x"]))
_REMOVE = _patch(_snapshot(), _NEXT)
_DAMAGED = {"cacheTtlDelta": {}}


def _restore(entries):
    state = projection.create_tool_result_prompt_projection_state()
    projection.restore_cache_ttl_tool_result_projections(state, entries)
    return state


def _reopen(entries):
    return projection.serialize_cache_ttl_tool_result_projections(_restore(entries))


def _save(state, entries):
    def append(kind, data):
        assert kind == "openclaw.cache-ttl"
        entries.append(_entry(data))

    projection.persist_tool_result_projections(state, append)


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ([_entry(_BASE)], _BASE),
        ([_entry(_BASE), _entry(_UPDATE)], _NEXT),
        ([_entry(_NEXT), _entry(_REMOVE)], _snapshot()),
        ([_entry(_BASE), _entry(_UPDATE), _entry(_REMOVE)], _snapshot()),
        ([_entry(_BASE), _entry(_UPDATE), _entry({"timestamp": 0})], _NEXT),
        ([_entry(_BASE), {"type": "reset"}, _entry(_UPDATE)], _snapshot()),
        ([_entry(_UPDATE)], _snapshot()),
        ([_entry(_BASE), _entry(_UPDATE), _entry(_snapshot())], _snapshot()),
        ([_entry(_BASE), _entry(_DAMAGED), _entry(_UPDATE)], _BASE),
        ([_entry(_BASE), _entry(_UPDATE), _entry(_DAMAGED), _entry(_REMOVE)], _NEXT),
    ],
    ids=[
        "full",
        "replace",
        "remove",
        "chain",
        "touch",
        "reset",
        "orphan",
        "new-base",
        "damaged-dependency",
        "valid-prefix",
    ],
)
def test_checkpoint_replay(entries, expected):
    assert _reopen(entries) == expected


@pytest.mark.parametrize("mode", ["empty", "ambiguous", "unchanged", "remove-last"])
def test_reopen_after_save(mode):
    entries = []
    if mode in {"unchanged", "remove-last"}:
        entries.append(_entry(_snapshot(frozen=_BASE["frozenToolResults"])))
    state = _restore(entries)
    if mode == "ambiguous":
        state.ambiguous_base_keys["x"] = None
    if mode == "remove-last":
        projection.reconcile_tool_result_prompt_projection_state([], state)
    _save(state, entries)
    _save(state, entries)
    assert _reopen(entries) == projection.serialize_cache_ttl_tool_result_projections(state)
    assert len(entries) == {"empty": 0, "ambiguous": 1, "unchanged": 1, "remove-last": 2}[mode]


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        "damaged",
        {"timestamp": True},
        {"timestamp": float("inf")},
        {"timestamp": 10**500},
        {"timestamp": 42, "frozenToolResults": []},
        {"prunedToolResults": None},
        {**_BASE, "cacheTtlDelta": None},
        {"cacheTtlDelta": {"prunedToolResults": {"set": [], "remove": []}}},
        _patch(_snapshot([{"key": "a", "mode": "hard"}]), _snapshot()),
        _patch(_snapshot(frozen=[{"key": "b", "sourceHash": "h", "texts": [1]}]), _snapshot()),
        _patch(_snapshot(), _snapshot(frozen=[{"key": None}])),
    ],
)
def test_damage_breaks_dependencies_and_forces_a_new_full_checkpoint(invalid):
    entries = [_entry(_BASE), _entry(_UPDATE), _entry(invalid), _entry(_REMOVE)]
    state = _restore(entries)
    assert projection.serialize_cache_ttl_tool_result_projections(state) == _NEXT
    state.ambiguous_base_keys["new"] = None
    _save(state, entries)
    assert entries[-1]["data"] == projection.serialize_cache_ttl_tool_result_projections(state)
    assert _reopen(entries) == entries[-1]["data"]


def test_removals_precede_assignments_and_restoration_respects_live_state():
    entries = [_entry(_BASE), _entry(_patch(_NEXT, _BASE))]
    assert _reopen(entries) == _NEXT
    state = projection.create_tool_result_prompt_projection_state()
    state.source_hash_by_key["b"] = "live"
    projection.record_tool_result_prompt_projection(state, "a", {"content": []}, "soft")
    projection.restore_cache_ttl_tool_result_projections(state, entries)
    assert state.restored_cache_ttl == {}
    assert state.source_hash_by_key == {"b": "live"}
    assert "b" not in state.replacements


def test_clones_update_only_their_branch_and_ignore_unrelated_entries():
    original = [_entry(_BASE)]
    left = _restore(original)
    right = projection.clone_tool_result_prompt_projection_state(left)
    left.ambiguous_base_keys.clear()
    right.ambiguous_base_keys["right"] = None
    first, second = list(original), list(original)
    _save(left, first)
    _save(right, second)
    assert second[-1]["data"] == _patch(_snapshot(ambiguous=["right"]), _snapshot())
    first.extend([None, {"type": "custom", "customType": "other", "data": _UPDATE}])
    assert _reopen(first) == {**_BASE, "ambiguousToolResultBaseKeys": []}
    assert _reopen(second) == {**_BASE, "ambiguousToolResultBaseKeys": ["x", "right"]}


@pytest.mark.parametrize("durable", [False, True])
@pytest.mark.parametrize("retry_empty", [False, True])
def test_uncertain_append_reestablishes_the_whole_base(durable, retry_empty):
    entries = [_entry(_BASE)]
    state = _restore(entries)
    state.ambiguous_base_keys.clear()

    def reject(_kind, data):
        if durable:
            entries.append(_entry(data))
        raise OSError("append rejected")

    with pytest.raises(OSError, match="append rejected"):
        projection.persist_tool_result_projections(state, reject)
    assert _reopen(entries) == ({**_BASE, "ambiguousToolResultBaseKeys": []} if durable else _BASE)
    if retry_empty:
        state.restored_cache_ttl.clear()
        projection.reconcile_tool_result_prompt_projection_state([], state)
    else:
        state.ambiguous_base_keys["x"] = None  # Restore the value before the uncertain append.
    before = len(entries)
    _save(state, entries)
    _save(state, entries)
    assert len(entries) == before + 1
    assert entries[-1]["data"] == (_snapshot() if retry_empty else _BASE)
    assert _reopen(entries) == entries[-1]["data"]


def test_attempt_touch_and_ordinary_writes_share_the_checkpoint(tmp_path):
    path = tmp_path / "history.jsonl"

    def append(kind, data):
        assert kind == "openclaw.cache-ttl"
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(_entry(data)) + "\n")

    state = projection.create_tool_result_prompt_projection_state()
    state.ambiguous_base_keys["a"] = None
    projection.persist_tool_result_projections(state, append)
    state.ambiguous_base_keys["b"] = None
    for now in (41, 42):
        assert append_attempt_cache_ttl_if_needed(
            append_custom_entry=append,
            timed_out_during_compaction=False,
            compaction_occurred_this_attempt=False,
            config={"agents": {"defaults": {"contextPruning": {"mode": "cache-ttl"}}}},
            provider="anthropic",
            model_id="m",
            tool_result_prompt_projection_state=state,
            now=now,
        )
    projection.persist_tool_result_projections(state, append)
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(entries) == 3
    assert entries[0]["data"] == _snapshot(ambiguous=["a"])
    touch = {"provider": "anthropic", "modelId": "m"}
    assert entries[1]["data"] == {
        **touch,
        "timestamp": 41,
        **_patch(_snapshot(ambiguous=["b"]), _snapshot()),
    }
    assert entries[2]["data"] == {**touch, "timestamp": 42}
    assert read_last_cache_ttl_timestamp(entries, touch) == 42
    assert _reopen(entries) == _snapshot(ambiguous=["a", "b"])


def _size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


@pytest.mark.parametrize("limit", [65_535, 65_536])
def test_delta_byte_boundary_counts_utf8_wrapper_and_prior_changes(limit):
    first = _patch(_snapshot(ambiguous=["first"]), _snapshot())
    mark = {"key": "a", "mode": "hard", "placeholder": "😀"}
    update = _patch(_snapshot([mark]), _snapshot())
    mark["placeholder"] += "x" * (limit - _size(first) - _size(update))
    entries = [_entry(_snapshot()), _entry(first)]
    state = _restore(entries)
    state.restored_cache_ttl["a"] = {"mode": "hard", "placeholder": mark["placeholder"]}
    _save(state, entries)
    full = _snapshot([mark], ambiguous=["first"])
    assert entries[-1]["data"] == (update if limit < 65_536 else full)
    assert _reopen(entries) == full


def test_checkpoint_after_31_deltas_including_reopened_entries():
    entries = []
    state = _restore([])
    for index in range(66):
        state.ambiguous_base_keys[str(index)] = None
        _save(state, entries)
        assert ("cacheTtlDelta" in entries[-1]["data"]) == (index % 32 != 0)
        state = _restore(entries)
        assert list(state.ambiguous_base_keys) == [str(i) for i in range(index + 1)]


def test_failed_touch_and_mutable_append_payload_do_not_change_the_next_delta():
    state = _restore([_entry(_BASE)])
    entries = []
    state.ambiguous_base_keys.clear()

    def fail(_kind, _data):
        raise OSError("touch rejected")

    with pytest.raises(OSError, match="touch rejected"):
        append_attempt_cache_ttl_if_needed(
            append_custom_entry=fail,
            timed_out_during_compaction=False,
            compaction_occurred_this_attempt=False,
            config={"agents": {"defaults": {"contextPruning": {"mode": "cache-ttl"}}}},
            provider="anthropic",
            model_id="m",
            tool_result_prompt_projection_state=state,
            now=100,
        )
    _save(state, entries)
    assert entries[0]["data"] == {**_BASE, "ambiguousToolResultBaseKeys": []}
    entries[0]["data"]["frozenToolResults"].clear()
    _save(state, entries)
    assert len(entries) == 1, "the callback must not own the writer's checkpoint"
