"""Find the reset boundary and retained messages in a session."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, Literal

from memory_remains.replay_repair import _classify_tool_use_result_pairing

ContextKind = Literal["current", "retained", "reset-retained"]

_MISSING: Any = object()


def _strict_equal(left: Any, right: Any) -> bool:
    """JS ``===`` for JSON values (``True == 1`` is false there)."""

    if left is _MISSING or right is _MISSING:
        return left is right
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    return type(left) is type(right) and left == right


def _is_excluded_custom_message(entry: Mapping[str, Any]) -> bool:
    return entry.get("type") == "custom_message" and entry.get("excludeFromContext") is True


def _is_pending_result(message: object) -> bool:
    return (
        isinstance(message, Mapping)
        and message.get("role") == "assistant"
        and message.get("provider") == "openclaw"
        and message.get("model") == "automation-result"
        and message.get("excludeFromContext") is True
        and message.get("openclawModelPlacement") == "pending"
    )


def _placed_results(
    retained: Sequence[Mapping[str, Any]], branch: Sequence[Mapping[str, Any]],
) -> set[str]:
    """A marker can only keep unambiguous, earlier results in this reset tail."""
    counts = Counter(key for row in branch if isinstance(key := row.get("id"), str))
    pending: set[str] = set()
    placed: set[str] = set()
    for row in retained:
        kind = row.get("type")
        if kind in ("reset", "branch_summary"):
            pending.clear()
            continue
        key = row.get("id")
        if not isinstance(key, str) or not key.strip() or counts[key] != 1:
            continue
        if kind == "message" and _is_pending_result(row["message"]):
            pending.add(key)
        if kind != "custom" or row.get("customType") != "openclaw.background-result-placement":
            continue
        data = row.get("data")
        if not isinstance(data, Mapping):
            continue
        after = data.get("afterEntryId", _MISSING)
        if after is not None and not isinstance(after, str):
            continue
        results = data.get("resultEntryIds")
        if isinstance(results, list) and results and all(
            isinstance(item, str) and item in pending for item in results
        ):
            placed.update(results)
    return placed


def select_reset_kept_entries(entries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Select the reset tail without adding, reordering or mutating messages."""
    return list(_iter_reset_kept_entries(entries, entries, None))


def _iter_reset_kept_entries(
    entries: Sequence[Mapping[str, Any]], branch: Sequence[Mapping[str, Any]],
    read_entry: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None,
) -> Iterator[Mapping[str, Any]]:
    # Keep the original tool pairing. Removing an intervening assistant before
    # pairing could make an unrelated tool result eligible for retention.
    rows = [entry for entry in entries if entry.get("type") == "message"]
    pairing = _classify_tool_use_result_pairing([entry["message"] for entry in rows])
    owners = {
        occurrence.source_result_index: frame.start_index
        for frame in pairing.frames
        for occurrence in frame.occurrences
        if occurrence.source_result_index is not None
    }
    # Validate the original rows together. Hydrating one of them in place must
    # never legitimize a mixed marker or reassign another result.
    pending = {
        index: entry.get("id")
        for index, entry in enumerate(rows)
        if _is_pending_result(entry["message"])
    }
    placed = _placed_results(entries, branch) if pending else set()
    hidden = {
        index for index, key in pending.items() if not isinstance(key, str) or key not in placed
    }
    for index, entry in enumerate(rows):
        if index in hidden:
            continue
        role = entry["message"].get("role")
        if role == "toolResult":
            if index not in owners or owners[index] in hidden:
                continue
        elif role not in ("user", "assistant"):
            continue
        if read_entry is not None:
            entry = read_entry(entry)
            if _is_pending_result(entry.get("message")) and (
                index not in pending or entry.get("id") != pending[index]
            ):
                hidden.add(index)
                continue
        yield entry


def resolve_session_context_window(entries: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    """``resolveSessionContextWindow``: ``(boundaryIndex, firstKeptIndex)``, ``-1`` without a boundary."""

    boundary_index = -1
    for index in range(len(entries) - 1, -1, -1):
        if entries[index].get("type") in ("reset", "compaction"):
            boundary_index = index
            break
    wanted = entries[boundary_index].get("firstKeptEntryId", _MISSING) if boundary_index >= 0 else _MISSING
    found = next(
        (i for i, entry in enumerate(entries) if _strict_equal(entry.get("id", _MISSING), wanted)),
        -1,
    )
    return boundary_index, found if 0 <= found < boundary_index else boundary_index


def iterate_session_context_entries(
    path_entries: Sequence[Mapping[str, Any]],
) -> Iterator[tuple[Mapping[str, Any], ContextKind]]:
    """``iterateSessionContextEntries``: ``(entry, context)`` pairs inside the context window."""

    yield from _iterate_session_context_entries(path_entries, None)


def _iterate_session_context_entries(
    path_entries: Sequence[Mapping[str, Any]],
    read_entry: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None,
) -> Iterator[tuple[Mapping[str, Any], ContextKind]]:
    boundary_index, first_kept_index = resolve_session_context_window(path_entries)
    boundary = path_entries[boundary_index] if boundary_index >= 0 else None
    if boundary is not None and boundary.get("type") == "reset":
        yield boundary, "current"
        retained = path_entries[first_kept_index:boundary_index]
        for entry in _iter_reset_kept_entries(retained, path_entries, read_entry):
            yield entry, "reset-retained"
        first_kept_index = boundary_index + 1
    elif boundary is not None:
        yield read_entry(boundary) if read_entry is not None else boundary, "current"
    for index, entry in enumerate(path_entries):
        if index == boundary_index or index < first_kept_index:
            continue
        if entry.get("type") not in ("message", "custom_message", "branch_summary"):
            continue
        if _is_excluded_custom_message(entry):
            continue
        message = entry.get("message")
        if (
            entry.get("type") == "message"
            and isinstance(message, Mapping)
            and message.get("excludeFromContext") is True
        ):
            continue
        context: ContextKind = "retained" if index < boundary_index else "current"
        yield read_entry(entry) if read_entry is not None else entry, context


__all__ = [
    "ContextKind",
    "iterate_session_context_entries",
    "resolve_session_context_window",
    "select_reset_kept_entries",
]
