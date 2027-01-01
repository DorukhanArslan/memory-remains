"""PostgreSQL integration checks. Never read DATABASE_URL or use production fixtures."""

from contextlib import ExitStack
import os
from uuid import uuid4

import pytest

from memory_remains.application import (
    ApplicationMemory,
    MemoryRecord,
    PostgresConflictError,
    PostgresStorage,
)
from memory_remains.application.native import NativePostgresStorage, PostgresCapabilityError


@pytest.fixture
def connect():
    dsn = os.environ.get("MEMORY_REMAINS_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MEMORY_REMAINS_TEST_POSTGRES_DSN to an isolated database")
    import psycopg
    from psycopg import sql

    schema = sql.Identifier("mr_native_" + uuid4().hex)
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            with ExitStack() as connections:

                def open_connection(*, vectors=True):
                    db = connections.enter_context(psycopg.connect(dsn, autocommit=True))
                    namespaces = [schema]
                    if vectors:
                        row = admin.execute(
                            """SELECT n.nspname FROM pg_extension e JOIN pg_namespace n
                               ON n.oid=e.extnamespace WHERE e.extname='vector'"""
                        ).fetchone()
                        if row:
                            namespaces.append(sql.Identifier(row[0]))
                    db.execute(
                        sql.SQL("SET search_path TO {}").format(sql.SQL(",").join(namespaces))
                    )
                    return db

                yield open_connection
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def store(connect):
    storage = NativePostgresStorage(connect(), tenant_id="north")
    storage.initialize()
    storage.initialize()
    return storage


@pytest.fixture
def vectors(store, connect):
    if not connect().execute("SELECT to_regtype('vector') IS NOT NULL").fetchone()[0]:
        pytest.skip("Install vector in the disposable database for semantic and hybrid checks")
    return store


def fact(ref="msg", text="Glacier", sources=()):
    return MemoryRecord(ref, text, "first", {"nested": {"count": 1}}, source_ids=sources)


def test_scope_validation_without_driver():
    with pytest.raises(ValueError, match="tenant_id"):
        NativePostgresStorage(None, tenant_id=".")
    store = NativePostgresStorage(None, tenant_id="north")
    with pytest.raises(ValueError, match="subject_id"):
        with store.workspace("../another"):
            pytest.fail("invalid workspace opened")


def test_keyword_only_schema_and_vector_upgrade(connect):
    db = connect(vectors=False)
    store = NativePostgresStorage(db, tenant_id="north")
    store.initialize()
    with store.workspace("alex"):
        backend = store.backend("alex")
        assert backend.write([fact()], [], True) == (1, 0)
        assert backend.keyword("Glaciers", 2, None, True)[0].reference_id == "msg"
        assert not backend.keyword("Glacier", 2, set())
        with pytest.raises(PostgresCapabilityError, match="pgvector"):
            backend.pending("vectors", None)
    upgraded = NativePostgresStorage(connect(), tenant_id="north")
    upgraded.initialize()
    with upgraded.workspace("alex"):
        assert upgraded.backend("alex").get("msg") == fact()
        if upgraded.backend("alex").lease.vectors:
            assert upgraded.backend("alex").pending("v", None) == [fact()]


def test_sql_ranking_limit_ordering_and_retry(store, connect):
    with store.workspace("alex") as root:
        backend = store.backend("alex")
        items = [fact(str(i)) for i in range(9)]
        assert backend.write(items, [], False) == (9, 0)
        assert backend.write(items[:2], [], False) == (0, 0)
        assert backend.recent(2) == items[::-1][:2]
        with pytest.raises(ValueError):
            backend.write(items[:1], ["4"], True)
        assert backend.get("4") == items[4]
        assert [r.reference_id for r in backend.keyword("Glacier", 2, {"4", "5", "6"})] == [
            "6",
            "5",
        ]
        assert not list(root.rglob("*.sqlite*"))
        assert not list(root.rglob("*.md"))
    db = connect()
    rank = db.execute("""
        SELECT ts_rank(lexical, to_tsquery('simple','glacier'),0)
        FROM native_memory_records WHERE reference_id='8'
    """).fetchone()[0]
    with store.workspace("alex"):
        first = store.backend("alex").keyword("glacier", 1, None)[0]
        assert first.score == pytest.approx(rank / (rank + 0.0027))
    with pytest.raises(RuntimeError, match="closed"):
        backend.get("8")


