"""Repeated terms keep one BM25 weight and a path error stays local to that search."""
import sqlite3

import pytest

from memory_remains.cancellation import CancellationSignal, OperationAbortedError
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore, _path_plans
from memory_remains.tools.memory_search import execute_memory_search_tool
from memory_remains.workspace import MemoryWorkspace

MIXED = "memory/\u03a3\u03bc\u03b5\u03c1\u03b1 caf\u00e9 cedar.md"


@pytest.fixture
def store(tmp_path):
    directory = tmp_path / "memory"
    directory.mkdir()
    for name, text in (
        ("marks", "Cafe\u0301 and \u03c2."),
        ("oak", "A cedar compass."),
    ):
        (directory / f"{name}.md").write_text(text + "\n", encoding="utf-8")
    (tmp_path / MIXED).write_text("Mixed path.\n", encoding="utf-8")
    store = SQLiteMemoryStore(MemoryConfig(tmp_path, flags=FeatureFlags(
        vector_search=False, temporal_decay=False, mmr=False,
    )), None)
    store.reindex(MemoryWorkspace(tmp_path))
    return store


def _limit_expression_depth(store, monkeypatch, depth):
    # SQLite builds have different defaults. Exercise the real parser at a known limit.
    connect = store.connect

    def limited():
        db = connect()
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, depth)
        return db

    monkeypatch.setattr(store, "connect", limited)


def _tool(store, query):
    return execute_memory_search_tool(
        store.config, store, {"query": query, "corpus": "memory", "minScore": 0},
    )


@pytest.mark.parametrize("count", [2, 128])
@pytest.mark.parametrize("query", ["\u03a3 cedar", "\u03a3 cedar cedar", "\u03a3 cedar caf\u00e9"])
def test_repeated_ascii_terms_do_not_inflate_mixed_path_scores(store, query, count):
    baseline = store.search_path_candidates("\u03a3 cedar", limit=3)
    repeated = store.search_path_candidates(" ".join([query] * count), limit=3)
    assert [row.path for row in baseline] == [MIXED]
    assert [row.to_payload() for row in repeated] == [row.to_payload() for row in baseline]


@pytest.mark.parametrize(("term", "expected"), [
    ("\u03a3", {"memory/marks.md"}),
    ("\u03a3 Cafe\u0301", {"memory/marks.md"}),
    ("\u7121", set()),
    ("distinct", set()),
    ("\u03a3 cedar", {MIXED}),
])
def test_real_expression_depth_failure_preserves_body_and_next_search(
    store, term, expected, caplog, monkeypatch,
):
    _limit_expression_depth(store, monkeypatch, 1000)
    query = " ".join(f"\u03a3{i}" if term == "distinct" else term for i in range(1001))
    reply = _tool(store, query)
    control = _tool(store, "cedar")
    assert not reply.get("unavailable") and "error" not in reply
    assert {row["path"] for row in reply["results"]} == expected
    assert not control.get("unavailable") and "error" not in control
    assert {row["path"] for row in control["results"]} == {MIXED, "memory/oak.md"}
    if term != "\u03a3 cedar":
        assert "path keyword query failed" in caplog.text
        assert query not in caplog.text


def test_configured_depth_error_stays_visible_on_the_direct_path_interface(store, monkeypatch):
    _limit_expression_depth(store, monkeypatch, 48)
    query = " ".join(["\u03a3"] * 60)
    with pytest.raises(sqlite3.OperationalError, match=r"Expression tree is too large \(maximum depth 48\)"):
        store.search_path_candidates(query, limit=3)
    assert [hit.path for hit in store.search_memory_keywords(query)] == ["memory/marks.md"]


@pytest.mark.parametrize(("message", "code"), [
    ("Expression tree is too large (maximum depth 1000)", sqlite3.SQLITE_IOERR),
    ("Expression tree is too large (maximum depth 1000)", sqlite3.SQLITE_CORRUPT),
    ("Expression tree is too large (maximum depth 1000)", sqlite3.SQLITE_BUSY),
    ("Expression tree is too large (maximum depth 1000)", None),
    ("Expression tree is too large (maximum depth 1000)\n", sqlite3.SQLITE_ERROR),
    ("Expression tree is too large (maximum depth x)", sqlite3.SQLITE_ERROR),
    ("Expression tree is too large (maximum depth 1000)", sqlite3.SQLITE_INTERRUPT),
    ("Expression tree is too large (maximum depth 1000) while reading a file", sqlite3.SQLITE_ERROR),
])
def test_unrelated_errors_still_propagate(store, monkeypatch, message, code):
    def fail(*args, **kwargs):
        error = sqlite3.OperationalError(message)
        if code is not None:
            error.sqlite_errorcode = code
        raise error

    monkeypatch.setattr(store, "_query_path_hits", fail)
    with pytest.raises(sqlite3.OperationalError) as caught:
        store.search_memory_keywords("cedar")
    assert getattr(caught.value, "sqlite_errorcode", None) == code and str(caught.value) == message


def test_only_matching_ascii_spellings_are_deduplicated():
    query = "\u03a3 cedar Cedar oak cedar \u03a3"
    assert _path_plans(query)[1:] == [
        ('"cedar" AND "Cedar" AND "oak"', ["\u03a3", "\u03a3"], query),
    ]


def test_cancellation_wins_over_expression_depth_recovery(store, monkeypatch):
    signal = CancellationSignal()

    def fail(*args, **kwargs):
        signal.abort()
        error = sqlite3.OperationalError("Expression tree is too large (maximum depth 48)")
        error.sqlite_errorcode = sqlite3.SQLITE_ERROR
        raise error

    monkeypatch.setattr(store, "_query_path_hits", fail)
    with pytest.raises(OperationAbortedError):
        store.search("cedar", signal=signal)


def test_an_empty_body_and_failed_path_do_not_trigger_widening(store, monkeypatch):
    _limit_expression_depth(store, monkeypatch, 1000)
    calls = []
    body = store._query_body_hits

    def observed(*args, **kwargs):
        calls.append(kwargs["match_any"])
        return body(*args, **kwargs)

    monkeypatch.setattr(store, "_query_body_hits", observed)
    assert store.search_memory_keywords(" ".join(["\u7121"] * 1001)) == []
    assert calls == [False]
