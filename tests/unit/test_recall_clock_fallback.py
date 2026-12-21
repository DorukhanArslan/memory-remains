"""An invalid injected clock must not discard recall or replace its original timestamp."""

import json
from unittest.mock import patch

import pytest

from memory_remains import MemoryConfig, current_time
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import recall_store_path

NOW = 1_780_142_400_000
STAMP = "2026-05-30T12:00:00.000Z"
LIMIT = 8_640_000_000_000_000
PATH = "memory/2026-05-30.md"
TEXT = "Bounded recall timestamp note."


def _hit(path=PATH, line=1, snippet=TEXT):
    return {
        "path": path,
        "source": "memory",
        "snippet": snippet,
        "startLine": line,
        "endLine": line,
        "score": 0.9,
    }


def _record(root, when, *hits, **kwargs):
    return record_short_term_recalls(
        config=MemoryConfig(root),
        query="bounded recall",
        results=list(hits),
        now_ms=when,
        timezone="Pacific/Auckland",
        **kwargs,
    )


@pytest.mark.parametrize(
    "when",
    [
        LIMIT + 1,
        -LIMIT - 1,
        float("nan"),
        float("inf"),
        float("-inf"),
        pytest.param(10**400, id="huge"),
    ],
)
def test_out_of_range_recall_uses_one_clock_for_store_events_and_lineage(tmp_path, when):
    note = tmp_path / PATH
    note.parent.mkdir()
    note.write_text(f"{TEXT}\nPrior observation.\n", encoding="utf-8")
    path = recall_store_path(tmp_path)
    assert _record(tmp_path, NOW - 1, _hit(line=2, snippet="Prior observation.")) == 1
    previous = json.loads(path.read_bytes())["entries"]
    origins = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    source = {**_hit(), "sessionOrigin": {"agentId": "main", "sessionId": "source"}}
    events = []
    with patch.object(current_time, "_date_now_ms", return_value=NOW) as clock:
        assert (
            _record(
                tmp_path, when, source, _hit("MEMORY.md"), origins=origins, on_event=events.append
            )
            == 1
        )
    clock.assert_called_once_with()
    store = json.loads(path.read_bytes())
    assert store["updatedAt"] == STAMP
    entries = store["entries"]
    assert len(entries) == 2
    for key, old in previous.items():
        assert entries.pop(key) == old
    (entry,) = entries.values()
    assert entry["firstRecalledAt"] == entry["lastRecalledAt"] == STAMP
    assert entry["recallDays"] == ["2026-05-31"]
    assert entry["provenance"]["observedAt"] == NOW
    (origin,) = origins.list("main")
    assert (origin.entry_key, origin.observed_at) == (entry["key"], NOW)
    assert [(event["type"], event["timestamp"]) for event in events] == [
        ("memory.recall.recorded", STAMP),
        ("memory.recall.skipped", STAMP),
    ]


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
def test_fallback_preserves_previous_first_recall_and_deduplication(tmp_path, signal):
    options = {"signal_type": signal, "dedupe_by_query_per_day": True}
    path = recall_store_path(tmp_path)
    assert _record(tmp_path, -1, _hit(), **options) == 1
    with patch.object(current_time, "_date_now_ms", return_value=NOW):
        for _ in range(2):
            assert _record(tmp_path, LIMIT + 1, _hit(), **options) == 1
    (entry,) = json.loads(path.read_bytes())["entries"].values()
    assert entry["firstRecalledAt"] == "1969-12-31T23:59:59.999Z"
    assert entry["recallDays"] == ["1970-01-01", "2026-05-31"]
    assert entry[f"{signal}Count"] == 2


def test_skipped_only_fallback_does_not_create_a_recall_store(tmp_path):
    events = []
    with patch.object(current_time, "_date_now_ms", return_value=NOW):
        assert _record(tmp_path, -LIMIT - 1, _hit("MEMORY.md"), on_event=events.append) == 0
    (event,) = events
    assert (event["type"], event["timestamp"]) == ("memory.recall.skipped", STAMP)
    assert not recall_store_path(tmp_path).exists()


@pytest.mark.parametrize(
    "when, expected",
    [
        (0, "1970-01-01T00:00:00.000Z"),
        (-1, "1969-12-31T23:59:59.999Z"),
        (NOW, STAMP),
        (-LIMIT, None),
        (LIMIT, None),
    ],
)
def test_valid_date_never_substitutes_wall_clock(tmp_path, when, expected):
    path = recall_store_path(tmp_path)
    assert _record(tmp_path, NOW - 1, _hit()) == 1
    original = path.read_bytes()
    with patch.object(current_time, "_date_now_ms", side_effect=AssertionError):
        if expected is None:
            # Valid JS dates beyond Python's calendar must not be relabeled as current.
            with pytest.raises((ValueError, OverflowError, OSError)):
                _record(tmp_path, when, _hit())
            assert path.read_bytes() == original
        else:
            assert _record(tmp_path, when, _hit()) == 1
            (entry,) = json.loads(path.read_bytes())["entries"].values()
            assert entry["lastRecalledAt"] == expected


@pytest.mark.parametrize("when", [None, False, True, "2026-05-30", {}])
def test_non_numeric_input_cannot_authorize_a_rewrite(tmp_path, when):
    assert _record(tmp_path, NOW, _hit()) == 1
    path = recall_store_path(tmp_path)
    previous = path.read_bytes()
    with pytest.raises(TypeError):
        _record(tmp_path, when, _hit(snippet="Unrelated replacement."))
    assert path.read_bytes() == previous


@pytest.mark.parametrize("data", [b'{"entries":', b'{"entries":null}', b"\xff"])
def test_clock_fallback_cannot_authorize_an_unreadable_store(tmp_path, data):
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(data)
    events = []
    with patch.object(current_time, "_date_now_ms", return_value=NOW), pytest.raises(ValueError):
        _record(tmp_path, LIMIT + 1, _hit(), on_event=events.append)
    assert path.read_bytes() == data
    assert not events
