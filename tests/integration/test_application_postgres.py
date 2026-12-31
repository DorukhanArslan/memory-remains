"""Offline snapshot checks and isolated, opt-in PostgreSQL integration tests."""

from contextlib import ExitStack
import os
import sys
from uuid import uuid4

import pytest

from memory_remains.live import SubjectMemory


@pytest.mark.parametrize("bad", ["", ".", "..", "../outside", "/tmp/example", "a\\b", "\x00", " "])
def test_invalid_scope_is_rejected_before_database_access(bad):
    from memory_remains.application.postgres import PostgresStorage

    with pytest.raises(ValueError, match="tenant_id"):
        PostgresStorage(None, tenant_id=bad)
    storage = PostgresStorage(None, tenant_id="team")
    with pytest.raises(ValueError, match="subject_id"):
        with storage.workspace(bad):
            pytest.fail("Invalid subject opened")


def test_snapshot_limits_state_to_durable_subject_files(tmp_path):
    from memory_remains.application.postgres import _snapshot

    durable = [
        "USER.md",
        "MEMORY.md",
        "PROACTIVE_PREFERENCES.md",
        "DREAMS.md",
        "memory/2026-01-01.md",
        "memory/dreaming/light/2026-01-01.md",
        "memory/.dreams/daily-ingestion.json",
        "memory/.dreams/phase-signals.json",
        "memory/.dreams/short-term-recall.json",
        "memory/.dreams/consolidation-preimages.json",
        ".application/records.sqlite3",
    ]
    for name in durable + [
        ".env",
        ".memory-remains/main.sqlite",
        "trace.jsonl",
        "memory/.dreams/automatic.lock",
        "memory/.dreams/unrelated.json",
        ".application/temporary.sqlite3",
        "notes.tmp",
    ]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"content")
    assert set(_snapshot(tmp_path)) == set(durable)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "parent", "journal"])
def test_snapshot_refuses_linked_or_incomplete_state(tmp_path, kind):
    from memory_remains.application.postgres import _snapshot

    root = tmp_path / "subject"
    root.mkdir()
    external = tmp_path / "outside"
    external.write_bytes(b"private")
    if kind == "symlink":
        (root / "USER.md").symlink_to(external)
    elif kind == "hardlink":
        (root / "MEMORY.md").hardlink_to(external)
    elif kind == "parent":
        (root / "memory").symlink_to(tmp_path, target_is_directory=True)
    else:
        (root / ".application").mkdir()
        (root / ".application/records.sqlite3-wal").write_bytes(b"pending")
    with pytest.raises(ValueError):
        _snapshot(root)


def test_casing_changes_cannot_silently_delete_notes(tmp_path):
    from memory_remains.application.postgres import _snapshot

    (tmp_path / "dreams.md").write_text("Legacy diary")
    assert set(_snapshot(tmp_path)) == {"dreams.md"}
    (tmp_path / "user.md").write_text("Unexpected spelling")
    with pytest.raises(ValueError, match="case"):
        _snapshot(tmp_path)


def test_missing_driver_explains_optional_install(monkeypatch):
    from memory_remains.application.postgres import PostgresStorage

    monkeypatch.setitem(sys.modules, "psycopg.rows", None)
    with pytest.raises(ImportError, match=r"memory-remains\[postgres\]"):
        with PostgresStorage(None, tenant_id="north").workspace("alex"):
            pytest.fail("Opened workspace without driver")


@pytest.fixture
def connections():
    dsn = os.environ.get("MEMORY_REMAINS_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set MEMORY_REMAINS_TEST_POSTGRES_DSN to use a disposable test database")
    import psycopg
    from psycopg import sql

    schema = sql.Identifier(f"mr_test_{uuid4().hex}")
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            with ExitStack() as stack:

                def connect():
                    conn = stack.enter_context(psycopg.connect(dsn, autocommit=True))
                    conn.execute(sql.SQL("SET search_path TO {}").format(schema))
                    return conn

                yield connect
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def store(connections):
    from memory_remains.application.postgres import PostgresStorage

    storage = PostgresStorage(connections(), tenant_id="north")
    storage.initialize()
    storage.initialize()
    return storage


def test_round_trip_real_subject_and_rebuild_index(store):
    from memory_remains.application.records import RecordStore

    with store.workspace("alex") as root:
        folder = root / "subjects/alex"
        with SubjectMemory.open(workspace_dir=root, subject_id="alex", dreaming=True) as subject:
            curator = subject.memory.curator()
            curator.upsert_user_directive("Prefer concise answers.")
            curator.append_daily_note("My project is called Morningstar.")
        notes = list((folder / "memory").glob("*.md"))
        assert len(notes) == 1
        mtime = notes[0].stat().st_mtime_ns
        assert (folder / "memory/.dreams/daily-ingestion.json").is_file()
        RecordStore(folder).remember("Morningstar", reference_id="turn-1", session_id="first")
    assert not root.exists()
    with store.workspace("alex") as restored:
        folder = restored / "subjects/alex"
        assert not (folder / ".memory-remains").exists()
        assert "concise" in (folder / "USER.md").read_text()
        assert (folder / "memory" / notes[0].name).stat().st_mtime_ns == mtime
        assert (folder / "memory/.dreams/daily-ingestion.json").is_file()
        assert RecordStore(folder).search("Morningstar")[0].reference_id == "turn-1"
        with SubjectMemory.open(workspace_dir=restored, subject_id="alex") as subject:
            assert subject.memory.search("Morningstar")["results"]


