"""A damaged provenance record must never promote an untrusted note to agent trust."""

from contextlib import closing
import json
import sqlite3

import pytest

from memory_remains.bootstrap.classification import classify_workspace_memory_paths
from memory_remains.client import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.daily_ingestion import (
    DAILY_INGESTION_STATE_RELATIVE_PATH,
    ingest_daily_memory_signals,
)
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.promotion import run_short_term_promotion
from memory_remains.consolidation.store import recall_store_path
from memory_remains.flags import FeatureFlags

NOW = 1_790_375_400_000
DAILY = "memory/2026-09-25.md"
TEXT = "- A synthetic fact for a private test workspace."
INVALID = "Invalid memory artifact provenance"


def _sql(store, sql, *args):
    with closing(sqlite3.connect(store.path, isolation_level=None)) as db:
        return db.execute(sql, args).fetchall()


def _snapshot(store):
    return _sql(store, "SELECT store_key, hex(value) FROM memory_artifact_provenance ORDER BY store_key")


def _write(store, root, path=DAILY, *, trusted=False):
    return store.record_write(
        workspace_dir=root, relative_path=path,
        content_before=TEXT if trusted else "", content_after=TEXT,
        origin_class="agent" if trusted else "untrusted", observed_at=NOW, session_id="owner",
    )


def _damage(store, payload):
    if isinstance(payload, dict):
        raw, = _sql(store, "SELECT value FROM memory_artifact_provenance")[0]
        payload = json.dumps({**json.loads(raw), **payload})
    _sql(store, "UPDATE memory_artifact_provenance SET value=CAST(? AS TEXT)", payload)


@pytest.fixture
def store(tmp_path):
    return MemoryArtifactProvenanceStore(tmp_path / "provenance.sqlite")


def _config(tmp_path):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / DAILY).write_text(TEXT, encoding="utf-8")
    return MemoryConfig(root, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False))


def _ingest(config, store):
    ingest_daily_memory_signals(
        config=config, now_ms=NOW, lookback_days=14, limit=5, timezone="UTC", provenance=store,
    )


@pytest.mark.parametrize("bad", ['{"private":"do not log"', b'\xff', '{"x": NaN}'])
@pytest.mark.parametrize("action", ["list", "write", "restore", "remove", "clear"])
def test_unreadable_record_survives_reopen_and_failed_operation(tmp_path, store, bad, action):
    rollback = _write(store, tmp_path)
    if action == "restore":
        rollback = _write(store, tmp_path, trusted=True)
    _damage(store, bad)
    before = _snapshot(store)
    reopened = MemoryArtifactProvenanceStore(store.path)
    with pytest.raises(ValueError, match=INVALID) as raised:
        if action == "list":
            reopened.list(tmp_path)
        elif action == "write":
            _write(reopened, tmp_path, trusted=True)
        elif action == "clear":
            reopened.clear(workspace_dir=tmp_path, relative_path=DAILY, content_before=TEXT)
        else:
            rollback()
    assert "private" not in str(raised.value)
    assert _snapshot(store) == before


@pytest.mark.parametrize("bad", ["{", b'\xff', '{"version":2}'])
def test_damaged_foreign_workspace_does_not_block_selected_records(store, tmp_path, bad):
    _write(store, tmp_path / "other")
    _damage(store, bad)
    root = tmp_path / "selected"
    _write(store, root)
    before = _snapshot(store)
    [(path, record)] = MemoryArtifactProvenanceStore(store.path).list(root)
    assert path == DAILY and record.origin_class == "untrusted"
    assert _snapshot(store) == before


@pytest.mark.parametrize("bad", [
    "{", "null", "{}", {"version": True}, {"version": 2}, {"workspaceKey": "foreign"},
    {"relativePath": "MEMORY.md"}, {"originClass": "invalid"}, {"reservationId": ""},
    {"observedAt": 2**53}, {"observedAt": False}, {"fileHash": "b" * 64 + "\n"},
    {"extra": float("nan")}, {"sessionId": ["owner"]},
])
def test_ingest_never_publishes_or_checkpoints_unverifiable_trust(store, tmp_path, bad):
    config = _config(tmp_path)
    root = config.workspace_dir
    _write(store, root)
    [(saved,)] = _sql(store, "SELECT value FROM memory_artifact_provenance")
    _damage(store, bad)
    before = _snapshot(store)
    with pytest.raises(ValueError, match=INVALID):
        _ingest(config, MemoryArtifactProvenanceStore(store.path))
    assert _snapshot(store) == before
    assert not recall_store_path(root).exists()
    assert not (root / DAILY_INGESTION_STATE_RELATIVE_PATH).exists()
    _sql(store, "UPDATE memory_artifact_provenance SET value=?", saved)
    _ingest(config, MemoryArtifactProvenanceStore(store.path))
    entries = json.loads(recall_store_path(root).read_text())["entries"].values()
    assert [entry["provenance"]["originClass"] for entry in entries] == ["untrusted"]


