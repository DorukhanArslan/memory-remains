"""Recover SQLite MATCH failures without mixing snapshots or inventing BM25 confidence."""

from contextlib import closing
import sqlite3

import pytest

from memory_remains.cancellation import CancellationSignal, OperationAbortedError
from memory_remains.config import MemoryConfig
from memory_remains.embeddings.base import FakeEmbeddingProvider
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.tools.memory_search import execute_memory_search_tool
from memory_remains.workspace import MemoryWorkspace


def _store(root, *, vector=False):
    directory = root / "memory"
    directory.mkdir()
    for name, text in (
        ("notes", "A cedar compass in the garden."),
        ("other", "The cedar is a tree."),
        ("cedar", "Garden supplies."),
        ("marks", "Cafe\u0301 and \u03c2."),
        ("term", "A microcedar comparison."),
    ):
        (directory / f"{name}.md").write_text(text + "\n", encoding="utf-8")
    config = MemoryConfig(root, citation_mode="off", flags=FeatureFlags(
        vector_search=vector, temporal_decay=False, mmr=False,
    ))
    store = SQLiteMemoryStore(config, FakeEmbeddingProvider(dimensions=4) if vector else None)
    store.reindex(MemoryWorkspace(root))
    return store


def _inject(store, monkeypatch, fail):
    probes = []

    class Connection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if "chunks_fts MATCH" in sql:
                stage = "body"
            elif "paths_fts MATCH" in sql:
                stage = "path"
            elif "memory_normalized_contains(" in sql and "chunks_fts" in sql:
                stage = "body-literal"
            elif "FROM paths_fts" in sql:
                stage = "path-literal"
            else:
                return super().execute(sql, parameters)
            probes.append(stage)
            if fail(stage):
                # Preserve the statement, source filter and limit. An unfinished
                # quoted phrase makes SQLite's own FTS5 parser reject MATCH.
                return super().execute(sql, ('"', *parameters[1:]))
            return super().execute(sql, parameters)

    monkeypatch.setattr(store, "connect", lambda: sqlite3.connect(store.path, factory=Connection))
    return probes


@pytest.mark.parametrize(("query", "expected", "attempts"), [
    ("cedar compass", {"notes"}, 1),
    ("microce", {"term"}, 1),
    ("Caf\u00e9 \u03a3", {"marks"}, 1),
    ("cedar cedar", {"notes", "other", "term", "cedar"}, 1),
    ("maple compass", {"notes"}, 2),
    ("tulip", set(), 2),
])
def test_sqlite_retries_body_with_normalized_literal_terms(tmp_path, monkeypatch, query, expected, attempts):
    store = _store(tmp_path)
    probes = _inject(store, monkeypatch, lambda stage: stage == "body")
    hits = store.search_memory_keywords(query)
    assert {hit.path for hit in hits} == {f"memory/{name}.md" for name in expected}
    assert all(hit.text_score == 0 for hit in hits)
    assert probes.count("body") == probes.count("body-literal") == attempts
    assert "path" in probes


@pytest.mark.parametrize("failed", [{"body"}, {"path"}, {"body", "path"}])
def test_recovered_tool_results_keep_paths_and_do_not_enter_cooldown(tmp_path, monkeypatch, failed):
    store = _store(tmp_path)
    active = set(failed)
    probes = _inject(store, monkeypatch, lambda stage: stage in active)
    params = {"query": "cedar", "corpus": "memory", "minScore": 0}
    first = execute_memory_search_tool(store.config, store, params)
    indexed = {row["path"]: row for row in first["results"]}
    assert first["results"][0]["path"] == "memory/cedar.md"
    assert "unavailable" not in first and "partial" not in first
    assert {"memory/notes.md", "memory/other.md"} <= set(indexed)
    if "body" in failed:
        assert indexed["memory/term.md"]["textScore"] == 0
        assert indexed["memory/notes.md"]["textScore"] == 0
        assert indexed["memory/notes.md"]["score"] == pytest.approx(0.39879759519038077)
    else:
        assert indexed["memory/notes.md"]["textScore"] > 0
    assert probes.count("body") == 1
    active.clear()
    second = execute_memory_search_tool(store.config, store, params)
    assert probes.count("body") == 2 and "unavailable" not in second
    assert all("microcedar" not in row["snippet"] for row in second["results"])


