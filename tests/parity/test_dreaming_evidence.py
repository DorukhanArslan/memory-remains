"""OpenClaw v2026.12.4 short-term path and Dreaming duplicate examples."""

from copy import deepcopy
import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation.light_phase import (
    LightDreamingOptions,
    dedupe_dreaming_entries,
    prepare_light_phase,
)
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import (
    is_short_term_memory_path,
    is_short_term_session_corpus_path,
    record_short_term_recalls,
)
from memory_remains.consolidation.store import (
    phase_signal_store_path,
    read_canonical_phase_signal_store,
    read_canonical_recall_store,
    recall_store_path,
)

NOW = 1_796_428_800_000
DAY = "2026-12-04"
NOTE = f"memory/{DAY}.md"
CORPUS = f"memory/.dreams/session-corpus/{DAY}"

DAILY_FILES = [
    NOTE, f"{DAY}.md", f"./{DAY}.md", f"{DAY}-staff.md",
    f"memory/nested/{DAY}-staff.md", f"other/memory/nested/{DAY}.md",
    f"{NOTE}/{DAY}.md", f"memory/{DAY}-staff.md.backup.md",
    f"{NOTE}/path/{DAY}-nested.md", rf".\memory\{DAY}.md",
    f"{CORPUS}.md/{DAY}.md", f"{CORPUS}.txt/{DAY}.md", f"{CORPUS}-extra.md",
]
SESSION_FILES = [
    f"{CORPUS}.md", f"{CORPUS}.txt", rf"memory\.dreams/session-corpus\{DAY}.txt",
    f"nested/{CORPUS}.txt",
]
INELIGIBLE = [
    f"notes/{DAY}.md", f"{NOTE}/other.md", f"{NOTE}.bak", f"{NOTE}.bak.md", f"{NOTE}.md",
    f"memory/{DAY}-staff.md.backup", f"memory/{DAY}-.md", f"memory/{DAY}.MD",
    NOTE + "\n", NOTE + "\r", NOTE + "\u2028", rf"memory\{DAY}.md/other.md",
    f"memory/dreaming/reports/{DAY}.md", f"memory/dreaming/{NOTE}",
    "２０２６-１２-０４.md", "memory/２０２６-１２-０４.md", "memory/٢٠٢٦-١٢-٠٤.md",
    f"{CORPUS}.md.bak", f"{CORPUS}.txt.bak", f"{CORPUS}.txt.md", f"{CORPUS}.md.md",
    f"{CORPUS}.md\n", f"{CORPUS}.txt\r", f"{CORPUS}.txt/other.md", f"{CORPUS}.md/other.md",
    f"{CORPUS}-extra.txt", "memory/.dreams/session-corpus/２０２６-１２-０４.txt",
    f"./{CORPUS}.txt.bak", "MEMORY.md", "USER.md",
]


def _hit(path, snippet, line=1):
    return {
        "source": "memory", "path": path, "snippet": snippet, "score": 1,
        "startLine": line, "endLine": line,
    }


@pytest.mark.parametrize("path,eligible,corpus", [
    *((path, True, False) for path in DAILY_FILES),
    *((path, True, True) for path in SESSION_FILES),
    *((path, False, False) for path in INELIGIBLE),
    (f"memory/dreaming/{CORPUS}.txt", False, True),
])
def test_only_complete_dated_paths_admit_recalls_and_only_corpus_files_admit_turns(
    tmp_path, path, eligible, corpus,
):
    ordinary, turn = "A retained review note.", "User: review tonight"
    count = record_short_term_recalls(
        config=MemoryConfig(tmp_path), query="review", now_ms=NOW, timezone="UTC",
        results=[_hit(path, ordinary), _hit(path, turn, 2)],
    )
    store = recall_store_path(tmp_path)
    expected = ([ordinary, turn] if corpus else [ordinary]) if eligible else []
    assert count == len(expected)
    assert is_short_term_memory_path(path) is eligible
    assert is_short_term_session_corpus_path(path) is corpus
    if expected:
        for rows in (json.loads(store.read_text()), read_canonical_recall_store(store, NOW)):
            assert [entry["snippet"] for entry in rows["entries"].values()] == expected
    else:
        assert not store.exists()


@pytest.mark.parametrize("signal", ["daily", "grounded", "recall"])
def test_mixed_batch_keeps_valid_evidence_and_blocks_grounded_turns(tmp_path, signal):
    count = record_short_term_recalls(
        config=MemoryConfig(tmp_path), query="review", now_ms=NOW, timezone="UTC",
        signal_type=signal, results=[
            _hit(NOTE + ".bak.md", "A copy of the note."),
            _hit(CORPUS + ".txt.bak", "Assistant: archived material"),
            _hit(NOTE, "A valid note."),
            _hit(CORPUS + ".txt", "Assistant: valid turn"),
        ],
    )
    rows = json.loads(recall_store_path(tmp_path).read_text())["entries"].values()
    expected = [NOTE] if signal == "grounded" else [NOTE, CORPUS + ".txt"]
    assert count == len(expected)
    assert [row["path"] for row in rows] == expected


