"""Bound Dreaming tokenization independently for grouping and recent diary coverage."""

from collections import Counter
from copy import deepcopy
from unittest.mock import patch

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import light_phase as light
from memory_remains.consolidation.dream_narrative import append_narrative_entry
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.store import (
    phase_signal_store_path,
    read_canonical_phase_signal_store,
    recall_store_path,
)

NOW = 1_775_383_200_000
NOTE = "memory/2026-04-05.md"


def _entry(index, snippet, path="memory/a.md"):
    return {
        "key": str(index),
        "snippet": snippet,
        "path": path,
        "recallCount": 1,
        "totalScore": 0.8,
        "maxScore": 0.8,
        "recallDays": ["2026-04-05"],
        "lastRecalledAt": "2026-04-05T09:00:00.000Z",
        "queryHashes": [f"q{index}"],
        "conceptTags": [],
    }


def test_grouping_prepares_each_input_once_including_tokenless_snippets():
    shared = "Rotate the staging access keys every quarter and record the rotation date."
    entries = [
        _entry(1, shared),
        _entry(2, shared, "memory/b.md"),
        _entry(3, shared + " Also"),
        _entry(4, "Completely unrelated gardening schedule for spring."),
        _entry(5, "!!!"),
        _entry(6, "???"),
    ]
    before = deepcopy(entries)
    with patch.object(light, "tokenize", wraps=light.tokenize) as tokenize:
        groups = light.dedupe_dreaming_entries(entries, 0.88)

    assert entries == before
    assert [g["sourceEntryKeys"] for g in groups] == [["1", "3"], ["2"], ["4"], ["5"], ["6"]]
    # The native budget includes two extra lowercase calls for empty token sets.
    # Here we count the tokenizer itself, excluding the literal fallback.
    assert Counter(call.args[0] for call in tokenize.call_args_list) <= Counter(
        entry["snippet"] for entry in entries
    )


def test_grouping_skips_tokenization_for_paths_without_competitors():
    entries = [_entry(i, "Shared text", f"memory/note-{i}.md") for i in range(12)]
    with patch.object(light, "tokenize", wraps=light.tokenize) as tokenize:
        groups = light.dedupe_dreaming_entries(entries, 0)
    assert groups == [{**entry, "sourceEntryKeys": [entry["key"]]} for entry in entries]
    tokenize.assert_not_called()


@pytest.mark.parametrize(
    ("first", "second", "both", "threshold"),
    [
        ("oak birch", "oak pine", "oak pine birch", 0.5),
        ("\u6771\u4eac", "\u4eac\u99c5", "\u6771\u4eac\u99c5", 0.6),
        ("\ufeff!!!", "???", "!!! ", 1),
        ("Caf\u00e9", "Tea", "cafe\u0301", 1),
    ],
)
def test_grouping_uses_the_first_matching_leader_and_preserves_metadata(
    first, second, both, threshold
):
    leader = _entry(1, first)
    distant = _entry(2, both, "memory/b.md")
    sibling = _entry(3, second)
    latest = {
        **_entry(4, both),
        "lastRecalledAt": "2026-04-06T09:00:00.000Z",
        "recallDays": ["2026-04-06"],
        "conceptTags": ["topic"],
        "recallCount": 3,
        "maxScore": 1,
        "totalScore": 2,
    }
    entries = [leader, distant, sibling, latest]
    before = deepcopy(entries)
    groups = light.dedupe_dreaming_entries(entries, threshold)
    assert groups == [
        {
            **leader,
            "sourceEntryKeys": ["1", "4"],
            "lastRecalledAt": latest["lastRecalledAt"],
            "recallDays": ["2026-04-05", "2026-04-06"],
            "conceptTags": ["topic"],
            "recallCount": 3,
            "totalScore": 2,
        },
        {**distant, "sourceEntryKeys": ["2"]},
        {**sibling, "sourceEntryKeys": ["3"]},
    ]
    groups[0]["queryHashes"].append("new")
    assert entries == before


@pytest.mark.parametrize("page_count", [0, 1, 5])
def test_light_prepares_candidates_and_recent_diary_once_and_stages_in_order(tmp_path, page_count):
    covered = "Queue hydration changed after plugin reload."
    near = "queue hydration changed after the plugin reload"
    fresh = "Gardening schedule for spring planting."
    items = [covered, near, fresh]
    config = MemoryConfig(tmp_path)
    (tmp_path / "memory").mkdir()
    (tmp_path / NOTE).write_text("\n".join(items))
    for line, snippet in enumerate(items, 1):
        hit = {
            "path": NOTE,
            "score": 0.8,
            "source": "memory",
            "snippet": snippet,
            "startLine": line,
            "endLine": line,
        }
        count = record_short_term_recalls(
            config=config, query=f"topic {line}", results=[hit], now_ms=NOW - line, timezone="UTC"
        )
        assert count == 1
    original = recall_store_path(tmp_path).read_bytes()
    pages = [
        fresh,
        "Today: queue hydration changed after plugin reload, again.",
        "Three distant voices.",
        "An open window.",
        "Walking home.",
    ]
    if page_count == 1:
        pages = [pages[1]]
    elif not page_count:
        pages = []
    for page in pages:
        append_narrative_entry(workspace=tmp_path, narrative=page, now_ms=NOW, timezone="UTC")

    # Isolate the coverage pass while still running real grouping, publication and staging.
    dedupe = light.dedupe_dreaming_entries
    recent = []
    with patch.object(light, "tokenize", wraps=light.tokenize) as tokenize:

        def group(entries, threshold):
            groups = dedupe(entries, threshold)
            tokenize.reset_mock()
            return groups

        with patch.object(light, "dedupe_dreaming_entries", group):
            selected, _, recorded = light.prepare_light_phase(
                config=config,
                now_ms=NOW,
                timezone="UTC",
                limit=3,
                lookback_days=7,
                options=light.LightDreamingOptions(dedupe_similarity=1),
                recent_diary=recent,
            )

    assert recent == pages[-4:][::-1]
    expected = [fresh, covered, near] if recent else items
    assert [row["snippet"] for row in selected] == expected
    assert recorded == len(items)
    signals = read_canonical_phase_signal_store(phase_signal_store_path(tmp_path), NOW)["entries"]
    assert set(signals) == {row["key"] for row in selected}
    assert all(row["lightHits"] == 1 for row in signals.values())
    assert recall_store_path(tmp_path).read_bytes() == original
    budget = items + recent if recent else []
    assert Counter(call.args[0] for call in tokenize.call_args_list) <= Counter(budget)
