from memory_remains.index.hybrid import HybridResult, select_hybrid_search_results


def test_strict_selection_has_no_lexical_escape_hatch():
    hit = HybridResult(
        "r",
        1,
        1,
        0.6942261173910383,
        0.8,
        0.1,
        "test",
        "memory",
        eligibility_score=0.6942261173910383,
    )
    options = dict(merged=[hit], keyword=[hit], vector_candidates=[hit], min_score=1, max_results=1)
    assert select_hybrid_search_results(**options)
    assert not select_hybrid_search_results(**options, strict_min_score=True)