def test_skipping_backup_paths_keeps_forgotten_owners_out_of_events(tmp_path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
    ledger.record_session_tombstones("main", ["gone"])
    events = []
    results = [
        {**_hit(CORPUS + ".txt.bak", "User: private"),
         "sessionOrigin": {"agentId": " MAIN ", "sessionId": "gone"}},
        {**_hit(NOTE + ".bak.md", "A copy."),
         "sessionOrigin": {"agentId": "main", "sessionId": "live"}},
    ]
    assert record_short_term_recalls(
        config=MemoryConfig(tmp_path), query="review", now_ms=NOW, timezone="UTC",
        results=results, origins=ledger, on_event=events.append,
    ) == 0
    assert not ledger.list("main") and not recall_store_path(tmp_path).exists()
    assert len(events) == 1 and events[0]["type"] == "memory.recall.skipped"
    assert [row["path"] for row in events[0]["results"]] == [NOTE + ".bak.md"]
    assert "private" not in json.dumps(events)


def _entry(line, text, path=NOTE):
    day = f"2026-12-0{line}"
    return {
        **_hit(path, text, line), "key": f"memory:{path}:{line}:{line}",
        "recallCount": line, "dailyCount": 0, "groundedCount": 0, "maxScore": 0.3 + line * 0.1,
        "totalScore": line * 0.4, "recallDays": [day], "conceptTags": [f"tag-{line}", "common"],
        "firstRecalledAt": day + "T00:00:00Z", "lastRecalledAt": day + "T01:00:00Z",
        "queryHashes": [str(line) * 12], "userQueryHashes": [str(line) * 12],
    }


@pytest.mark.parametrize("queries", [True, False])
def test_duplicates_share_evidence_without_overwriting_leader_metadata(queries):
    leader, latest, older = [_entry(i, "review draft") for i in (1, 3, 2)]
    if not queries:
        del leader["userQueryHashes"]
    entries = [leader, latest, older]
    original = deepcopy(entries)
    groups = dedupe_dreaming_entries(entries, 0.9)
    assert entries == original
    assert groups == [{
        **leader, "recallCount": 3, "totalScore": latest["totalScore"],
        "conceptTags": ["tag-1", "common", "tag-3", "tag-2"],
        "recallDays": ["2026-12-01", "2026-12-02", "2026-12-03"],
        "lastRecalledAt": latest["lastRecalledAt"], "sourceEntryKeys": [e["key"] for e in entries],
    }]


@pytest.mark.parametrize("first,second,threshold,merged", [
    ("review draft", "Review draft!", 0.9, True),
    ("review draft", "review", 0.5, True),
    ("review draft", "review", 0.51, False),
    ("!", "?", 0.9, False),
    ("🌏", "🌏", 0.9, True),
    ("\ufeff!", "! ", 0.9, True),
    ("!", "?", 0, True),
    ("review draft", "REVIEW DRAFT", 1, True),
    ("cafe\u0301", "Caf\u00e9", 1, True),
    ("\u6771\u4eac\u99c5", "\u6771\u4eac\u99c5", 1, True),
])
def test_duplicates_are_path_local_and_include_the_threshold(first, second, threshold, merged):
    entries = [_entry(1, first), _entry(2, second), _entry(3, first, "memory/2026-12-03.md")]
    groups = dedupe_dreaming_entries(entries, threshold)
    keys = [row["key"] for row in entries]
    assert [row["sourceEntryKeys"] for row in groups] == (
        [keys[:2], keys[2:]] if merged else [[key] for key in keys]
    )
    for group in groups:
        leader = next(entry for entry in entries if entry["key"] == group["key"])
        for field in ("queryHashes", "userQueryHashes", "maxScore"):
            assert group[field] == leader[field]


def test_light_keeps_both_narrative_sources_but_credits_one_leader(tmp_path):
    config = MemoryConfig(tmp_path)
    (tmp_path / "memory").mkdir()
    (tmp_path / NOTE).write_text("Review draft.\nReview draft!\nReview draft?\n")
    for i, text in enumerate(["Review draft.", "Review draft!"]):
        assert record_short_term_recalls(
            config=config, query=f"topic{i}", now_ms=NOW - i * 1000, timezone="UTC",
            results=[{**_hit(NOTE, text, i + 1), "score": 0.4 + i * 0.1}],
        ) == 1
    # A newer quarantined hit must never lead the group or contribute evidence.
    assert record_short_term_recalls(
        config=config, query="private", now_ms=NOW + 1, timezone="UTC",
        results=[{
            **_hit(NOTE, "Review draft?", 3),
            "provenance": {"originClass": "untrusted", "sessionKind": "interactive", "observedAt": NOW},
        }],
    ) == 1
    store = recall_store_path(tmp_path)
    original = store.read_bytes()
    first, second, blocked = read_canonical_recall_store(store, NOW)["entries"].values()
    assert blocked["provenance"]["originClass"] == "untrusted"
    selected, _, recorded = prepare_light_phase(
        config=config, now_ms=NOW, timezone="UTC", limit=8, lookback_days=7, options=LightDreamingOptions(),
    )
    assert len(selected) == recorded == 1
    assert selected[0]["sourceEntryKeys"] == [first["key"], second["key"]]
    for field in ("queryHashes", "userQueryHashes", "maxScore"):
        assert selected[0][field] == first[field]
    signals = read_canonical_phase_signal_store(phase_signal_store_path(tmp_path), NOW)["entries"]
    assert list(signals) == [first["key"]]
    assert signals[first["key"]]["lightHits"] == 1
    assert store.read_bytes() == original


def test_existing_turn_with_a_trailing_newline_in_the_corpus_path_stays_out_of_ranking(tmp_path):
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    turn = _entry(1, "User: keep private", CORPUS + ".txt\n")
    path.write_text(json.dumps({"entries": {turn["key"]: turn}}))
    original = path.read_bytes()
    assert not read_canonical_recall_store(path, NOW, for_publication=True)["entries"]
    assert path.read_bytes() == original
