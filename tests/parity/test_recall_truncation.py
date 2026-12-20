"""Restore complete, verified claims across logical breaks and UTF-16 snippet limits."""

from __future__ import annotations

import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import (
    ingest_daily_memory_signals,
    record_short_term_recalls,
    run_short_term_promotion,
    seed_historical_daily_memory_signals,
)
from memory_remains.consolidation.recall import build_claim_hash
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.index.sqlite_store import SQLiteMemoryStore

NOW = 1796428800000
NOTE = "memory/2026-12-04.md"
PATHS = ("daily", "history", "recall", "grounded")


def record(config, route, text):
    note = config.workspace_dir / NOTE
    note.parent.mkdir(exist_ok=True)
    note.write_bytes((text + "\r\n").encode())
    if route == "daily":
        ingest_daily_memory_signals(
            config=config,
            lookback_days=7,
            limit=10,
            now_ms=NOW,
            timezone="UTC",
        )
    elif route == "history":
        seed_historical_daily_memory_signals(
            config=config,
            file_paths=[str(note)],
            limit=10,
            now_ms=NOW,
            timezone="UTC",
        )
    else:
        record_short_term_recalls(
            config=config,
            query="review",
            now_ms=NOW,
            signal_type=route,
            results=[
                dict(path=NOTE, source="memory", startLine=1, endLine=1, snippet=text, score=1)
            ],
        )
    return read_recall_store(recall_store_path(config.workspace_dir), NOW)["entries"]


def promote(config, *, candidates=None):
    return run_short_term_promotion(
        config=config,
        store=SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=8)),
        now_ms=NOW,
        timezone="UTC",
        limit=1,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=0,
        max_promoted_snippet_tokens=0,
        candidates=candidates,
    )


def cap(route):
    return 280 if route in ("daily", "history") else 800


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("separator", ["\u2028", "\x85", "\r", "\x1c"])
@pytest.mark.parametrize("tail", ["", "z", "zz", "🌏 verified tail", "  final detail"])
def test_original_text_survives_the_utf16_limit(tmp_path, route, separator, tail):
    prefix = "Review" + separator + "x" * (cap(route) - 8)
    assert len(prefix) == cap(route) - 1
    text = prefix + tail
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    clean_prefix = prefix.replace("\u2028", " ").replace("\r", " ")
    assert row["snippet"] == clean_prefix + ("z" if tail.startswith("z") else "")
    claim = row["snippet"] if route in ("daily", "history") else text
    assert row["claimHash"] == build_claim_hash(claim)
    assert promote(config).outcome.should_write
    memory = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert clean_prefix + tail.replace("  ", " ") + " [" in memory
    assert f"source={NOTE}:1-1]" in memory
    assert "�" not in memory
    assert (tmp_path / NOTE).read_bytes() == (text + "\r\n").encode()


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("marker", ["", "- ", "1. "])
def test_existing_logical_break_after_the_limit_is_verifiable(tmp_path, route, marker):
    text = marker + "Project " + "x" * cap(route) + "\u2028final independent detail."
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    assert "final independent" not in row["snippet"]
    assert promote(config).outcome.should_write
    memory = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert "final independent detail." in memory and f"source={NOTE}:1-1]" in memory


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("original_break", [" ", "\u2028"])
@pytest.mark.parametrize("speaker", ["**_Assistant:_**", "Speaker 12", ""])
@pytest.mark.parametrize("tail", ["z", "🌏 verified tail"])
def test_an_unseen_continuation_is_never_validated_by_a_matching_prefix(
    tmp_path, route, original_break, speaker, tail
):
    text = "Review" + original_break + "x" * (cap(route) - 8) + tail
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    path = recall_store_path(tmp_path)
    before = path.read_bytes()
    updated = f"{text}\u2028{speaker} confidential addition\r\n".encode()
    (tmp_path / NOTE).write_bytes(updated)
    result = promote(config)
    assert not result.outcome.should_write
    assert "confidential" not in repr(result)
    assert not (tmp_path / "MEMORY.md").exists()
    assert path.read_bytes() == before
    assert (tmp_path / NOTE).read_bytes() == updated


@pytest.mark.parametrize("route", PATHS)
def test_role_after_the_limit_is_filtered_during_admission(tmp_path, route):
    text = "Review " + "x" * cap(route) + "\u2028> 1. **_User:_** confidential addition"
    assert record(MemoryConfig(tmp_path), route, text) == {}


