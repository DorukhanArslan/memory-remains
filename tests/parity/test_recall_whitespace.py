"""Claim, admission and rendering observations from OpenClaw v2026.12.4."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import (
    forget_memory_entries,
    record_short_term_recalls,
    run_short_term_promotion,
)
from memory_remains.consolidation.origins import MemoryEntryOrigin, MemoryEntryOriginLedger
from memory_remains.consolidation.promotion import _format_promoted_snippet_for_memory
from memory_remains.consolidation.recall import build_claim_hash, is_contaminated_dreaming_snippet
from memory_remains.consolidation.store import (
    read_canonical_recall_store,
    read_recall_store,
    recall_store_path,
)
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.index.sqlite_store import SQLiteMemoryStore

NOW = 1796428800000
NOTE = "memory/2026-12-04.md"
CORPUS = "memory/.dreams/session-corpus/2026-12-04.txt"


def hit(text, *, path=NOTE, line=1):
    return dict(path=path, source="memory", startLine=line, endLine=line, snippet=text, score=1)


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
@pytest.mark.parametrize(
    "path,text,normalized,claim,turn",
    [
        (NOTE, "User: review", "User: review", "648bf5132549", True),
        (NOTE, "\ufeffUser: review", "User: review", "648bf5132549", True),
        (NOTE, "\ufeff+\ufeffAssistant:\u2028review", "+ Assistant: review", "22349a36d71b", True),
        (NOTE, "\ufeff", "", "da39a3ee5e6b", False),
        (NOTE, "Review\ufeffdraft", "Review draft", "6a9bff251881", False),
        (NOTE, "Review\u0085draft", "Review\u0085draft", "00ca7e0e4fba", False),
        (NOTE, "Review\u00a0draft", "Review draft", "6a9bff251881", False),
        (NOTE, "Review\r\ndraft", "Review draft", "6a9bff251881", False),
        (NOTE, "Review\u2028draft", "Review draft", "6a9bff251881", False),
        (NOTE, "Review\u2029draft", "Review draft", "6a9bff251881", False),
        (NOTE, "\u0085Review draft\u0085", "\u0085Review draft\u0085", "735e9620f1d1", False),
        (NOTE, "Review\x1cdraft", "Review\x1cdraft", "b5d329b333ed", False),
        (NOTE, "\ufeff- note\ufeff", "- note", "bec5b3c4f77c", False),
        (NOTE, "- \u0085note\u0085", "- \u0085note\u0085", "da10132d922e", False),
        (CORPUS, "\ufeffUser: review", "User: review", "648bf5132549", True),
    ],
)
def test_record_and_reopen(tmp_path, signal, path, text, normalized, claim, turn):
    changed = record_short_term_recalls(
        config=MemoryConfig(tmp_path),
        query="review",
        results=[hit(text, path=path)],
        now_ms=NOW,
        timezone="UTC",
        signal_type=signal,
    )
    store = recall_store_path(tmp_path)
    raw = read_recall_store(store, NOW)["entries"]
    canonical = read_canonical_recall_store(store, NOW)["entries"]
    allowed = bool(normalized) and (not turn or (path == CORPUS and signal != "grounded"))
    assert changed == len(raw) == len(canonical) == int(allowed)
    assert raw == canonical
    if allowed:
        key = f"memory:{path}:1:1"
        if signal == "daily":
            key = f"memory:claim:{claim}"
        elif signal == "grounded":
            key += f":{claim}"
        assert raw[key]["snippet"] == normalized
        assert raw[key]["claimHash"] == claim
    assert build_claim_hash(text) == claim
    assert is_contaminated_dreaming_snippet(text) == turn
    rendered = normalized.removeprefix("- ").removeprefix("+ ") or "(no snippet captured)"
    assert _format_promoted_snippet_for_memory(text, 100) == rendered


@pytest.mark.parametrize("prefix", ["\u0085", "\x1c", "\x1d", "\x1e", "\x1f"])
def test_preserve_existing_transcript_guard_for_control_characters(tmp_path, prefix):
    text = prefix + "User: private turn"
    assert is_contaminated_dreaming_snippet(text)
    assert (
        record_short_term_recalls(
            config=MemoryConfig(tmp_path),
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 0
    )
    assert read_recall_store(recall_store_path(tmp_path), NOW)["entries"] == {}


@pytest.mark.parametrize(
    "separator,expected",
    [("\u0085", "\u0085"), ("\x1c", "\x1c"), ("\u2028", " "), ("\u2029", " "), ("\r", " ")],
)
def test_promotion_rehydrates_one_source_line(tmp_path, separator, expected):
    note = tmp_path / NOTE
    note.parent.mkdir()
    text = f"\ufeff- Review{separator}draft"
    note.write_bytes(f"Header\r\n{text}\r\nKeep this note.\r\n".encode())
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text, line=2)],
            now_ms=NOW,
        )
        == 1
    )
    store = SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8))
    run = run_short_term_promotion(
        config=config,
        store=store,
        now_ms=NOW,
        timezone="UTC",
        limit=1,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=1,
    )
    assert run.outcome.should_write
    content = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert f"- Review{expected}draft [" in content
    assert f"source={NOTE}:2-2]" in content
    assert "Keep this note." not in content


def test_daily_identity_matches_interactive_and_grounded_recalls(tmp_path):
    for signal, result in (
        ("daily", dict(hit("Review draft"), identitySnippet="Review\ufeffdraft")),
        ("grounded", hit("Review\u00a0draft")),
        ("recall", hit("Review draft")),
    ):
        assert (
            record_short_term_recalls(
                config=MemoryConfig(tmp_path),
                query="review",
                results=[result],
                now_ms=NOW,
                signal_type=signal,
            )
            == 1
        )
    entries = read_recall_store(recall_store_path(tmp_path), NOW)["entries"]
    assert list(entries) == ["memory:claim:6a9bff251881"]
    row = entries["memory:claim:6a9bff251881"]
    assert row["recallCount"] == row["groundedCount"] == row["dailyCount"] == 1


def test_legacy_key_keeps_its_own_lineage_until_forgotten(tmp_path: Path):
    legacy_key = "memory:claim:d8f94ee9730c"
    legacy = dict(
        hit("Review\ufeffdraft"),
        key=legacy_key,
        claimHash="d8f94ee9730c",
        dailyCount=1,
    )
    path = recall_store_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"entries": {legacy_key: legacy}}), encoding="utf-8")
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / "origins" / f"{agent}.sqlite")
    ledger.record("main", [MemoryEntryOrigin(legacy_key, "main", "old", None, "agent", NOW)])
    config = MemoryConfig(tmp_path)
    new = dict(hit("Review draft", line=2), sessionOrigin=dict(agentId="main", sessionId="new"))
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[new],
            now_ms=NOW,
            signal_type="daily",
            origins=ledger,
        )
        == 1
    )
    entries = read_recall_store(path, NOW)["entries"]
    assert entries[legacy_key] == legacy
    assert set(entries) == {legacy_key, "memory:claim:6a9bff251881"}
    assert [row.entry_key for row in ledger.list("main", session_ids=["old"])] == [legacy_key]
    forget_memory_entries(
        config=config,
        origins=ledger,
        agent_id="main",
        session_ids=["old"],
        now_ms=NOW,
    )
    replay = dict(new, sessionOrigin=dict(agentId="main", sessionId="old"))
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[replay],
            now_ms=NOW,
            signal_type="daily",
            origins=ledger,
        )
        == 0
    )
    assert read_recall_store(path, NOW)["entries"] == {
        "memory:claim:6a9bff251881": entries["memory:claim:6a9bff251881"]
    }
    assert [row.session_id for row in ledger.list("main")] == ["new"]
