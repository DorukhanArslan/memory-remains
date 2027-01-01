"""PostgreSQL integration checks. Never read DATABASE_URL or use production fixtures."""

from contextlib import ExitStack
import os
from uuid import uuid4

import pytest

from memory_remains.application import MemoryRecord, PostgresConflictError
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
