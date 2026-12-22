"""Plan workspace-wide removal of grounded-only recall and its phase signals."""

from __future__ import annotations

from dataclasses import dataclass

from memory_remains.consolidation.store_normalization import (
    normalize_short_term_recall_store,
    phase_signal_items,
)


@dataclass(frozen=True)
class GroundedPrune:
    """Physical map slots to remove from the original, unfiltered documents."""

    recall_keys: frozenset[str]
    phase_slots: frozenset[str]


def _grounded_only(row: dict) -> bool:
    # Ranking coerces absent, malformed and negative counts to zero. A destructive
    # edit needs explicit evidence that neither live counter is positive.
    return (
        all(type(row.get(name)) is int for name in ("groundedCount", "recallCount", "dailyCount"))
        and row["groundedCount"] > 0
        and row["recallCount"] == row["dailyCount"] == 0
        # A deduplicated live hit can add provenance without increasing a count.
        and row.get("userQueryHashes") in (None, [])
        and row.get("dailySourceHash") is None
    )


def plan_grounded_prune(recall: dict, phases: dict) -> GroundedPrune:
    """Select rows in validated store documents without mutating either snapshot."""
    removed: set[str] = set()
    retired: set[str] = set()
    retained: set[str] = set()
    for slot, row in recall["entries"].items():
        candidate = _grounded_only(row)
        if slot and not candidate:
            retained.add(slot)
            continue
        # A blank slot acquires a derived key which can also have an explicit
        # owner. Resolve each candidate independently to preserve both owners.
        keys = normalize_short_term_recall_store({"entries": {slot: row}}, 0)["entries"]
        if keys and candidate:
            removed.add(slot)
            retired.update(keys)
        else:
            retained.add(slot)
            retained.update(keys)

    if not removed:
        return GroundedPrune(frozenset(), frozenset())

    # Settle every alias of a retired claim, plus other orphaned ranking signals
    # as in OpenClaw. Keep unrelated opaque extensions and every surviving owner.
    phase_slots = frozenset(
        slot
        for slot, key, row in phase_signal_items(phases["entries"])
        if key not in retained
        and (key in retired or row["lightHits"] > 0 or row["remHits"] > 0)
    )
    return GroundedPrune(frozenset(removed), phase_slots)