@pytest.mark.parametrize(("failed", "expected"), [
    ({"body"}, {"cedar"}),
    ({"path"}, {"other", "notes"}),
    ({"body", "path"}, set()),
])
def test_branch_failure_cannot_erase_independent_hits_or_expand_the_query(
    tmp_path, monkeypatch, caplog, failed, expected,
):
    store = _store(tmp_path)

    def fail(stage):
        if stage.endswith("-literal") and stage.partition("-")[0] in failed:
            raise sqlite3.OperationalError("no such function: memory_normalized_contains private-input")
        return stage in failed

    probes = _inject(store, monkeypatch, fail)
    hits = store.search_memory_keywords("cedar")
    assert {hit.path for hit in hits} == {f"memory/{name}.md" for name in expected}
    assert probes.count("body") == 1 and "path" in probes
    assert "private-input" not in caplog.text
    assert all(any(surface in record.message for record in caplog.records) for surface in failed)


def test_literal_retry_reads_the_same_generation_after_a_concurrent_publication(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with closing(store.connect()) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    published = []

    def replace_source(stage):
        if stage != "body" or published:
            return False
        published.append(True)
        (tmp_path / "memory/notes.md").unlink()
        (tmp_path / "memory/new.md").write_text("An updated compass.\n", encoding="utf-8")
        store.reindex(MemoryWorkspace(tmp_path))
        return True

    _inject(store, monkeypatch, replace_source)
    old = store.search_memory_keywords("compass")
    assert [hit.path for hit in old] == ["memory/notes.md"] and old[0].text_score == 0
    current = store.search_memory_keywords("compass")
    assert [hit.path for hit in current] == ["memory/new.md"] and current[0].text_score > 0


def test_literal_scope_and_limit_apply_before_candidate_selection(tmp_path, monkeypatch):
    store = _store(tmp_path)
    with closing(store.connect()) as db, db:
        db.execute("INSERT INTO chunks VALUES ('hidden','sessions/hidden',1,1,'sessions','cedar compass','[]')")
        db.execute("INSERT INTO chunks_fts VALUES ('hidden','cedar compass')")
        db.execute("INSERT INTO chunks_fts VALUES ('orphan','cedar compass')")
    _inject(store, monkeypatch, lambda stage: stage == "body")
    hits = store.search("cedar", sources={"sessions"}, max_results=1, min_score=0)
    assert [row.path for row in hits] == ["sessions/hidden"]
    memory = store.search_memory_keywords("cedar")
    assert len(memory) == 4 and all(row.source == "memory" for row in memory)
    assert len(store.search_memory_keywords("cedar", max_results=1)) == 1


@pytest.mark.parametrize("stage", ["body", "path"])
@pytest.mark.parametrize("code", [sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_IOERR])
def test_terminal_storage_failure_cannot_start_literal_recovery(tmp_path, monkeypatch, stage, code):
    store = _store(tmp_path)

    def fail(current):
        if stage == current:
            error = sqlite3.OperationalError("FTS5 MATCH failed")
            error.sqlite_errorcode = code
            raise error

    probes = _inject(store, monkeypatch, fail)
    with pytest.raises(sqlite3.OperationalError) as caught:
        store.search_memory_keywords("cedar")
    assert caught.value.sqlite_errorcode == code and probes[-1] == stage


@pytest.mark.parametrize("stage", ["body", "path"])
def test_cancellation_wins_before_another_sql_probe(tmp_path, monkeypatch, stage):
    store = _store(tmp_path)
    signal = CancellationSignal()

    def fail(current):
        if stage == current:
            signal.abort()
            raise sqlite3.OperationalError("FTS5 MATCH failed")

    probes = _inject(store, monkeypatch, fail)
    with pytest.raises(OperationAbortedError):
        store.search("cedar", signal=signal)
    assert probes[-1] == stage and probes.count(stage) == 1


def test_missing_storage_surfaces_as_unavailable_and_keeps_the_existing_cooldown(tmp_path, monkeypatch):
    store = _store(tmp_path)

    def fail(stage):
        if stage == "body":
            raise sqlite3.OperationalError("no such table: chunks_fts")

    probes = _inject(store, monkeypatch, fail)
    params = {"query": "cedar", "corpus": "memory"}
    for _ in range(2):
        reply = execute_memory_search_tool(store.config, store, params)
        assert reply["unavailable"] and reply["error"] == "no such table: chunks_fts"
    assert probes == ["body"]


def test_unranked_recall_contributes_no_bm25_confidence_to_hybrid_score(tmp_path, monkeypatch):
    store = _store(tmp_path, vector=True)
    _inject(store, monkeypatch, lambda stage: stage == "body")
    partials = []
    hits = store.search("compass", min_score=0, on_partial_results=partials.append)
    partial = next(row for row in partials[0] if row.path == "memory/notes.md")
    assert partial.text_score == 0 and partial.score > 0
    hit = next(row for row in hits if row.path == "memory/notes.md")
    assert hit.text_score == 0
    assert hit.score == pytest.approx(hit.vector_score * store.config.vector_weight)