def test_cascade_and_scoped_tombstones(store, connect):
    south = NativePostgresStorage(connect(), tenant_id="south")
    rows = [
        fact(),
        fact("summary", sources=("msg", "keep")),
        fact("child", sources=("summary",)),
        fact("keep"),
    ]
    for storage, subject_id in ((store, "alex"), (store, "pat"), (south, "alex")):
        with storage.workspace(subject_id):
            storage.backend(subject_id).write(rows, [], False)
    with store.workspace("alex"):
        b = store.backend("alex")
        plan = b.cascade("msg", True)
        assert plan == {"msg": (), "summary": ("msg", "keep"), "child": ("summary",)}
        assert len(b.recent(8)) == 4
        assert b.cascade("msg", False) == plan
        assert b.recent(8) == [fact("keep")]
    with store.workspace("alex"):
        b = store.backend("alex")
        assert b.forgotten(list(plan)) == set(plan)
        for row in (fact(), fact("new", sources=("child",))):
            with pytest.raises(ValueError, match="forgotten"):
                b.write([row], [], False)
    for storage, subject_id in ((store, "pat"), (south, "alex")):
        with storage.workspace(subject_id):
            b = storage.backend(subject_id)
            assert not b.forgotten(list(plan))
            assert b.recent(8) == rows[::-1]


@pytest.mark.parametrize("existing", [False, True])
def test_concurrent_writers_rollback_and_retry(store, connect, existing):
    other = NativePostgresStorage(connect(), tenant_id="north")
    if existing:
        with store.workspace("alex"):
            store.backend("alex").write([fact()], [], False)
    with store.workspace("alex"):
        with other.workspace("alex"):
            other.backend("alex").write([fact(text="Winner")], [], False)
        with pytest.raises(PostgresConflictError):
            store.backend("alex").write([fact(text="Stale")], [], False)
    with store.workspace("alex"):
        b = store.backend("alex")
        assert b.get("msg").text == "Winner"
        b.write([fact(text="Latest")], [], False)
        with other.workspace("alex"), pytest.raises(PostgresConflictError):
            other.backend("alex").write([fact(text="Loser")], [], False)
    with other.workspace("alex"):
        assert other.backend("alex").get("msg").text == "Latest"


def test_savepoint_rollback_and_connection_reuse(store, connect):
    db = connect()
    storage = NativePostgresStorage(db, tenant_id="north")
    db.execute("CREATE TABLE host_updates (event text)")
    with db.transaction(force_rollback=True):
        db.execute("INSERT INTO host_updates VALUES ('before')")
        with pytest.raises(RuntimeError, match="cancel"):
            with storage.workspace("alex"):
                db.execute("INSERT INTO host_updates VALUES ('inside')")
                storage.backend("alex").write([fact()], [], False)
                raise RuntimeError("cancel")
        assert db.execute("SELECT event FROM host_updates").fetchall() == [("before",)]
        with storage.workspace("alex"):
            backend = storage.backend("alex")
            assert backend.get("msg") is None
            backend.write([fact()], [], False)
    assert not db.closed
    with store.workspace("alex"):
        assert not store.backend("alex").recent(1)


def test_vectors_are_scoped_atomic_and_invalidated_by_text(vectors, connect):
    with vectors.workspace("alex"):
        b = vectors.backend("alex")
        first, second = fact(), fact("other", "Ocean")
        b.write([first, second], [], True)
        b.save_vectors("v", [(first, [1.0, 0.0]), (second, [0.0, 1.0])])
        assert b.pending("v", None) == []
        assert b.vector([1.0, 0.0], "v", 1, {"other"})[0].reference_id == "other"
        assert not b.vector([1.0, 0.0], "wrong", 1, None)
        b.write([MemoryRecord("msg", "Glacier", "next")], [], False)
        assert b.pending("v", None) == []
        b.write([fact(text="Forest")], [], False)
        assert b.pending("v", None) == [fact(text="Forest")]
        with pytest.raises(PostgresConflictError):
            b.save_vectors("v", [(first, [1.0, 0.0]), (second, [1.0, 0.0])])
        assert b.vector([0.0, 1.0], "v", 1, None)[0].score == pytest.approx(1)
        b.cascade("other", False)
    assert connect().execute("SELECT count(embedding) FROM native_memory_records").fetchone() == (
        0,
    )


