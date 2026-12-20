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


MARKDOWN_TURNS = (
    "1. User:",
    "1) Assistant:",
    "> User:",
    "## Assistant:",
    "\ufeff2. Assistant:",
    "  1. - User:",
    "**User:**",
    "**_User:_**",
    "_**Assistant**:_",
    "> 1. **_Assistant_:**",
    "1) **_User_:**",
    "- ~~**User:**~~",
    "## __*Assistant:*__",
    "> 1. ***User:***",
    "## **Assistant:**",
)
LOGICAL_BREAKS = ("\v", "\f", "\r", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")


@pytest.mark.parametrize("separator", [*LOGICAL_BREAKS, "\r\n", "\n"])
@pytest.mark.parametrize("role", ["User:", "Assistant:", *MARKDOWN_TURNS])
@pytest.mark.parametrize("prefix", ["", "\ufeff"])
def test_rehydration_stops_before_an_appended_transcript(tmp_path, separator, role, prefix):
    text = "- Safe independent project note"
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_text(text + "\n", encoding="utf-8")
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    path = recall_store_path(tmp_path)
    before = path.read_bytes()
    modified = f"{text}{separator}{prefix}{role} confidential example\n".encode()
    note.write_bytes(modified)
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
    memory = tmp_path / "MEMORY.md"
    assert note.read_bytes() == modified
    assert "confidential" not in repr(run)
    if separator in ("\r\n", "\n"):
        assert run.outcome.should_write
        content = memory.read_text(encoding="utf-8")
        assert text in content and f"source={NOTE}:1-1]" in content
        assert "confidential" not in content
    else:
        assert not run.outcome.should_write
        assert not memory.exists()
        assert path.read_bytes() == before


@pytest.mark.parametrize("separator", [*LOGICAL_BREAKS, "\n", "\r\n", " "])
def test_raw_turn_rejected_before_flattening(tmp_path, separator):
    text = f"Project update{separator}\ufeff+ Assistant: confidential example"
    config = MemoryConfig(tmp_path)
    for signal in ("daily", "grounded", "recall"):
        assert (
            record_short_term_recalls(
                config=config,
                query="review",
                results=[hit(text)],
                now_ms=NOW,
                signal_type=signal,
            )
            == 0
        )
    assert read_recall_store(recall_store_path(tmp_path), NOW)["entries"] == {}


@pytest.mark.parametrize("role", ["- User:", *MARKDOWN_TURNS])
def test_embedded_turn_never_reaches_a_consolidation_model(tmp_path, role):
    from memory_remains.consolidation import DeepConsolidation, LlmConsolidationOptions

    requests = []

    def model(request):
        requests.append(request)
        return "{}"

    text = "Safe independent project note"
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_text(text, encoding="utf-8")
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    note.write_text(f"{text}\u2028\ufeff{role} confidential example", encoding="utf-8")
    run = run_short_term_promotion(
        config=config,
        store=SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8)),
        now_ms=NOW,
        timezone="UTC",
        limit=1,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=1,
        consolidation=DeepConsolidation(model=model, options=LlmConsolidationOptions(enabled=True)),
    )
    assert requests == []
    assert not run.outcome.should_write
    assert not (tmp_path / "MEMORY.md").exists()


def test_unrelated_promotion_preserves_quarantined_legacy_turn(tmp_path):
    note = tmp_path / NOTE
    note.parent.mkdir()
    text = "Safe ordinary note."
    legacy = "Legacy project note \ufeffUser: unrelated turn"
    note.write_text(f"{text}\n{legacy}\n", encoding="utf-8")
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    path = recall_store_path(tmp_path)
    payload = json.loads(path.read_bytes())
    old_key = f"memory:{NOTE}:2:2"
    old_row = dict(
        hit(legacy, line=2),
        key=old_key,
        recallCount=1,
        claimHash="old-claim",
        extension="keep",
    )
    payload["entries"][old_key] = old_row
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert old_key not in read_canonical_recall_store(path, NOW)["entries"]
    run = run_short_term_promotion(
        config=config,
        store=SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8)),
        now_ms=NOW,
        timezone="UTC",
        limit=2,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=1,
    )
    assert run.outcome.should_write
    assert "unrelated turn" not in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert read_recall_store(path, NOW)["entries"][old_key] == old_row
    assert old_key not in read_canonical_recall_store(path, NOW)["entries"]


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize("separator", [*LOGICAL_BREAKS, "\n", "\r\n", " "])
@pytest.mark.parametrize("role", ["\ufeffUser:", *MARKDOWN_TURNS])
def test_daily_ingestion_checks_turns_before_joining_chunk_lines(
    tmp_path, separator, historical, role
):
    from memory_remains.consolidation.daily_ingestion import (
        ingest_daily_memory_signals,
        seed_historical_daily_memory_signals,
    )

    note = tmp_path / NOTE
    note.parent.mkdir()
    first = "Safe independent project note."
    last = "Preserve this unaffected neighboring fact."
    label = "\ufeff" + role if separator == " " else role
    source = f"- {first}{separator}{label} confidential example\r\n\r\n- {last}\r\n"
    note.write_bytes(source.encode())
    config = MemoryConfig(tmp_path)
    for _ in range(2):
        if historical:
            result = seed_historical_daily_memory_signals(
                config=config,
                file_paths=[str(note)],
                limit=10,
                now_ms=NOW,
                timezone="UTC",
            )
            assert result.imported_signal_count == (2 if separator in ("\n", "\r\n") else 1)
        else:
            result = ingest_daily_memory_signals(
                config=config,
                lookback_days=7,
                limit=10,
                now_ms=NOW,
                timezone="UTC",
            )
        assert "confidential" not in repr(result)
        rows = read_recall_store(recall_store_path(tmp_path), NOW)["entries"].values()
        expected = {first: 1, last: 4} if separator in ("\n", "\r\n") else {last: 3}
        assert {row["snippet"]: row["startLine"] for row in rows} == expected
        assert all(row["dailyCount"] == 1 for row in rows)
        assert note.read_bytes() == source.encode()


