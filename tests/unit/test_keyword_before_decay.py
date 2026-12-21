"""Keyword relevance determines eligibility before age changes ranking and display."""

from math import inf, nextafter

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.keyword_search import KeywordHit
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace


OLD = "memory/2020-01-01.md"
FRESH = "MEMORY.md"


def store_for(root, *, decay=True, vector=False):
    config = MemoryConfig(
        root,
        temporal_decay_half_life_days=1,
        flags=FeatureFlags(vector_search=vector, text_search=True, temporal_decay=decay, mmr=False),
    )
    return SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=4) if vector else None)


@pytest.mark.parametrize("surface", ["search", "keywords", "partial"])
@pytest.mark.parametrize(
    ("decay", "minimum", "limit", "expected"),
    [
        (True, 0.2, 2, [FRESH, OLD]),  # Both qualify. Recency orders them.
        (True, 0.2, 1, [FRESH]),
        (True, 0.42, 2, [OLD]),  # Only the active project qualifies.
        (True, 0.42, 1, [OLD]),
        (True, 2.0, 2, [FRESH, OLD]),  # Neither qualifies. Relax only here.
        (False, 0.2, 2, [OLD, FRESH]),
        (False, 0.42, 2, [OLD]),
    ],
)
def test_indexed_keyword_eligibility(tmp_path, surface, decay, minimum, limit, expected):
    (tmp_path / "memory").mkdir()
    for path, suffix in [
        (FRESH, "<!-- importance: 1 --> <!-- project: beta -->"),
        (OLD, "<!-- project: alpha -->"),
    ]:
        (tmp_path / path).write_text(f"- sunbeam violet {suffix}\n", encoding="utf-8")
    store = store_for(tmp_path, decay=decay, vector=surface == "partial")
    store.reindex(MemoryWorkspace(tmp_path))
    options = dict(min_score=minimum, max_results=limit, active_project_keys=["alpha"])
    if surface == "partial":
        published = []
        store.search("sunbeam", on_partial_results=published.append, **options)
        (rows,) = published
    elif surface == "keywords":
        rows = store.search_memory_keywords("sunbeam", **options)
    else:
        rows = store.search("sunbeam", **options)
    assert [row.path for row in rows] == expected
    for row in rows:
        if row.path == OLD:
            assert row.project_key == "alpha"
            assert row.score < 0.2 if decay else row.score > 0.42
        else:
            assert row.project_key == "beta" and 0.2 < row.score < 0.42
        assert "sourceMtime" not in row.to_payload()


def hit(path, score, **kwargs):
    return KeywordHit(path, path, 1, 1, "memory", "sunbeam", score, 0.4, **kwargs)


@pytest.mark.parametrize(
    ("minimum", "expected"),
    [
        (0.9, [(FRESH, 0.9), (OLD, 1.15)]),
        (nextafter(0.9, inf), [(OLD, 1.15)]),
        (1.15, [(OLD, 1.15)]),
        (nextafter(1.15, inf), [(FRESH, 0.9), (OLD, 1.15)]),
    ],
)
def test_exact_project_confidence_is_public_only_after_private_sort(tmp_path, minimum, expected):
    hits = [
        hit(OLD, 0.9, project_key="alpha; gamma", importance=10, exact_path_specificity=2),
        hit(FRESH, 0.2, project_key="beta", exact_path_specificity=2, has_body_match=False),
    ]
    rows = store_for(tmp_path)._finalize_keyword_only(
        hits, 2, minimum, active_project_keys=["alpha", "gamma"], now_ms=1_600_000_000_000
    )
    assert [(row.path, row.score) for row in rows] == expected


def test_weighted_session_threshold_includes_equality_without_mutating_partial_inputs(tmp_path):
    session = hit("sessions/prior.jsonl", 0.4, importance=10, project_key="alpha", source_mtime=0)
    session.source = "sessions"
    rows = store_for(tmp_path)._finalize_keyword_only(
        [session, hit(FRESH, 0.4)],
        2,
        0.4 * 1.25 * 1.15,
        active_project_keys=["alpha"],
        now_ms=86_400_000,
    )
    (row,) = rows
    assert row.path == session.path and row.score == pytest.approx(0.4 * 1.25 * 1.15 / 2)
    assert session.score == 0.4


@pytest.mark.parametrize("decay", [False, True])
def test_relaxed_threshold_requires_nonnegative_weighted_scores(tmp_path, decay):
    original = hit(OLD, -0.1, exact_path_specificity=0 if decay else 1)
    rows = store_for(tmp_path, decay=decay)._finalize_keyword_only(
        [original, hit(FRESH, 0.0), hit("bad.md", 2.0, project_key="!invalid-project-annotation")],
        3,
        2.0,
        now_ms=2_000_000_000_000,
    )
    # Neither normalization of a negative exact hit nor decay to -0.0 can restore eligibility.
    assert [(row.path, row.score) for row in rows] == [(FRESH, 0.0)]
    assert original.score == -0.1
