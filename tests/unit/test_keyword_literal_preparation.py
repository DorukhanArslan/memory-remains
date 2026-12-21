"""Bounded work per path query and parity with ICU for unusual normalization inputs."""

from collections import Counter

import pytest

from memory_remains import Memory
from memory_remains.index import keyword_search as ranking


def test_sql_prepares_each_bound_literal_once_and_retains_fallback_support(tmp_path, monkeypatch):
    folder = tmp_path / "memory"
    folder.mkdir()
    for index in range(16):
        (folder / f"visit\u6771\u4eac\u03b2-{index}.md").write_text("Travel note.", encoding="utf-8")

    original = ranking._fold_literal
    calls = Counter()

    def measured(value):
        calls[value] += 1
        return original(value)

    with Memory.from_workspace(tmp_path, initialize=False) as memory:
        monkeypatch.setattr(ranking, "_fold_literal", measured)
        with memory.store.connect() as db:
            rows = memory.store.search_path_candidates("\u6771\u4eac \u03b2", limit=20, db=db)
            assert len(rows) == 16
            assert calls["\u6771\u4eac"] == calls["\u03b2"] == 1
            # SQL error recovery can bind literals absent from the original plans.
            assert db.execute(
                "SELECT memory_normalized_contains(?, ?), memory_normalized_contains(?, ?)",
                ("cafe\u0301", "CAF\u00c9", "\u0131ris", "iris"),
            ).fetchone() == (1, 0)
            assert db.execute(
                "SELECT memory_normalized_contains(NULL, ?), memory_normalized_contains(?, NULL)",
                ("\u03b2", "\u6771\u4eac"),
            ).fetchone() == (0, 0)
            again = memory.store.search_path_candidates("\u6771\u4eac", limit=20, db=db)
            assert len(again) == 16 and calls["\u6771\u4eac"] == 2


def test_impossible_word_lengths_do_not_require_case_folding(monkeypatch):
    text = "".join(chr(0x4E00 + i) for i in range(3500))
    query = ranking.prepare_query_matchers("\u6771\u4eac report")
    original = ranking.simple_case_fold

    def measured(value):
        assert value != text
        return original(value)

    monkeypatch.setattr(ranking, "simple_case_fold", measured)
    score = ranking.score_fallback_keyword_result(
        query_matchers=query, text=text, path="memory/a.md", fts_score=0.1
    )
    assert score == (0.1 + 0.18) / (1 + 0.18)


@pytest.mark.parametrize(
    ("value", "term"),
    [
        ("cafe\u0301", "CAF\u00c9"),
        ("a\u0318\u0301", "\u00c1\u0318"),
        ("\U000105d2\u0307", "\U000105c9"),  # Todhri, Unicode 16
        ("\U00011382\U000113c9", "\U00011383"),  # Tulu-Tigalari, Unicode 16
        ("\ud801\udc00", "\U00010428"),  # explicit UTF-16 pair
        ("\ud800A", "\ud800a"),
        ("\0\u03a3", "\0\u03c2"),
    ],
)
def test_fast_and_pinned_normalization_agree(value, term, monkeypatch):
    assert ranking.normalized_literal_contains(value, term) == 1
    # A Python runtime with newer Unicode data must use the pinned profile.
    monkeypatch.setattr(ranking, "_NFC_COMPATIBLE", False, raising=False)
    assert ranking.normalized_literal_contains(value, term) == 1
