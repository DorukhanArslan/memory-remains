"""Bound ranked retrieval before joining bodies and resolving first chunks."""

from contextlib import closing
import json
import sqlite3
import unicodedata

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.fts import bm25_rank_to_score
from memory_remains.index.sqlite_store import SQLiteMemoryStore, _source_filter_clause
from memory_remains.workspace import MemoryWorkspace


@pytest.fixture
def store(tmp_path):
    config = MemoryConfig(
        tmp_path, store_path=tmp_path / "index.sqlite",
        flags=FeatureFlags(vector_search=False, temporal_decay=False, mmr=False),
    )
    return SQLiteMemoryStore(config, None)


def _chunk(db, identifier, path, source, text, start=1):
    db.execute("INSERT INTO chunks VALUES (?,?,?,?,?,?,?)",
               (identifier, path, start, start + 3, source, text, "[]"))


def _analyze_small_index(db):
    _chunk(db, "seed", "seed.md", "memory", "seed")
    db.execute("INSERT INTO paths_fts VALUES ('seed.md','memory')")
    db.execute("INSERT INTO chunks_fts VALUES ('seed','seed')")
    db.execute("ANALYZE main")


def _body(db, identifier, source, text):
    _chunk(db, identifier, f"{source}/{identifier}.md", source, text)
    db.execute("INSERT INTO chunks_fts VALUES (?,?)", (identifier, text))


@pytest.mark.parametrize("stale", [False, True])
@pytest.mark.parametrize("match_any", [False, True])
def test_scoped_unicode_query_stops_after_three_live_matches(store, stale, match_any):
    with closing(store.connect()) as db:
        if stale:
            _analyze_small_index(db)
        for i in range(64):
            text = unicodedata.normalize("NFC" if i % 3 else "NFD", "M\u00fcnchen weather")
            _body(db, f"item-{i}", "sessions" if i % 2 else "memory", text)

        visits = []
        db.create_function("observe_candidate", 0, lambda: visits.append(1) or 1)
        scope = _source_filter_clause({"sessions"})
        scope.and_sql += " AND observe_candidate() = 1"
        query = "Mu\u0308nchen" + (" absent" if match_any else "")
        hits = store._query_body_hits(db, query, 3, scope, query, match_any=match_any)
        assert [hit.id for hit in hits] == ["item-1", "item-3", "item-5"]
        assert all(hit.source == "sessions" and hit.text_score > 0 for hit in hits)
        # At most six FTS hits reach the live-row filter before the third session.
        assert 0 < len(visits) <= 6


@pytest.mark.parametrize("limit", [0, -1])
def test_nonpositive_body_limit_skips_the_query(store, limit):
    with closing(store.connect()) as db:
        _body(db, "match", "memory", "needle")
        statements = []
        db.set_trace_callback(statements.append)
        assert not store._query_body_hits(db, "needle", limit, _source_filter_clause(None), "needle")
        assert not statements


@pytest.mark.parametrize("stale", [False, True])
def test_custom_rank_does_not_change_bm25_scores_or_hide_live_rows(store, stale):
    with closing(store.connect()) as db:
        if stale:
            _analyze_small_index(db)
        db.execute("INSERT INTO chunks_fts VALUES ('orphan', 'needle needle needle needle')")
        _body(db, "hidden", "sessions", "needle needle needle")
        _body(db, "weak", "memory", "needle in a long line with other words")
        _body(db, "strong", "memory", "needle needle")
        db.execute("INSERT INTO chunks_fts(chunks_fts,rank) VALUES ('rank','bm25(0,0)')")
        db.commit()

    with closing(store.connect()) as db:
        scores = dict(db.execute(
            "SELECT id, bm25(chunks_fts) FROM chunks_fts WHERE chunks_fts MATCH 'needle'"
        ))
        assert scores["strong"] < scores["weak"]
        assert {row[0] for row in db.execute(
            "SELECT rank FROM chunks_fts WHERE chunks_fts MATCH 'needle'"
        )} == {0}
        hits = store._query_body_hits(db, "needle", 2, _source_filter_clause({"memory"}), "needle")
        assert [(hit.id, hit.text_score) for hit in hits] == [
            (name, bm25_rank_to_score(scores[name])) for name in ("strong", "weak")
        ]
        assert db.execute("SELECT v FROM chunks_fts_config WHERE k='rank'").fetchone() == (
            "bm25(0,0)",
        )