@pytest.mark.parametrize("action", ["write", "rollback", "clear"])
def test_well_formed_but_misaddressed_records_are_never_replaced(store, tmp_path, action):
    rollback = _write(store, tmp_path)
    _damage(store, {"workspaceKey": "foreign"})
    before = _snapshot(store)
    with pytest.raises(ValueError, match=INVALID):
        if action == "write":
            _write(store, tmp_path, trusted=True)
        elif action == "clear":
            store.clear(workspace_dir=tmp_path, relative_path=DAILY, content_before=TEXT)
        else:
            rollback()
    assert _snapshot(store) == before


@pytest.mark.parametrize("action", ["promotion", "preview", "forget", "bootstrap", "project"])
def test_unverifiable_workspace_trust_cannot_publish_or_delete(store, tmp_path, action):
    config = _config(tmp_path)
    root = config.workspace_dir
    note = root / "MEMORY.md"
    note.write_text(TEXT, encoding="utf-8")
    _write(store, root, "MEMORY.md")
    _damage(store, "{}")
    before = _snapshot(store)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
    with Memory.from_workspace(
        root, config=config, initialize=False, reindex=False, artifact_provenance=store,
    ) as memory:
        # Ordinary indexing retains its existing permissive read contract.
        assert memory.store.reindex(memory.workspace) == 2
        with pytest.raises(ValueError, match=INVALID):
            if action == "promotion":
                run_short_term_promotion(
                    config=config, store=memory.store, now_ms=NOW, timezone="UTC", artifact_provenance=store,
                )
            elif action == "bootstrap":
                classify_workspace_memory_paths(root, ["MEMORY.md"], artifact_provenance=store)
            elif action == "project":
                memory.store.project_memory_candidates({"current"})
            else:
                forget_memory_entries(
                    config=config, agent_id="main", session_ids=["owner"], origins=ledger,
                    artifact_provenance=store, now_ms=NOW, dry_run=action == "preview",
                )
    assert ledger.list_session_tombstones("main") == []
    assert _snapshot(store) == before
    assert note.read_text() == TEXT and (root / DAILY).read_text() == TEXT


@pytest.mark.parametrize("relative", [DAILY, "users/person/USER.md", "users/person/USER.md\n"])
def test_valid_integral_metadata_and_legacy_keys_survive_reload(store, tmp_path, relative):
    _write(store, tmp_path, relative)
    _damage(store, {"version": 1.0, "observedAt": -12.0})
    before = _snapshot(store)
    [(path, record)] = MemoryArtifactProvenanceStore(store.path).list(tmp_path)
    assert (path, record.origin_class, record.observed_at) == (relative, "untrusted", -12)
    undo = _write(store, tmp_path, relative, trusted=True)
    assert store.read(workspace_dir=tmp_path, relative_path=relative).origin_class == "untrusted"
    undo()
    assert _snapshot(store) == before


@pytest.mark.parametrize("origin", ["agent", "untrusted"])
@pytest.mark.parametrize("path", [DAILY, "users/person/USER.md", "users/person/USER.md\n"])
def test_observed_write_never_publishes_over_corrupt_evidence(tmp_path, store, path, origin):
    from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver

    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text(TEXT)
    _write(store, tmp_path, path)
    _damage(store, '{"private":')
    before = _snapshot(store)
    observer = MemoryWriteProvenanceObserver(
        store=store, workspace_dir=tmp_path, mutation_root=tmp_path,
        resolve_origin_class=lambda: origin, now=lambda: NOW,
    )
    with pytest.raises(ValueError, match=INVALID):
        observer.write(
            absolute_path=target, content_before=TEXT, content_after="replacement",
            commit=lambda: target.write_text("replacement"),
        )
    assert target.read_text() == TEXT and _snapshot(store) == before


@pytest.mark.parametrize("existing_database", [False, True])
@pytest.mark.parametrize("action", ["strict-read", "list", "clear", "rollback"])
def test_absent_ledger_cannot_be_recreated_by_validation_or_cleanup(tmp_path, store, existing_database, action):
    if action == "rollback":
        rollback = _write(store, tmp_path)
        store.path.rename(tmp_path / "saved.sqlite")
    if existing_database:
        _sql(store, "CREATE TABLE unrelated(note TEXT)")
        before = store.path.read_bytes()
    if action == "strict-read":
        assert store.read(workspace_dir=tmp_path, relative_path=DAILY, require_valid=True) is None
    elif action == "list":
        assert store.list(tmp_path) == []
    elif action == "clear":
        store.clear(workspace_dir=tmp_path, relative_path=DAILY, content_before=TEXT)
    else:
        rollback()
    if existing_database:
        assert store.path.read_bytes() == before
    else:
        assert not store.path.exists()