@pytest.mark.parametrize("route", ["daily", "history"])
def test_unverifiable_daily_prefix_waits_for_a_fresh_record(tmp_path, route):
    text = "Review\u2028" + "x" * cap(route) + " verified tail"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    path = recall_store_path(tmp_path)
    payload = json.loads(path.read_bytes())
    payload["entries"][row["key"]].pop("dailySourceHash", None)
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    assert not promote(config).outcome.should_write
    assert not (tmp_path / "MEMORY.md").exists()
    assert path.read_bytes() == before
    # A real import reads the complete source again, including the missing tail.
    refreshed = record(config, "history", text)
    assert list(refreshed) == [row["key"]]
    assert promote(config).outcome.should_write
    assert "verified tail" in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("route", ["recall", "grounded"])
@pytest.mark.parametrize("marker", ["- ", "1. "])
def test_an_interactive_hit_can_omit_the_daily_bullet(tmp_path, route, marker):
    text = "Review\u2028" + "x" * cap(route) + " complete project plan"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    record(config, route, text)
    (tmp_path / NOTE).write_bytes((marker + text + "\r\n").encode())
    assert promote(config).outcome.should_write
    assert "complete project plan" in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("route", ["recall", "grounded"])
def test_a_host_ranking_cannot_supply_a_missing_stored_claim(tmp_path, route):
    from memory_remains.consolidation import rank_short_term_promotion_candidates

    text = "Review\u2028" + "x" * cap(route) + " missing verification"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    candidates = rank_short_term_promotion_candidates(
        limit=1,
        config=config,
        now_ms=NOW,
        min_score=0,
        min_recall_count=1,
        min_unique_queries=0,
    )
    assert candidates[0].claim_hash == build_claim_hash(text)
    path = recall_store_path(tmp_path)
    payload = json.loads(path.read_bytes())
    del payload["entries"][row["key"]]["claimHash"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    assert not promote(config, candidates=candidates).outcome.should_write
    assert not (tmp_path / "MEMORY.md").exists()
    assert path.read_bytes() == before


@pytest.mark.parametrize("change_first", [False, True])
def test_equal_daily_prefixes_do_not_share_their_unseen_tail(tmp_path, change_first):
    prefix = "Review\u2028" + "x" * cap("daily")
    first, other = prefix + " first note", prefix + " independent note"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, "daily", first).values()
    second = tmp_path / "memory/2026-12-03.md"
    second.write_bytes((other + "\r\n").encode())
    seed_historical_daily_memory_signals(
        config=config,
        file_paths=[str(second)],
        limit=10,
        now_ms=NOW,
        timezone="UTC",
    )
    path = recall_store_path(tmp_path)
    (merged,) = read_recall_store(path, NOW)["entries"].values()
    assert (merged["key"], merged["path"]) == (row["key"], NOTE)
    before = path.read_bytes()
    if change_first:
        (tmp_path / NOTE).write_bytes(second.read_bytes())
    result = promote(config)
    if change_first:
        assert not result.outcome.should_write
        assert path.read_bytes() == before
        assert not (tmp_path / "MEMORY.md").exists()
    else:
        assert result.outcome.should_write
        memory = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
        assert "first note" in memory and "independent note" not in memory


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("separator", ["\u2028", "\r", " "])
@pytest.mark.parametrize("change", ["replace", "append", "speaker", "trailing-break"])
def test_losing_a_logical_break_cannot_authorize_a_new_tail(tmp_path, route, separator, change):
    prefix = "Project plan" + separator + "x" * (cap(route) - 14)
    text = prefix + "🌏 original tail"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    assert "original tail" not in row["snippet"]
    clean = text.replace(separator, " ")
    modified = {
        "replace": clean.replace("original tail", "confidential replacement"),
        "append": clean + " confidential addition",
        "speaker": clean + " User: confidential addition",
        "trailing-break": clean + " confidential addition\u2028",
    }[change]
    path = recall_store_path(tmp_path)
    before = path.read_bytes()
    source = (modified + "\r\n").encode()
    (tmp_path / NOTE).write_bytes(source)
    result = promote(config)
    assert not result.outcome.should_write
    assert "confidential" not in repr(result)
    assert not (tmp_path / "MEMORY.md").exists()
    assert path.read_bytes() == before
    assert (tmp_path / NOTE).read_bytes() == source


