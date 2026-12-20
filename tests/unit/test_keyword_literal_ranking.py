"""Pinned /iu ranking, normalized substring filtering and exact filename identity."""

import pytest

from memory_remains.index.keyword_search import (
    build_exact_path_candidate_patterns,
    normalized_literal_contains,
    prepare_exact_path_matcher,
    prepare_query_matchers,
    score_fallback_keyword_result,
)


@pytest.mark.parametrize(
    ("query", "text", "stem", "score"),
    [
        # OpenClaw manager-search.ts, scoreFallbackKeywordResult with ftsScore = 1e-6.
        ("iris", "iris", "ıris", 0.40298567164179105),
        ("iris", "iris", "İris", 0.40298567164179105),
        ("iris", "iris", "IRIS", 0.4609169811320755),
        ("iris", "ıris", "neutral", 0.024391219512195125),
        ("iris", "ıris", "ıris", 0.024391219512195125),
        ("iris", "İris", "İris", 0.024391219512195125),
        ("İris", "iris", "iris", 0.024391219512195125),
        ("ı", "i", "i", 0.006212173913043478),
        ("I", "İ", "İ", 0.006212173913043478),
        ("I", "i", "neutral", 0.39622701886792455),
        ("i", "i\u0307", "i\u0307", 0.16142641509433964),
        ("iris", "myiris", "myiris", 0.17864558521560575),
        ("iris", "irisville", "irisville", 0.19110293225480282),
        ("s", "ſ", "ſ", 0.45541238938053097),
        ("k", "K", "K", 0.45541238938053097),
        ("ß", "ẞ", "ẞ", 0.45541238938053097),
        ("ß", "ss", "ss", 0.012346666666666667),
        ("SS", "ß", "ß", 0.006212173913043478),
        ("ﬅ", "ﬆ", "ﬆ", 0.45541238938053097),
        ("ﬃ", "ffi", "ffi", 0.018405889570552145),
        ("ΟΣ", "οσ", "οσ", 0.45725970149253736),
        ("café", "cafe\u0301", "cafe\u0301", 0.4627271994627267),
        ("\U00016ebb", "\U00016ea0", "\U00016ea0", 0.45725970149253736),
        # Deduplicate lowercase spellings before folding. Density uses the
        # number of distinct lowercase body tokens, including both s and ſ.
        ("s ſ", "s", "s", 0.5487878172588833),
        ("s", "s ſ", "s ſ", 0.428163545389564),
        ("ſ ſ", "s", "s", 0.45541238938053097),
        ("ς σ", "σ", "σ", 0.5487878172588833),
        ("", "iris", "iris", 1e-6),
        ("i", "", "", 1e-6),
    ],
)
def test_word_overlap_and_path_boost_match_pinned_scores(query, text, stem, score):
    assert (
        score_fallback_keyword_result(
            query_matchers=prepare_query_matchers(query),
            text=text,
            path=f"memory/{stem}.md",
            fts_score=1e-6,
        )
        == score
    )


@pytest.mark.parametrize(
    ("query", "stem", "substring", "specificity"),
    [
        ("iris", "ıris", 0, 0),
        ("iris", "İris", 0, 0),
        ("iris", "IRIS", 1, 1),
        ("ı", "i", 0, 0),
        ("s", "ſ", 1, 0),
        ("Σ", "ς", 1, 0),
        ("ﬅ", "ﬆ", 1, 0),
        ("ß", "ẞ", 1, 1),
        ("ß", "ss", 0, 0),
        ("a+b", "aaab", 0, 0),
        ("a+b", "A+B", 1, 1),
        ("a.b", "acb", 0, 0),
        ("[x]", "x", 0, 0),
        ("*", "*", 1, 1),
        ("café", "cafe\u0301", 1, 1),
        ("\u1c89", "\u1c8a", 1, 1),  # Cyrillic Tje (Unicode 16)
        ("\U00016ebb", "\U00016ea0", 1, 1),  # Beria Erfe (Unicode 17)
    ],
)
def test_normalized_substrings_and_exact_stems_have_distinct_rules(
    query, stem, substring, specificity
):
    assert normalized_literal_contains(stem, query) == substring
    assert prepare_exact_path_matcher(query)(f"memory/{stem}.md") == specificity


@pytest.mark.parametrize(
    ("query", "variant"),
    [("\u1c89", "\u1c8a"), ("\U00016ebb", "\U00016ea0")],
)
def test_new_unicode_case_pairs_reach_the_exact_path_predicate(query, variant):
    assert f"%/{variant}.%" in build_exact_path_candidate_patterns(query)
    assert prepare_exact_path_matcher(f"memory/{query}.md")(f"memory/{variant}.md") == 3