class _ObservedReader(sqlite3.Connection):
    """Count sort input and projected text while leaving the indexed chunks table intact."""

    def execute(self, sql, *args):
        if "candidate.start_line" in sql:
            sql = sql.replace("candidate.start_line", "observe_line(candidate.start_line)")
        return super().execute(sql, *args)


@pytest.mark.parametrize("query", ["common", "README.md", "\u6210\u8bed"])
def test_stale_statistics_do_not_repeat_first_chunk_work(store, query):
    with closing(store.connect()) as db:
        _analyze_small_index(db)
        db.execute("INSERT INTO paths_fts VALUES ('memory/common/\u6210\u8bed/00-empty/README.md','memory')")
        for i in range(64):
            path = f"memory/common/\u6210\u8bed/{i:03}/README.md"
            source = "memory" if i % 2 == 0 else "sessions"
            db.execute("INSERT INTO paths_fts VALUES (?,?)", (path, source))
            for part in (2, 1, 0):
                _chunk(db, f"{i}-{part}", path, source, f"body {i}/{part} " + "x" * 8000, 5 * part + 1)
        db.commit()

    visits, fetched = [], []

    def count_bytes(_cursor, row):
        if len(row) == 7 and isinstance(row[5], bytes):
            fetched.append(len(row[5]))
        return row

    with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True,
                                 factory=_ObservedReader)) as db:
        db.create_function("observe_line", 1, lambda line: visits.append(line) or line)
        db.row_factory = count_bytes
        hits = store.search_path_candidates(
            query, limit=2, sources={"memory"}, snippet_max_chars=200, db=db,
        )
    assert [(r.id, r.snippet) for r in hits] == [
        (f"{i}-0", f"body {i}/0 " + "x" * 191) for i in (0, 2)
    ]
    assert 0 < len(visits) <= 16
    assert 0 < sum(fetched) <= 4 * 200 * 4


def test_public_search_preserves_body_and_exact_path_hits_across_reopen(store):
    root = store.config.workspace_dir
    (root / "memory").mkdir()
    (root / "memory/needle.md").write_text("unrelated text")
    (root / "memory/notes.md").write_text("needle compass")
    store.reindex(MemoryWorkspace(root))
    before = store.read_published_index()
    original = store.path.read_bytes()
    hits = store.search("needle", max_results=2)
    assert [r.path for r in hits] == ["memory/needle.md", "memory/notes.md"]
    assert hits[0].score == 1 and hits[1].text_score > 0
    reopened = SQLiteMemoryStore(store.config, None)
    assert reopened.read_published_index() == before
    again = reopened.search("needle", max_results=2)
    assert again == hits
    assert json.dumps([r.to_payload() for r in again]) == json.dumps([r.to_payload() for r in hits])
    assert reopened.path.read_bytes() == original


@pytest.mark.parametrize("layout", ["named-primary", "explicit-unique", "without-rowid"])
def test_reopened_chunk_indexes_keep_body_and_path_search(tmp_path, layout):
    config = MemoryConfig(
        tmp_path, store_path=tmp_path / "index.sqlite",
        flags=FeatureFlags(vector_search=False, temporal_decay=False, mmr=False),
    )
    with closing(sqlite3.connect(config.store_path)) as db:
        key = "NOT NULL" if layout == "explicit-unique" else "CONSTRAINT chunk_pk PRIMARY KEY"
        suffix = " WITHOUT ROWID" if layout == "without-rowid" else ""
        db.execute(
            f"CREATE TABLE chunks (id TEXT {key}, path TEXT NOT NULL, start_line INTEGER NOT NULL, "
            "end_line INTEGER NOT NULL, source TEXT NOT NULL, text TEXT NOT NULL, "
            f"embedding TEXT NOT NULL){suffix}"
        )
        if layout == "explicit-unique":
            db.execute("CREATE UNIQUE INDEX old_id ON chunks(id)")
        db.commit()

    (tmp_path / "memory").mkdir()
    (tmp_path / "memory/lantern.md").write_text("orchid compass")
    store = SQLiteMemoryStore(config, None)
    store.reindex(MemoryWorkspace(tmp_path))
    original = store.path.read_bytes()
    reopened = SQLiteMemoryStore(config, None)
    assert [row.path for row in reopened.search("orchid")] == ["memory/lantern.md"]
    with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True)) as db:
        for query in ("lantern", "lantern.md"):
            rows = reopened.search_path_candidates(query, limit=1, db=db)
            assert [(row.path, row.snippet) for row in rows] == [("memory/lantern.md", "orchid compass")]
    assert store.path.read_bytes() == original
