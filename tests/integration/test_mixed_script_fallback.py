"""SEARCH-002. The default FTS fallback respects boundaries inside unspaced text."""

import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.host import HostKit, SessionState
from memory_remains.index.fts import build_fallback_fts_query
from memory_remains.index.keywords import extract_keywords

LEFT, RIGHT = "\u5c71", "\u6c34"
MOON, FIRE = "\u6708", "\u706b"
KANA = "\u30ab\u30bf"


@pytest.mark.parametrize(
    ("middle", "kept"),
    [
        ("API", ["api"]),
        ("aPi", ["api"]),
        ("HTTP2", ["http2"]),
        ("API+HTTP2", ["api", "http2"]),
        ("API_KEY", ["api", "key"]),
        ("API+api", ["api"]),
        ("2", []),
        ("go", []),
        ("THE", []),
        ("\U0001f600", []),
        ("\ud55c\uad6d", []),
        ("API" + KANA, ["api", KANA]),
    ],
)
def test_no_pair_across_an_intervening_script_or_discarded_token(middle, kept):
    assert extract_keywords(LEFT + middle + RIGHT) == [LEFT, *kept, RIGHT]


def test_complete_runs_are_expanded_in_source_order_with_a_six_term_limit():
    query = LEFT + MOON + "HTTP2" + RIGHT + FIRE
    assert extract_keywords(query) == [LEFT, MOON, LEFT + MOON, "http2", RIGHT, FIRE, RIGHT + FIRE]
    assert build_fallback_fts_query(query) == " OR ".join(
        f'"{term}"' for term in [query, LEFT, MOON, LEFT + MOON, "http2", RIGHT, FIRE]
    )


def test_kana_keeps_the_whole_han_run_before_its_pairs():
    run = LEFT + MOON + RIGHT
    assert extract_keywords(run + "API" + KANA) == [run, LEFT + MOON, MOON + RIGHT, "api", KANA]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (LEFT + "Api" + RIGHT, ["a"]),
        (LEFT + "THE" + RIGHT, []),
        (LEFT + "123" + RIGHT, []),
        (LEFT + MOON + "HTTP2" + RIGHT + FIRE, ["c"]),
        (LEFT + MOON + RIGHT + "SDK" + FIRE, ["d"]),
        (RIGHT + "HTTPS" + LEFT, ["e"]),
        (LEFT + " API " + RIGHT, ["a"]),
        (LEFT + "API" + KANA + RIGHT, ["a"]),
    ],
)
def test_search_returns_only_real_terms_after_reopen_and_refresh(tmp_path, query, expected):
    folder = tmp_path / "memory"
    folder.mkdir()
    notes = {
        "a": "API", "b": LEFT + RIGHT, "c": "HTTP2", "d": "SDK",
        "e": RIGHT + "HTTPS" + LEFT, "f": RIGHT + LEFT, "g": "HTTPS",
    }
    for name, text in notes.items():
        (folder / f"{name}.md").write_text(text + "\n", encoding="utf-8")
    session = SessionState.new(session_key="agent:main:dm:fixture", session_id="fixture")
    config = MemoryConfig(tmp_path, session_search=False)
    for phase in ("first", "reopen", "refresh"):
        with HostKit.open(tmp_path, config=config) as host:
            if phase == "refresh":
                host.memory.store.reindex(host.memory.workspace)
            args = {"query": query, "minScore": 0}
            results = host.dispatch("memory_search", json.dumps(args), session=session)["results"]
            assert [row["path"] for row in results] == [f"memory/{key}.md" for key in expected]
            for name, row in zip(expected, results, strict=True):
                assert row["citation"] == f"memory/{name}.md#L1-L2"
                assert row["snippet"] == notes[name] + "\n\nSource: " + row["citation"]
                assert (row["startLine"], row["endLine"]) == (1, 2)


@pytest.mark.parametrize(
    ("separator", "prefix"),
    [("\ufeff", [LEFT, MOON, LEFT + MOON]), ("\u0085", [LEFT + MOON])],
)
def test_ecmascript_whitespace_controls_whether_kana_changes_the_previous_run(separator, prefix):
    assert extract_keywords(LEFT + MOON + separator + RIGHT + KANA) == [*prefix, RIGHT, KANA]
