"""Pinned short-term-promotion-utils.ts input rules across recording, read and repair."""
import json

import pytest

from memory_remains.bootstrap._js import utf16_len
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.dreaming_repair import repair_workspace_recall
from memory_remains.consolidation.recall import (
    is_contaminated_dreaming_snippet,
    normalize_iso_day,
    record_short_term_recalls,
)
from memory_remains.consolidation.store import read_canonical_recall_store, recall_store_path

NOW = 1775304000000
TODAY = "2026-04-04"
EARLIER = "2026-03-15"
SOURCE = "memory/2026-04-04.md"
FIELDS = " garden confidence: 1 evidence: memory/notes.md status: staged recalls: 1"


def _hit(text):
    return {"path": SOURCE, "source": "memory", "snippet": text, "score": 1, "startLine": 1, "endLine": 1}


def _workspace(root, text):
    source = root / SOURCE
    source.parent.mkdir()
    source.write_text(text, encoding="utf-8")
    return source


def _save(root, entries):
    path = recall_store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")
    return path


def _narrative(marker, end, astral):
    width = end - len(marker) - 1
    prefix = ("🌱" * (width // 2) + "x" * (width % 2)) if astral else "x" * width
    lead = prefix + " " + marker
    assert utf16_len(lead) == end
    return "@@ -4,8 + [ ( > - " + lead + FIELDS


@pytest.mark.parametrize("marker", ["Candidate:", "REFLECTION:", "Reflections:", "### Reflection"])
@pytest.mark.parametrize("end", [199, 200, 201])
@pytest.mark.parametrize("astral", [False, True])
def test_narrative_uses_200_utf16_units_after_diff_and_markdown(marker, end, astral):
    assert is_contaminated_dreaming_snippet(_narrative(marker, end, astral)) is (end <= 200)


@pytest.mark.parametrize("signal", ["recall", "grounded", "daily"])
@pytest.mark.parametrize("end", [200, 201])
def test_observations_survive_reopening_outside_the_narrative_window(tmp_path, signal, end):
    text = _narrative("Candidate:", end, True)
    source = _workspace(tmp_path, text)
    changed = record_short_term_recalls(
        config=MemoryConfig(tmp_path), query="garden", results=[_hit(text)], signal_type=signal, now_ms=NOW,
    )
    entries = read_canonical_recall_store(recall_store_path(tmp_path), NOW)["entries"]
    assert source.read_bytes() == text.encode()
    assert changed == len(entries) == int(end > 200)
    if end > 200:
        (row,) = entries.values()
        assert row["snippet"] == text and row[signal + "Count"] == 1


@pytest.mark.parametrize("marker", ["Candidate:", "Reflections:", "### Reflection"])
def test_repair_retains_the_existing_claim_past_the_scan_limit(tmp_path, marker):
    text = "🌱" * 100 + " " + marker + FIELDS
    source = _workspace(tmp_path, text)
    path = _save(tmp_path, {
        "live": {**_hit(text), "recallCount": 3, "recallDays": [EARLIER]},
        "staged": _hit(marker + FIELDS),
        "other": {**_hit("Ordinary instructions."), "recallDays": [TODAY]},
    })
    repair_workspace_recall(tmp_path, NOW)
    rows = json.loads(path.read_bytes())["entries"]
    assert set(rows) == {"live", "other"}
    assert rows["live"]["snippet"] == text
    assert rows["live"]["recallCount"] == 3 and rows["live"]["recallDays"] == [EARLIER]
    assert source.read_bytes() == text.encode()
    before = path.read_bytes()
    assert not repair_workspace_recall(tmp_path, NOW).changed
    assert path.read_bytes() == before


@pytest.mark.parametrize(("value", "expected"), [
    ("\ufeff" + EARLIER, EARLIER),
    ("\u3000\ufeff" + EARLIER + "T04:20:00Z", EARLIER),
    ("\u0085" + EARLIER, None),
    ("\x1c" + EARLIER, None),
    ("２０２６-０３-１５", None),
    ("2026-٠٣-15", None),
    ("2026-03-१5", None),
    (" 2026-99-00 trailing notes", "2026-99-00"),
    ("2026-3-15", None),
    (1, None),
    (None, None),
])
def test_day_reads_an_ascii_prefix_after_ecmascript_whitespace(value, expected):
    assert normalize_iso_day(value) == expected


@pytest.mark.parametrize("signal", ["recall", "grounded", "daily"])
@pytest.mark.parametrize(("value", "expected"), [
    ("\ufeff" + EARLIER, EARLIER),
    ("\u0085" + EARLIER, TODAY),
    ("２０２６-０３-１５", TODAY),
])
def test_day_deduplication_survives_reopening(tmp_path, signal, value, expected):
    text = "Water the garden on Friday."
    source = _workspace(tmp_path, text)
    path = recall_store_path(tmp_path)
    for bucket in (value, expected):
        hit = _hit(text)
        outer = bucket
        if signal == "grounded":
            hit["dayBucket"] = bucket
            outer = "2025-12-01"
        record_short_term_recalls(
            config=MemoryConfig(tmp_path), query="garden", results=[hit], now_ms=NOW, timezone="UTC",
            signal_type=signal, day_bucket=outer, dedupe_by_query_per_day=True,
        )
        (stored,) = json.loads(path.read_bytes())["entries"].values()
        (reopened,) = read_canonical_recall_store(path, NOW)["entries"].values()
        for row in (stored, reopened):
            assert row["recallDays"] == [expected] and row[signal + "Count"] == 1
    assert source.read_bytes() == text.encode()


@pytest.mark.parametrize(("stamp", "expected"), [
    ("\ufeff" + EARLIER + "T12:00:00Z", EARLIER),
    ("２０２６-０３-１５", TODAY),
    ("\x1f" + EARLIER, TODAY),
])
def test_repair_uses_the_same_day_rule_for_missing_history(tmp_path, stamp, expected):
    _workspace(tmp_path, "Garden log")
    path = _save(tmp_path, {"live": {**_hit("Garden log"), "lastRecalledAt": stamp, "recallDays": []}})
    assert repair_workspace_recall(tmp_path, NOW).changed
    assert json.loads(path.read_bytes())["entries"]["live"]["recallDays"] == [expected]
    before = path.read_bytes()
    assert not repair_workspace_recall(tmp_path, NOW).changed
    assert path.read_bytes() == before