def test_core_uses_sql_without_downloading_archived_notes_or_building_sqlite(store, connect):
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        app.preferences.set("theme", "Cerulean")
        editor = app.subject.memory.curator()
        result = editor.append_daily_note("My trip is called Morningstar.", date="2025-06-11")
        assert not result.after_write_error
        assert "Morningstar" in app.recall("Morningstar", session_id="second").background
    db = connect()
    assert (
        db.execute("SELECT count(*) FROM native_memory_records WHERE corpus='memory'").fetchone()[0]
        >= 2
    )
    with ApplicationMemory.open(
        storage=NativePostgresStorage(db, tenant_id="north"), subject_id="alex"
    ) as app:
        memory = app.subject.memory
        body = app.recall("Morningstar", session_id="second").background
        assert "Cerulean" in body and "Morningstar" in body
        assert not list(memory.workspace.root.rglob("*.md"))
        assert not list(memory.workspace.root.rglob("*.sqlite*"))
        assert not app.recall(
            "Morningstar",
            session_id="second",
            resolver=lambda ids: {},
            include_notes=True,
            include_preferences=True,
        ).background
        assert "Morningstar" in memory.get("memory/2025-06-11.md")["text"]
        memory.curator().append_daily_note("Details for the second day.", date="2025-06-11")
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        text = app.subject.memory.get("memory/2025-06-11.md")["text"]
        assert "Morningstar" in text and "second day" in text
        assert not list(app.subject.memory.workspace.root.rglob("*.sqlite*"))


def test_rollback_covers_core_notes_records_and_preferences(store):
    with pytest.raises(RuntimeError, match="cancel"):
        with ApplicationMemory.open(storage=store, subject_id="alex") as app:
            app.records.insert_many([fact()])
            app.preferences.set("theme", "Cerulean")
            app.subject.memory.curator().append_daily_note("Glacier")
            raise RuntimeError("cancel")
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        assert not app.recall("Glacier", session_id="second").background
        assert app.preferences.get("theme") is None


