"""Admission of session-derived signals requires a host-bound origins ledger."""

import copy

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import (
    record_grounded_short_term_candidates,
    record_short_term_recalls,
)
from memory_remains.consolidation.store import read_recall_store, recall_store_path

NOW = 1_779_811_200_000
DAILY = "memory/2026-05-08.md"
ORIGIN = {"agentId": "main", "sessionId": "forgotten"}


def _hit(line=1, **extra):
    return {
        "path": DAILY, "source": "memory", "startLine": line, "endLine": line,
        "snippet": f"A note on line {line}.", "score": 0.75, **extra,
    }


def _record(root, hits, events, *, ledger=None, signal="recall"):
    return record_short_term_recalls(
        config=MemoryConfig(root), results=hits, query="a note", now_ms=NOW,
        signal_type=signal, origins=ledger, on_event=events.append,
    )


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
@pytest.mark.parametrize("path", [DAILY, "memory/.dreams/session-corpus/2026-05-08.txt", "USER.md"])
def test_unbound_origins_are_silent_even_for_skipped_paths(tmp_path, signal, path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "separate.sqlite")
    ledger.record_session_tombstones("main", ["forgotten"])
    events = []
    hits = [_hit(path=path, sessionOrigin=ORIGIN)]
    assert _record(tmp_path, hits, events, signal=signal) == 0
    assert not events and not recall_store_path(tmp_path).exists()
    assert not MemoryConfig(tmp_path).resolved_store_path().exists()


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
def test_unbound_duplicate_cannot_change_an_independent_claim_or_event(tmp_path, signal):
    # Both hits would otherwise increment the very same entry.
    independent = _hit(provenance={"originClass": "agent", "observedAt": NOW})
    dependent = _hit(sessionOrigin=ORIGIN, score=1.0)
    hits = [dependent, independent, _hit(2, path="USER.md", sessionOrigin=ORIGIN),
            _hit(3, path="MEMORY.md", sessionOrigin=None)]
    original = copy.deepcopy(hits)
    events = []
    assert _record(tmp_path, hits, events, signal=signal) == 1
    assert hits == original
    store = recall_store_path(tmp_path)
    entry, = read_recall_store(store, NOW)["entries"].values()
    assert entry[signal + "Count"] == 1
    assert entry["totalScore"] == entry["maxScore"] == 0.75
    if signal == "grounded":
        assert events == []
    else:
        recorded, skipped = events
        assert recorded["resultCount"] == skipped["eligibleResultCount"] == skipped["skippedResultCount"] == 1
        assert [row["path"] for event in events for row in event["results"]] == [DAILY, "MEMORY.md"]
    before = store.read_bytes()
    events.clear()
    assert _record(tmp_path, [dependent], events, signal=signal) == 0
    assert store.read_bytes() == before and not events


@pytest.mark.parametrize("malformed", [
    {}, "main", [], {"agentId": "main"}, {"sessionId": "id"},
    {"agentId": False, "sessionId": "id"}, {"agentId": "main", "sessionId": 5},
    {"agentId": " \ufeff", "sessionId": "id"}, {"agentId": "main", "sessionId": "  "},
    {"agentId": "", "sessionId": "id"}, {"agentId": "main", "sessionId": ""},
])
@pytest.mark.parametrize("bound", [True, False])
def test_invalid_origin_does_not_become_anonymous_or_select_a_database(tmp_path, bound, malformed):
    ledger = MemoryEntryOriginLedger(lambda _: pytest.fail("invalid origin reached the host")) if bound else None
    hits = [_hit(sessionOrigin=malformed), _hit(2, path="USER.md", sessionOrigin=malformed)]
    events = []
    assert _record(tmp_path, hits, events, ledger=ledger) == 0
    assert not events and not recall_store_path(tmp_path).exists()


def test_grounded_candidates_keep_only_entries_with_an_admissible_origin(tmp_path):
    config = MemoryConfig(tmp_path)
    items = [_hit(sessionOrigin=ORIGIN), _hit(2, sessionOrigin=None), _hit(3)]
    assert record_grounded_short_term_candidates(
        config=config, items=items, now_ms=NOW, query="corpus",
    ) == 2
    entries = read_recall_store(recall_store_path(tmp_path), NOW)["entries"]
    assert sorted(entry["startLine"] for entry in entries.values()) == [2, 3]