def test_tenants_subjects_deletion_and_unmodified_files(store, connections):
    from memory_remains.application.postgres import PostgresStorage

    with store.workspace("alex") as root:
        (root / "subjects/alex/USER.md").write_text("First")
        (root / "subjects/alex/MEMORY.md").write_text("Keep")
    other = PostgresStorage(connections(), tenant_id="south")
    with other.workspace("alex") as root:
        assert not (root / "subjects/alex/USER.md").exists()
    with store.workspace("pat") as root:
        assert not (root / "subjects/pat/USER.md").exists()

    conn = connections()

    def rows():
        return dict(conn.execute("SELECT path, xmin::text FROM application_memory_files"))

    original = rows()
    with store.workspace("alex") as root:
        (root / "subjects/alex/USER.md").unlink()
    assert rows() == {"MEMORY.md": original["MEMORY.md"]}
    with store.workspace("alex") as root:
        assert not (root / "subjects/alex/USER.md").exists()


def test_exception_discards_changes_and_preserves_outer_transaction(connections):
    from memory_remains.application.postgres import PostgresStorage

    conn = connections()
    storage = PostgresStorage(conn, tenant_id="north")
    storage.initialize()
    conn.execute("CREATE TABLE host_turns (message text)")
    with conn.transaction(force_rollback=True):
        conn.execute("INSERT INTO host_turns VALUES ('outer')")
        with pytest.raises(RuntimeError, match="cancel"):
            with storage.workspace("pat") as root:
                conn.execute("INSERT INTO host_turns VALUES ('discard')")
                (root / "subjects/pat/USER.md").write_text("Private")
                raise RuntimeError("cancel")
        assert not root.exists()
        assert conn.execute("SELECT * FROM host_turns").fetchall() == [("outer",)]
        with storage.workspace("pat") as root:
            assert not (root / "subjects/pat/USER.md").exists()
            (root / "subjects/pat/USER.md").write_text("Pending")
        with storage.workspace("pat") as root:
            assert (root / "subjects/pat/USER.md").read_text() == "Pending"
    assert conn.execute("SELECT * FROM host_turns").fetchall() == []
    with storage.workspace("pat") as root:
        assert not (root / "subjects/pat/USER.md").exists()


@pytest.mark.parametrize("existing", [False, True])
def test_first_write_and_update_conflicts_do_not_overwrite(store, connections, existing):
    from memory_remains.application.postgres import PostgresConflictError, PostgresStorage

    if existing:
        with store.workspace("alex") as root:
            (root / "subjects/alex/USER.md").write_text("Original")
    other = PostgresStorage(connections(), tenant_id="north")
    with pytest.raises(PostgresConflictError):
        with store.workspace("alex") as stale:
            with other.workspace("alex") as recent:
                (recent / "subjects/alex/USER.md").write_text("New")
            (stale / "subjects/alex/USER.md").write_text("Stale")
    with store.workspace("alex") as root:
        assert (root / "subjects/alex/USER.md").read_text() == "New"


def test_rejects_unexpected_path_from_database(store, connections):
    with store.workspace("alex") as root:
        (root / "subjects/alex/USER.md").write_text("Private")
    connections().execute("UPDATE application_memory_files SET path = '../other/USER.md'")
    with pytest.raises(ValueError):
        with store.workspace("alex"):
            pytest.fail("Unsafe path restored")


def test_duplicate_diary_spellings_are_rejected_on_every_filesystem(store, connections):
    with store.workspace("alex") as root:
        (root / "subjects/alex/DREAMS.md").write_text("First")
    connections().execute("""
        INSERT INTO application_memory_files
        SELECT tenant_id, subject_id, 'dreams.md', modified_ns, content
        FROM application_memory_files
    """)
    with pytest.raises(ValueError, match="case"):
        with store.workspace("alex"):
            pytest.fail("Ambiguous diary restored")


def test_application_round_trip_and_rollback(store):
    from memory_remains.application import ApplicationMemory

    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        app.preferences.set("units", "metric")
        app.remember("Trip to Greenland", session_id="first", reference_id="travel")
    with pytest.raises(RuntimeError, match="cancel"):
        with ApplicationMemory.open(storage=store, subject_id="alex") as app:
            app.preferences.set("units", "imperial")
            app.records.remove("travel")
            raise RuntimeError("cancel")
    with ApplicationMemory.open(storage=store, subject_id="alex") as app:
        recalled = app.recall("Greenland", session_id="next")
        assert recalled.selected_ids == ("travel",)
        assert "metric" in recalled.background
        assert "imperial" not in recalled.background
