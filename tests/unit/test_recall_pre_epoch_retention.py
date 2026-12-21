"""Signed timestamps at the short-term recall retention boundary."""

import json

import pytest

from memory_remains.consolidation.dreaming_repair import repair_workspace_recall
from memory_remains.consolidation.store import (
    SHORT_TERM_RECALL_MAX_ENTRIES,
    _store_timestamp_ms,
    read_canonical_recall_store,
    recall_store_path,
)

NOW = 1_775_210_460_000
FRESH = "2026-04-03T10:01:00.000Z"
BEFORE_EPOCH = "1969-12-31T23:59:59.999Z"


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        (None, float("-inf")),
        ("invalid", float("-inf")),
        ("1969-12-31T23:59:59.998Z", -2),
        (BEFORE_EPOCH, -1),
        ("1970-01-01T00:59:59.999+01:00", -1),
        ("1970-01-01T00:00:00.000Z", 0),
        ("1970-01-01T00:00:00.001Z", 1),
    ],
)
def test_only_invalid_retention_dates_sort_as_missing(stamp, expected):
    assert _store_timestamp_ms(stamp) == expected


@pytest.mark.parametrize("field", ["lastRecalledAt", "promotedAt"])
@pytest.mark.parametrize("older", ["invalid", "1969-01-01T00:00:00.000Z"])
def test_managed_repair_retains_the_newer_historical_observation(tmp_path, field, older):
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True)
    daily = "memory/2026-04-03.md"
    rows = {}

    def add(key, timestamp, count):
        line = len(rows) + 1
        row = {
            "key": key, "source": "memory", "path": daily, "startLine": line, "endLine": line,
            "snippet": f"Track this observation {key}.", "recallDays": ["2026-04-03"],
            "lastRecalledAt": FRESH, "recallCount": count, "totalScore": 1, "maxScore": 1,
        }
        row[field] = timestamp
        rows[key] = row

    for index in range(SHORT_TERM_RECALL_MAX_ENTRIES - 1):
        add(f"current-{index}", FRESH, 3)
    # Last recall outranks signal count. Promotion time breaks a tie before key order.
    add("a-older", older, 2 if field == "lastRecalledAt" else 1)
    add("z-newer", BEFORE_EPOCH, 1)
    (tmp_path / daily).write_text("".join(row["snippet"] + "\n" for row in rows.values()), encoding="utf-8")
    path.write_text(json.dumps({"version": 1, "entries": rows}), encoding="utf-8")
    original = path.read_bytes()

    ranked = read_canonical_recall_store(path, NOW)
    assert path.read_bytes() == original
    result = repair_workspace_recall(tmp_path, NOW)
    repaired = path.read_bytes()
    persisted = json.loads(repaired)["entries"]

    assert result.removed_overflow_entries == 1
    assert result.removed_dangling_entries == result.removed_invalid_entries == 0
    assert persisted.keys() == ranked["entries"].keys() == rows.keys() - {"a-older"}
    assert persisted["z-newer"][field] == BEFORE_EPOCH
    assert not repair_workspace_recall(tmp_path, NOW + 1).changed
    assert path.read_bytes() == repaired
