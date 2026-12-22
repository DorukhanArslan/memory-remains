"""Grounded-only maintenance keeps live claims and physical phase aliases intact."""

from copy import deepcopy
import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation._backfill_prune import GroundedPrune, plan_grounded_prune
from memory_remains.consolidation.recall import (
    record_grounded_short_term_candidates,
    record_short_term_phase_signals,
    record_short_term_recalls,
)
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path


def _row(**fields):
    return {
        "source": "memory",
        "path": "memory/2026-04-03.md",
        "startLine": 1,
        "endLine": 1,
        "snippet": "Grounded only rule.",
        "groundedCount": 2,
        "recallCount": 0,
        "dailyCount": 0,
        "queryHashes": ["backfill"],
        **fields,
    }


def _store(entries):
    return {"version": 1, "entries": entries, "extra": {"keep": True}}


def test_grounded_claim_survives_a_live_recall_even_when_the_query_was_deduped(tmp_path):
    options = {"config": MemoryConfig(tmp_path), "now_ms": 1775210460000}
    snippets = ["Grounded only rule.", "Live recall-backed rule.", "Repeated interactive query."]
    hits = [
        {"source": "memory", "path": "memory/2026-04-03.md", "startLine": i, "endLine": i,
         "snippet": text, "score": 0.92, "signalCount": 2}
        for i, text in enumerate(snippets, 1)
    ]
    assert record_grounded_short_term_candidates(query="backfill", items=hits, **options) == 3
    record_short_term_recalls(query="live recall", results=[hits[1]], **options)
    record_short_term_recalls(
        query="backfill", results=[hits[2]], dedupe_by_query_per_day=True, **options
    )

    recall = json.loads(recall_store_path(tmp_path).read_bytes())
    rows = recall["entries"]
    keys = {row["startLine"]: key for key, row in rows.items()}
    assert all(row["groundedCount"] == 2 and row["queryHashes"] for row in rows.values())
    assert rows[keys[2]]["recallCount"] == 1
    assert rows[keys[3]]["recallCount"] == 0 and rows[keys[3]]["userQueryHashes"]
    assert record_short_term_phase_signals(keys=list(rows), phase="light", **options) == 3
    phases = json.loads(phase_signal_store_path(tmp_path).read_bytes())
    plan = plan_grounded_prune(recall, phases)
    assert plan.recall_keys == plan.phase_slots == {keys[1]}


def test_grounded_only_prune_settles_logical_phase_aliases_without_rewriting_snapshots():
    recall = _store({
        "old": _row(),
        "session": _row(path="memory/.dreams/session-corpus/2026-04-03.txt"),
        "interactive": _row(recallCount=1),
        "daily": _row(dailyCount=1),
        "unused": _row(groundedCount=0),
    })
    phases = _store({
        "old": {"key": "interactive", "lightHits": 1},
        "daily": {"key": " old ", "lightHits": 1},
        "alias": {"key": "old", "remHits": 1},
        "pending": {"key": "old", "remHits": 0},
        "session": {"lightHits": 2},
        "live": {"key": "daily", "remHits": 2, "lastRemAt": "2020-01-01"},
        "orphan": {"key": "unrelated-missing", "lightHits": 1},
        "host": {"metadata": {"value": 7}},
    })
    before = deepcopy((recall, phases))
    plan = plan_grounded_prune(recall, phases)
    assert plan.recall_keys == {"old", "session"}
    assert plan.phase_slots == {"daily", "alias", "pending", "session", "orphan"}
    assert (recall, phases) == before


@pytest.mark.parametrize("rows", [{}, {"live": _row(recallCount=1)}])
def test_no_grounded_prune_leaves_even_orphaned_signals_alone(rows):
    phases = _store({"orphan": {"remHits": 1}})
    assert plan_grounded_prune(_store(rows), phases) == GroundedPrune(frozenset(), frozenset())


@pytest.mark.parametrize("changes", [
    {"groundedCount": True},
    {"groundedCount": -1},
    {"dailyCount": False},
    {"dailyCount": "0"},
    {"recallCount": None},
    {"recallCount": 0.1},
    {"recallCount": -2},
    {"userQueryHashes": ["interactive"]},
    {"userQueryHashes": False},
    {"dailySourceHash": "a" * 64},
    {"source": "sessions"},
    {"path": ""},
    {"startLine": "broken"},
])
def test_ambiguous_or_non_memory_evidence_and_its_signals_survive_a_real_prune(changes):
    rows = {"old": _row(), "keep": _row(**changes), "legacy": _row()}
    del rows["legacy"]["dailyCount"]
    signals = {"alias": {"key": "keep", "remHits": 1}, "legacy": {"lightHits": 1}}
    plan = plan_grounded_prune(_store(rows), _store(signals))
    assert plan.recall_keys == {"old"}
    assert not plan.phase_slots


@pytest.mark.parametrize("removed", ["fallback", "explicit", "both"])
def test_derived_phase_key_is_retired_only_with_its_last_physical_owner(removed):
    key = "memory:memory/2026-04-03.md:1:1:claim"
    rows = {
        "": _row(claimHash="claim", recallCount=int(removed == "explicit")),
        key: _row(dailyCount=int(removed == "fallback")),
    }
    signals = {"alias": {"key": key, "lightHits": 1}}
    plan = plan_grounded_prune(_store(rows), _store(signals))
    assert plan.recall_keys == {"fallback": {""}, "explicit": {key}, "both": {"", key}}[removed]
    assert plan.phase_slots == ({"alias"} if removed == "both" else set())