class Provider:
    provider_id = "test"
    model = "landscapes"
    output_dimensions = 2

    def __init__(self):
        self.docs = []
        self.queries = []

    def embed_documents(self, texts):
        self.docs.extend(texts)
        return [[1.0, 0.0] if "Glacier" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return [1.0, 0.0]


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_short_lived_workers_reuse_vectors_and_recheck_access(vectors, connect, mode):
    provider = Provider()

    def worker():
        return ApplicationMemory.open(
            storage=NativePostgresStorage(connect(), tenant_id="north"),
            subject_id="alex",
            embedding_provider=provider,
            search_mode=mode,
        )

    options = dict(session_id="second", strict_min_score=True, min_score=0.6)
    with worker() as app:
        app.records.insert_many([fact(), fact("denied", "Glacier denied")])
        assert not provider.docs
        result = app.recall("ice sheet", resolver=lambda ids: {"msg": "Glacier"}, **options)
        assert result.selected_ids == ("msg",)
        assert provider.docs == ["Glacier"]
    with worker() as app:
        result = app.recall("ice sheet", allowed_ids={"msg"}, **options)
        assert result.selected_ids == ("msg",)
        assert not app.recall("ice sheet", resolver=lambda ids: {}, **options).background
        assert provider.docs == ["Glacier"]
        with app.session(session_id="closed", private=True) as private:
            before = list(provider.queries)
            assert not private.recall("ice sheet").background
            assert provider.queries == before
    with worker() as app:
        assert app.records.sync([fact(text="Glacier edited")], allowed_ids={"msg"}).embedded == 1
        assert app.records.sync([fact(text="Glacier edited")], allowed_ids={"msg"}).embedded == 0
        assert app.records.sync(deletes=["denied"]).embedded == 0
        assert provider.docs == ["Glacier", "Glacier edited"]
        provider.model = "new"
        assert app.records.sync().embedded == 1
        assert app.records.sync(rebuild=True).embedded == 1


def test_core_semantic_search_reuses_native_embeddings(vectors):
    provider = Provider()

    def worker():
        return ApplicationMemory.open(
            storage=vectors, subject_id="alex", embedding_provider=provider, search_mode="hybrid"
        )

    with worker() as app:
        app.preferences.set("private", "Never embed my profile.")
        app.subject.memory.curator().append_daily_note("Glacier")
        result = app.recall("ice sheet", session_id="second", include_notes=True)
        assert "Glacier" in result.background
        assert len(provider.docs) == 1
    with worker() as app:
        assert (
            "Glacier" in app.recall("ice sheet", session_id="third", include_notes=True).background
        )
        assert len(provider.docs) == 1
        assert not list(app.subject.memory.workspace.root.rglob("*.md"))


def test_missing_vector_capability_is_explicit(connect):
    storage = NativePostgresStorage(connect(vectors=False), tenant_id="north")
    storage.initialize()
    options = dict(
        storage=storage, subject_id="alex", embedding_provider=Provider(), search_mode="hybrid"
    )
    with pytest.raises(PostgresCapabilityError, match="pgvector"):
        with ApplicationMemory.open(**options):
            pytest.fail("Missing extension was silently ignored")
    with ApplicationMemory.open(**options, embedding_fallback="keyword") as app:
        app.records.upsert_many([fact()])
        assert app.recall("Glacier", session_id="second").selected_ids == ("msg",)
        assert not list(app.subject.memory.workspace.root.rglob("*.sqlite*"))


def _seed_legacy(db):
    import sqlite3
    from contextlib import closing

    original = PostgresStorage(db, tenant_id="north")
    original.initialize()
    with original.workspace("alex") as root:
        folder = root / "subjects" / "alex"
        (folder / "memory").mkdir()
        (folder / "memory" / "2025-01-02.md").write_text("First snowfall")
        (folder / ".application").mkdir()
        # Build the actual two-table 0.4.0 format, without modern sources or vectors.
        with (
            closing(sqlite3.connect(folder / ".application" / "records.sqlite3")) as records,
            records,
        ):
            records.executescript("""
                CREATE TABLE records(seq INTEGER PRIMARY KEY, reference_id TEXT NOT NULL UNIQUE,
                        session_id TEXT NOT NULL, metadata TEXT NOT NULL);
                CREATE VIRTUAL TABLE record_text USING fts5(text);
                INSERT INTO records VALUES(1,'msg','first','{"nested":{"count":1}}');
                INSERT INTO records VALUES(2,'ocean','second','{}');
                INSERT INTO record_text(rowid,text) VALUES(1,'Glacier'),(2,'Sea');
            """)
    return original


def test_snapshot_dry_run_import_verify_and_rollback(store, connect):
    db = connect()
    original = _seed_legacy(db)
    preview = store.migrate_snapshot("alex")
    assert (preview.records, preview.files, preview.chunks, preview.migration_id) == (2, 1, 1, None)
    assert db.execute("SELECT count(*) FROM native_memory_subjects").fetchone() == (0,)
    report = store.migrate_snapshot("alex", dry_run=False)
    assert report.migration_id
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        assert app.records.recent() == [MemoryRecord("ocean", "Sea", "second"), fact()]
        assert "snowfall" in app.recall("snowfall", session_id="third").background
    assert db.execute("SELECT path FROM native_memory_files").fetchall() == [
        ("memory/2025-01-02.md",)
    ]
    with pytest.raises(PostgresConflictError):
        store.migrate_snapshot("alex", dry_run=False)
    with pytest.raises(PostgresConflictError):
        store.rollback_migration("alex", uuid4())
    store.rollback_migration("alex", report.migration_id)
    assert db.execute("SELECT count(*) FROM native_memory_records").fetchone() == (0,)
    with ApplicationMemory.open(storage=original, subject_id="alex") as app:
        assert app.records.get("msg") == fact()
        assert app.records.get("ocean").text == "Sea"


@pytest.mark.parametrize("modified", ["native", "snapshot"])
def test_migration_rollback_refuses_to_discard_later_edits(store, connect, modified):
    source = _seed_legacy(connect())
    report = store.migrate_snapshot("alex", dry_run=False)
    with ApplicationMemory.open(
        storage=source if modified == "snapshot" else store, subject_id="alex"
    ) as app:
        app.records.upsert_many([fact(text="Edited")])
    with pytest.raises(PostgresConflictError):
        store.rollback_migration("alex", report.migration_id)
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        assert app.records.get("msg").text == ("Edited" if modified == "native" else "Glacier")


def test_migration_rolls_back_partial_import_on_database_failure(store, connect):
    import psycopg

    db = connect()
    _seed_legacy(db)
    db.execute("ALTER TABLE native_memory_files ADD CHECK (length(content)=0)")
    with pytest.raises(psycopg.errors.CheckViolation):
        store.migrate_snapshot("alex", dry_run=False)
    for table in ("native_memory_subjects", "native_memory_records", "native_memory_files"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    assert store.migrate_snapshot("alex").records == 2


def test_migration_keeps_lineage_and_prior_tombstones(store, connect):
    import sqlite3
    from contextlib import closing

    original = PostgresStorage(connect(), tenant_id="north")
    original.initialize()
    with ApplicationMemory.open(storage=original, subject_id="reader") as app:
        app.records.insert_many([fact(), fact("child", sources=["msg"])])
        path = app.subject.memory.workspace.root / ".application" / "records.sqlite3"
        with closing(sqlite3.connect(path)) as records, records:
            records.execute("INSERT INTO forgotten VALUES ('retired','retired','[]')")
    result = store.migrate_snapshot("reader", dry_run=False)
    assert result.forgotten == 1
    with ApplicationMemory.open(storage=store, subject_id="reader") as app:
        assert app.records.get("child").source_ids == ("msg",)
        with pytest.raises(ValueError, match="forgotten"):
            app.records.insert_many([fact("retired")])


def test_versioned_schema_upgrade_and_future_version_failure(connect):
    from memory_remains.application.native import _SCHEMA

    db = connect()
    db.execute(
        "CREATE TABLE native_memory_schema (singleton boolean PRIMARY KEY DEFAULT true,version integer)"
    )
    db.execute("INSERT INTO native_memory_schema VALUES (true,1)")
    db.execute(_SCHEMA[0])
    db.execute("INSERT INTO native_memory_subjects VALUES ('north','alex',gen_random_uuid())")
    db.execute("""INSERT INTO native_memory_records
                  (tenant_id,subject_id,corpus,reference_id,session_id,body,metadata,lexical)
                  VALUES ('north','alex','records','old','first','Glacier','{}',to_tsvector('simple','Glacier'))""")
    storage = NativePostgresStorage(db, tenant_id="north")
    storage.initialize()
    with storage.workspace("alex"):
        result = storage.backend("alex").keyword("Glacier", 1, None)
        assert result[0].reference_id == "old" and not result[0].source_ids
    db.execute("UPDATE native_memory_schema SET version=1000000")
    with pytest.raises(PostgresCapabilityError, match="Unsupported"):
        storage.initialize()
    with pytest.raises(PostgresCapabilityError, match="Mismatched"):
        with storage.workspace("alex"):
            pytest.fail("future schema accepted")


def test_checked_out_connection_pool_workers(store, connect):
    pool = pytest.importorskip("psycopg_pool")
    from psycopg import sql

    schema = connect().execute("SELECT current_schema()").fetchone()[0]
    dsn = os.environ["MEMORY_REMAINS_TEST_POSTGRES_DSN"]
    with pool.ConnectionPool(dsn, min_size=1, max_size=1) as connections:
        for index in range(3):
            with connections.connection() as db:
                db.execute(
                    sql.SQL("SET LOCAL search_path TO {},public").format(sql.Identifier(schema))
                )
                storage = NativePostgresStorage(db, tenant_id="north")
                with ApplicationMemory.open(storage=storage, subject_id="alex") as app:
                    if index == 0:
                        app.records.insert_many([fact()])
                    assert app.recall("Glacier", session_id="other").selected_ids == ("msg",)
                assert not db.closed


def test_native_profile_history_is_hidden_and_deletions_remove_index_rows(store, connect):
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        app.preferences.set("name", "Willow", source_ids=("old",))
        app.preferences.set("name", "Cedar", source_ids=("new",))
        assert not app.subject.memory.search("Willow")["results"]
        assert app.subject.memory.search("Cedar")["results"][0]["path"] == "USER.md"
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        assert app.preferences.sources("name") == ("new",)
        assert app.preferences.purge_sources(["old"]) == ("name",)
        assert app.preferences.remove("name", purge_history=True).changed
    db = connect()
    assert not db.execute(
        "SELECT 1 FROM native_memory_records WHERE body LIKE '%Willow%' OR body LIKE '%Cedar%'"
    ).fetchall()
    assert not db.execute(
        "SELECT 1 FROM native_memory_files WHERE convert_from(content,'UTF8') LIKE '%Cedar%'"
    ).fetchall()


def test_lexical_rebuild_is_batched_and_scoped(store, connect):
    rows = [fact(str(i), f"Glacier record {i}") for i in range(270)]
    for subject in ("alex", "pat"):
        with store.workspace(subject):
            store.backend(subject).write(rows, [], False)
    db = connect()
    db.execute("UPDATE native_memory_records SET lexical = ''::tsvector")
    with store.workspace("alex"):
        backend = store.backend("alex")
        assert not backend.keyword("glacier", 300, None)
        backend.rebuild()
        assert len(backend.keyword("glacier", 300, None)) == 270
        assert backend.recent(1) == rows[-1:]
    with store.workspace("pat"):
        assert not store.backend("pat").keyword("glacier", 300, None)


def test_missing_schema_provides_setup_guidance(connect):
    storage = NativePostgresStorage(connect(vectors=False), tenant_id="north")
    with pytest.raises(PostgresCapabilityError, match="initialize"):
        with storage.workspace("alex"):
            pytest.fail("missing schema accepted")


def test_migration_cannot_reparent_an_evicted_root(store, connect):
    original = PostgresStorage(connect(), tenant_id="north")
    original.initialize()
    with ApplicationMemory.open(storage=original, subject_id="reader") as app:
        app.records.insert_many([fact("a"), fact("b"), fact("c", sources=["b"])])
        app.records.remove("b")
    store.migrate_snapshot("reader", dry_run=False)
    with ApplicationMemory.open(storage=store, subject_id="reader") as app:
        with pytest.raises(ValueError, match="lineage"):
            app.records.upsert_many([fact("b", sources=["a"])])
        assert app.forget(reference_id="b").deleted == ("c",)


def test_authorized_snapshot_preserves_vectors_and_retired_ancestors(vectors):
    from memory_remains.application import BatchEmbeddingProvider

    encoded = []

    def encode(texts):
        encoded.extend(texts)
        return [[1.0, 0.0] for _ in texts]

    provider = BatchEmbeddingProvider(encode, "local", 2)
    rows = [
        fact("revision", "Pine revised", sources=["note"]),
        fact("note", "Pine note", sources=["tree"]),
        fact("tree", "Pine tree"),
        fact("keep", "Pine cones"),
    ]

    def archive():
        return ApplicationMemory.open(
            storage=vectors,
            subject_id="reader",
            search_mode="hybrid",
            embedding_provider=provider,
        )

    options = dict(records=rows, session_id="current", min_score=0.6, keyword_min_score=0)
    with archive() as app:
        selected = app.recall_authorized("pine", **options)
        assert [row.reference_id for row in selected] == ["keep", "tree", "note", "revision"]
        assert set(selected[-1].source_ids) == {"tree", "note"}
        assert encoded == [r.text for r in reversed(rows)] + ["pine"]
        encoded.clear()
    with archive() as app:
        app.forget_many(reference_ids=["tree", "never-indexed"])
    with archive() as app:
        assert app.recall_authorized("pine", **options) == (rows[-1],)
        assert encoded == ["pine"]
        assert app.records.recent() == [rows[-1]]
        assert app.records.forgotten(["tree", "note", "revision", "never-indexed"]) == {
            "tree",
            "note",
            "revision",
            "never-indexed",
        }