def test_missing_record_remains_untracked_for_a_valid_workspace(tmp_path, store):
    config = _config(tmp_path)
    root = config.workspace_dir
    _write(store, root, "users/person/USER.md")
    before = _snapshot(store)
    assert store.read(workspace_dir=root, relative_path=DAILY, require_valid=True) is None
    _ingest(config, store)
    entries = json.loads(recall_store_path(root).read_text())["entries"].values()
    assert [entry["provenance"]["originClass"] for entry in entries] == ["agent"]
    assert _snapshot(store) == before


@pytest.mark.parametrize("field,bad", [
    ("observed_at", 2**53), ("observed_at", -(2**53)), ("observed_at", True),
    ("observed_at", 1.5), ("observed_at", float("nan")),
    ("session_id", ["session"]), ("session_key", {"key": "wrong"}), ("session_id", []),
])
@pytest.mark.parametrize("existing", [False, True])
def test_writer_rejects_metadata_unreadable_by_its_own_trust_checks(tmp_path, store, field, bad, existing):
    if existing:
        _write(store, tmp_path)
        before = _snapshot(store)
    with pytest.raises(ValueError, match=INVALID):
        store.record_write(
            workspace_dir=tmp_path, relative_path=DAILY,
            content_before=TEXT, content_after="later", origin_class="agent",
            **{"observed_at": NOW, field: bad},
        )
    if existing:
        assert _snapshot(store) == before
    else:
        assert not store.path.exists()


@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("change", ["copy", "time", "session", "origin"])
def test_rollback_requires_the_original_database_and_the_whole_record(tmp_path, store, restore, change):
    import shutil

    if restore:
        _write(store, tmp_path)
    undo = _write(store, tmp_path, trusted=True)
    if change == "copy":
        original = tmp_path / "original"
        store.path.rename(original)
        shutil.copyfile(original, store.path)
        assert not original.samefile(store.path)
    else:
        _damage(store, {
            "time": {"observedAt": NOW + 1},
            "session": {"sessionId": "new"},
            "origin": {"originClass": "agent" if restore else "untrusted"},
        }[change])
    before = _snapshot(store)
    undo()
    assert _snapshot(store) == before


def test_case_variant_of_sqlite_table_keeps_the_original_quarantine(store, tmp_path):
    _write(store, tmp_path)
    _sql(store, "ALTER TABLE memory_artifact_provenance RENAME TO interim")
    _sql(store, "ALTER TABLE interim RENAME TO MEMORY_ARTIFACT_PROVENANCE")
    before = _snapshot(store)
    row = store.read(workspace_dir=tmp_path, relative_path=DAILY, require_valid=True)
    assert row.origin_class == "untrusted"
    assert store.list(tmp_path, require_valid=True) == [(DAILY, row)]
    assert _snapshot(store) == before


@pytest.mark.parametrize("action", ["read", "list", "clear", "write"])
def test_replaced_table_cannot_masquerade_as_absent(store, tmp_path, action):
    _write(store, tmp_path)
    _sql(store, "ALTER TABLE memory_artifact_provenance RENAME TO saved")
    _sql(store, "CREATE VIEW memory_artifact_provenance AS SELECT * FROM saved WHERE 0")
    with pytest.raises(ValueError, match=INVALID):
        if action == "read":
            store.read(workspace_dir=tmp_path, relative_path=DAILY, require_valid=True)
        elif action == "list":
            store.list(tmp_path, require_valid=True)
        elif action == "write":
            _write(store, tmp_path, trusted=True)
        else:
            store.clear(workspace_dir=tmp_path, relative_path=DAILY, content_before=TEXT)
    assert _sql(store, "SELECT COUNT(*) FROM saved") == [(1,)]


@pytest.mark.parametrize("payload", ["null", "blob"])
@pytest.mark.parametrize("action", ["strict-read", "list", "write", "rollback", "clear"])
def test_legacy_non_text_value_is_not_a_missing_record(store, tmp_path, payload, action):
    rollback = _write(store, tmp_path)
    [(key, raw)] = _sql(store, "SELECT store_key, value FROM memory_artifact_provenance")
    _sql(store, "ALTER TABLE memory_artifact_provenance RENAME TO original")
    _sql(store, "CREATE TABLE memory_artifact_provenance(store_key TEXT PRIMARY KEY, value)")
    damaged = raw.encode("utf-16") if payload == "blob" else None
    _sql(store, "INSERT INTO memory_artifact_provenance VALUES (?, ?)", key, damaged)
    before = _snapshot(store)
    with pytest.raises(ValueError, match=INVALID):
        if action == "strict-read":
            store.read(workspace_dir=tmp_path, relative_path=DAILY, require_valid=True)
        elif action == "list":
            store.list(tmp_path)
        elif action == "write":
            _write(store, tmp_path, trusted=True)
        elif action == "rollback":
            rollback()
        else:
            store.clear(workspace_dir=tmp_path, relative_path=DAILY, content_before=TEXT)
    assert _snapshot(store) == before