@pytest.mark.parametrize("route", ["daily", "history"])
@pytest.mark.parametrize("marker", ["", "- ", "1. "])
@pytest.mark.parametrize("separator", ["\u2028", " "])
@pytest.mark.parametrize("alter", [False, True])
def test_capped_claims_under_headings_verify_the_actual_source_line(
    tmp_path, route, marker, separator, alter
):
    body = "Project plan" + separator + "x" * cap(route) + " verified tail"
    text = "## Weekly Progress\r\n" + marker + body
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    assert row["snippet"].startswith("Weekly Progress: Project plan ")
    assert "verified tail" not in row["snippet"]
    assert row["startLine"] == row["endLine"] == 2
    path = recall_store_path(tmp_path)
    before = path.read_bytes()
    if alter:
        updated = text.replace("verified tail", "confidential replacement")
        (tmp_path / NOTE).write_bytes((updated + "\r\n").encode())
    result = promote(config)
    memory = tmp_path / "MEMORY.md"
    if alter:
        assert not result.outcome.should_write
        assert "confidential" not in repr(result)
        assert not memory.exists()
        assert path.read_bytes() == before
    else:
        assert result.outcome.should_write
        written = memory.read_text(encoding="utf-8")
        assert "verified tail" in written and f"source={NOTE}:2-2]" in written
        assert "Weekly Progress" not in written


@pytest.mark.parametrize("route", PATHS)
@pytest.mark.parametrize("legacy", [False, True])
def test_a_shorter_replacement_tail_cannot_fit_below_the_old_cap(tmp_path, route, legacy):
    text = "Review\u2028" + "x" * (cap(route) - 8) + "🌏 original tail"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    path = recall_store_path(tmp_path)
    if legacy:
        payload = json.loads(path.read_bytes())
        stored = payload["entries"][row["key"]]
        stored.pop("dailySourceHash" if route in ("daily", "history") else "claimHash", None)
        path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    replacement = row["snippet"] + "!"
    assert len(replacement) == cap(route)
    (tmp_path / NOTE).write_bytes((replacement + "\r\n").encode())
    assert not promote(config).outcome.should_write
    assert path.read_bytes() == before
    assert not (tmp_path / "MEMORY.md").exists()


@pytest.mark.parametrize("route", ["daily", "history"])
@pytest.mark.parametrize("marker", ["", "- "])
@pytest.mark.parametrize("size", [252, 260, 263, 264, 265, 270, 275, 278, 279, 280, 281, 291])
@pytest.mark.parametrize("separator", [" ", "\u2028"])
def test_the_daily_limit_includes_the_heading_and_marker(tmp_path, route, marker, size, separator):
    prefix = "Progress" + separator
    tail = " verified tail"
    body = prefix + "x" * (size - len(prefix) - len(tail)) + tail
    text = "## Weekly Progress\r\n" + marker + body
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, text).values()
    assert (row["startLine"], row["endLine"]) == (2, 2)
    expected = body.replace("\u2028", " ")
    assert row["snippet"] == ("Weekly Progress: " + expected)[:280].rstrip()
    assert promote(config).outcome.should_write
    memory = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert f"- {expected} [" in memory and f"source={NOTE}:2-2]" in memory
    assert "Weekly Progress" not in memory


@pytest.mark.parametrize("route", ["daily", "history"])
@pytest.mark.parametrize("marker", ["", "- "])
@pytest.mark.parametrize("size", [120, 290])
def test_the_heading_alone_cannot_authorize_an_unrepresented_body(tmp_path, route, marker, size):
    heading = "h" * 280
    body = "x" * size + " confidential detail"
    config = MemoryConfig(tmp_path, store_path=tmp_path / "index.sqlite")
    (row,) = record(config, route, "## " + heading + "\r\n" + marker + body).values()
    assert row["snippet"] == heading
    path = recall_store_path(tmp_path)
    before = path.read_bytes()
    result = promote(config)
    assert not result.outcome.should_write
    assert "confidential" not in repr(result)
    assert path.read_bytes() == before
    assert not (tmp_path / "MEMORY.md").exists()