@pytest.mark.parametrize(
    "role",
    [
        "> > 2. - **Assistant**:",
        "## 4) *user:*",
        "- [x] __User__:",
        "> ### ~~Assistant:~~",
        "7. 2) - [ ] _User_:",
        "1.\t2)\u00a0>***Assistant:***",
        "3. * **USER**:",
        "1. " * 2048 + "assistant:",
        r"> 3\. \*\*_User_\*\*\:",
        "1) [x] __**Assistant** __ :",
        r"- \> __*User*\_:__",
        "~~**" * 2048 + "Assistant" + "**~~" * 2048 + ":",
    ],
    ids=[
        "quoted",
        "heading",
        "task",
        "struck",
        "nested-task",
        "spaced",
        "case",
        "deep",
        "escaped-list",
        "spaced-task",
        "escaped-prefix",
        "deep-mixed",
    ],
)
def test_nested_markdown_turns_remain_ineligible_except_for_session_corpus_recall(tmp_path, role):
    text = f"Earlier evidence\u2028{role} confidential example"
    assert is_contaminated_dreaming_snippet(text)
    assert not is_contaminated_dreaming_snippet(text, allow_transcript_turn_snippet=True)
    config = MemoryConfig(tmp_path)
    for path, signal, expected in (
        (NOTE, "recall", 0),
        (CORPUS, "grounded", 0),
        (CORPUS, "recall", 1),
    ):
        assert (
            record_short_term_recalls(
                config=config,
                query="review",
                results=[hit(text, path=path)],
                now_ms=NOW,
                signal_type=signal,
            )
            == expected
        )


@pytest.mark.parametrize(
    "line",
    [
        "1. User preferences: dark mode.",
        "1) Assistant budget: twelve tokens.",
        "> Ask the User: use the form.",
        "## Assistant handbook",
        "**Users:** form a project group.",
        "- [x] Confirm Assistant: project scope.",
        "`User:` is a label in the guide.",
        "**User** interface guidelines.",
        "> 1. **_User accounts:_** check permissions.",
        "- ~~**Assistant preferences:**~~ skip feedback.",
        "## **_Ask the Assistant:_** send help.",
        "1. **_Assistant_** should review this.",
    ],
)
def test_ordinary_markdown_keeps_non_role_text(tmp_path, line):
    text = "Project notes\u2028" + line
    assert not is_contaminated_dreaming_snippet(text)
    assert (
        record_short_term_recalls(
            config=MemoryConfig(tmp_path),
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    (row,) = read_recall_store(recall_store_path(tmp_path), NOW)["entries"].values()
    assert row["snippet"] == "Project notes " + line


@pytest.mark.parametrize("separator", LOGICAL_BREAKS)
@pytest.mark.parametrize("position", ["before", "after"])
def test_rehydration_cannot_expand_onto_an_unclaimed_logical_line(tmp_path, separator, position):
    """A source edit can add a logical line with no recognized role label."""
    text = "Safe independent project note"
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_text(text + "\n", encoding="utf-8")
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    recall = recall_store_path(tmp_path)
    before = recall.read_bytes()
    lines = [text, "Speaker 7 shared a confidential example"]
    if position == "before":
        lines.reverse()
    modified = (separator.join(lines) + "\r\n").encode()
    note.write_bytes(modified)
    run = run_short_term_promotion(
        config=config,
        store=SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8)),
        now_ms=NOW,
        timezone="UTC",
        limit=1,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=1,
    )
    assert not run.outcome.should_write
    assert "confidential" not in repr(run)
    assert not (tmp_path / "MEMORY.md").exists()
    assert recall.read_bytes() == before
    assert note.read_bytes() == modified


@pytest.mark.parametrize("separator", LOGICAL_BREAKS)
@pytest.mark.parametrize("marker", ["- ", "1. "])
def test_rehydration_keeps_a_complete_claim_with_a_daily_list_marker(tmp_path, separator, marker):
    text = f"Review{separator}the updated project plan"
    note = tmp_path / NOTE
    note.parent.mkdir()
    note.write_bytes((marker + text + "\r\n").encode())
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    assert (
        record_short_term_recalls(
            config=config,
            query="review",
            results=[hit(text)],
            now_ms=NOW,
        )
        == 1
    )
    run = run_short_term_promotion(
        config=config,
        store=SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8)),
        now_ms=NOW,
        timezone="UTC",
        limit=1,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=1,
    )
    assert run.outcome.should_write
    content = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert "the updated project plan" in content
    assert f"source={NOTE}:1-1]" in content
