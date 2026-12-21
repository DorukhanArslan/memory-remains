"""Forget purges the stale projection of a generated archive without selecting its owner."""
from contextlib import closing
from dataclasses import replace
import sqlite3
import sys

import pytest

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.consolidation import forget
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.session_ingestion import SessionCorpusEntry
from memory_remains.index.identity import INDEX_ARCHIVE_OWNERS_TABLE, INDEX_SOURCES_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore

STAMP = "2026-08-26T10-00-00.000Z"
FIRST = (
    b'{"type":"message","message":{"role":"user","content":"A private violet observation."}}\n'
    b'{"type":"message","message":{"role":"assistant","content":['
    b'{"type":"toolCall","name":"write","arguments":{"path":"USER.md"}}]}}\n'
)
LATE = b'{"type":"session","sessionKey":"agent:main:dreaming-narrative-memory-core-v2-light-orphan"}\n'


def _compress(raw):
    if sys.version_info >= (3, 14):
        from compression import zstd
        return zstd.compress(raw)
    import zstandard
    return zstandard.ZstdCompressor().compress(raw)


def _index(store, path, *, owner=None, source="sessions", key="archive"):
    with closing(store.connect()) as db, db:
        db.execute(
            "INSERT INTO chunks(id,path,source,text,start_line,end_line,embedding) "
            "VALUES (?,?,?,'violet',1,1,'[1,0]')", (key, path, source),
        )
        db.execute("INSERT INTO chunks_fts VALUES (?, 'violet')", (key,))
        db.execute("INSERT INTO paths_fts VALUES (?,?)", (path, source))
        db.execute(
            f"INSERT INTO {INDEX_SOURCES_TABLE} VALUES (?,?,'historical',1,1,1)", (source, path),
        )
        if owner is not None:
            db.execute(f"INSERT INTO {INDEX_ARCHIVE_OWNERS_TABLE} VALUES (?,?,?)", (source, path, owner))


def _hits(store):
    with closing(store.connect()) as db:
        return [row[0] for row in db.execute("SELECT id FROM chunks_fts WHERE chunks_fts MATCH 'violet' ORDER BY id")]


def _fixture(root, *, name=None, payload=FIRST + LATE, session="archive"):
    folder = root / "agents/main/sessions"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (name or f"archive.jsonl.deleted.{STAMP}.zst")
    target.write_bytes(_compress(payload) if target.name.endswith(".zst") else payload)
    row = SessionCorpusEntry(
        "main", session, str(target), session_kind="unknown", artifact_kind="archive-artifact",
    )
    config = MemoryConfig(root, store_path=root / "index.sqlite", flags=FeatureFlags(vector_search=False))
    store = SQLiteMemoryStore(config, None)
    ledger = MemoryEntryOriginLedger(lambda agent: root / f"{agent}.sqlite")
    options = dict(
        config=config, origins=ledger, agent_id="main", store=store, corpus_entries=lambda _: [row],
        hook_sources=["gmail"],
        instances=[forget.SessionInstance("main", "target", "agent:main:target", 1, hook_external_content_source="gmail")],
    )
    return target, row, options


@pytest.mark.parametrize("reason", ["reset", "deleted"])
@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("generated", [False, True])
def test_late_archive_identity_retires_only_generated_projections(tmp_path, reason, compressed, generated):
    name = f"archive.jsonl.{reason}.{STAMP}" + (".zst" if compressed else "")
    path, _, options = _fixture(tmp_path, name=name, payload=FIRST + (LATE if generated else b""))
    source_bytes = path.read_bytes()
    store = options["store"]
    _index(store, f"sessions/main/{name}")
    _index(store, "sessions/main/target.jsonl", key="target")
    _index(store, "sessions/main/control.jsonl", key="control")
    preview = forget.forget_memory_entries(**options, dry_run=True)
    assert _hits(store) == ["archive", "control", "target"]
    assert not options["origins"].list_session_tombstones("main")
    report = forget.forget_memory_entries(**options)
    assert report.to_json() == {**preview.to_json(), "dryRun": False}
    assert report.curated_writes == [] and report.session_ids == ["target"]
    expected = 2 if generated else 1
    assert report.artifacts["indexSources"] == report.artifacts["indexChunks"] == expected
    assert report.artifacts["ftsRows"] == expected
    reopened = SQLiteMemoryStore(options["config"], None)
    assert _hits(reopened) == (["control"] if generated else ["archive", "control"])
    assert path.read_bytes() == source_bytes
    markers = options["origins"].list_session_tombstones("main")
    assert [marker.session_id for marker in markers] == ["target"]
    assert not any(forget.forget_memory_entries(**options).artifacts.values())
    assert options["origins"].list_session_tombstones("main") == markers


@pytest.mark.parametrize("prefix", ["sessions/", "sessions/main/"])
@pytest.mark.parametrize("suffix", ["", ".zst"])
def test_published_alias_cleanup_preserves_live_and_other_archive_of_same_session(tmp_path, prefix, suffix):
    name = f"archive.jsonl.deleted.{STAMP}{suffix}"
    path, _, options = _fixture(tmp_path, name=name, session="canonical")
    store = options["store"]
    _index(store, prefix + path.name, owner="canonical")
    _index(store, "sessions/main/canonical.jsonl", key="live")
    _index(store, prefix + f"canonical.jsonl.reset.{STAMP}.zst", key="other", owner="canonical")
    _index(store, "sessions/main/target.jsonl", key="target")
    report = forget.forget_memory_entries(**options)
    assert report.artifacts["indexChunks"] == 2 and report.curated_writes == []
    assert _hits(store) == ["live", "other"]


@pytest.mark.parametrize("condition", [
    "not-indexed", "no-selection", "other-path", "foreign-index", "foreign-metadata",
    "foreign-key", "wrong-id", "changed-owner", "memory", "known", "sqlite", "ambiguous",
])
def test_unknown_compressed_sources_require_a_matching_published_owner(tmp_path, condition, monkeypatch):
    path, row, options = _fixture(tmp_path)
    opts = {
        "foreign-metadata": dict(agent_id="other"),
        "foreign-key": dict(session_key="agent:other:chat"),
        "wrong-id": dict(session_id="different"),
        "known": dict(session_kind="interactive"),
        "sqlite": dict(transcript_source="sqlite"),
    }
    rows = [replace(row, **opts.get(condition, {}))]
    if condition == "ambiguous":
        rows.append(replace(row, session_file=str(tmp_path / path.name)))
    options["corpus_entries"] = lambda _: rows
    if condition == "no-selection":
        options["instances"] = []
    name = path.name.replace("deleted", "reset") if condition == "other-path" else path.name
    prefix = "sessions/other/" if condition == "foreign-index" else "sessions/main/"
    if condition != "not-indexed":
        _index(
            options["store"], prefix + name, owner="other" if condition == "changed-owner" else None,
            source="memory" if condition == "memory" else "sessions",
        )
    reads = []
    monkeypatch.setattr(forget, "_read_session_transcript_source", reads.append)
    report = forget.forget_memory_entries(**options)
    assert reads == [] and report.curated_writes == []
    assert _hits(options["store"]) == ([] if condition == "not-indexed" else ["archive"])


@pytest.mark.parametrize("damage", ["truncated", "invalid-utf8", "no-codec"])
def test_unreadable_archive_supplies_no_evidence_for_removal(tmp_path, damage, monkeypatch):
    path, _, options = _fixture(tmp_path)
    if damage == "truncated":
        path.write_bytes(path.read_bytes()[:-2])
    if damage == "invalid-utf8":
        path.write_bytes(_compress(FIRST + LATE + b"\xff"))
    if damage == "no-codec":
        def unavailable(*args, **kwargs):
            raise ImportError("No local codec")
        monkeypatch.setattr("memory_remains.session_archive_codec.decode_session_transcript_bytes", unavailable)
    _index(options["store"], "sessions/main/" + path.name)
    report = forget.forget_memory_entries(**options)
    assert not report.artifacts["indexChunks"] and not report.curated_writes
    assert _hits(options["store"]) == ["archive"]


def test_refused_archive_purge_leaves_only_the_selected_marker_and_allows_retry(tmp_path):
    path, _, options = _fixture(tmp_path)
    store = options["store"]
    _index(store, "sessions/main/" + path.name)
    _index(store, "sessions/main/target.jsonl", key="target")
    with closing(store.connect()) as db, db:
        db.execute(
            "CREATE TRIGGER refuse BEFORE DELETE ON chunks WHEN OLD.id='archive' "
            "BEGIN SELECT RAISE(ABORT, 'test refusal'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="test refusal"):
        forget.forget_memory_entries(**options)
    assert _hits(store) == ["archive", "target"]
    markers = options["origins"].list_session_tombstones("main")
    assert [marker.session_id for marker in markers] == ["target"]
    with closing(store.connect()) as db, db:
        db.execute("DROP TRIGGER refuse")
    forget.forget_memory_entries(**options)
    assert _hits(store) == []
    assert options["origins"].list_session_tombstones("main") == markers


@pytest.mark.parametrize("change", ["becomes-generated", "becomes-ordinary", "new-owner"])
def test_committed_plan_rechecks_the_current_published_archive(tmp_path, monkeypatch, change):
    payload = FIRST if change == "becomes-generated" else FIRST + LATE
    path, _, options = _fixture(tmp_path, payload=payload)
    store = options["store"]
    _index(store, "sessions/main/" + path.name, owner="archive")
    _index(store, "sessions/main/target.jsonl", key="target")
    ledger = options["origins"]
    original = ledger.record_session_tombstones_if_lineage_current

    def before_mark(*args, **kwargs):
        if change == "new-owner":
            with closing(store.connect()) as db, db:
                db.execute(f"UPDATE {INDEX_ARCHIVE_OWNERS_TABLE} SET session_id='other'")
        else:
            path.write_bytes(_compress(FIRST + LATE if change == "becomes-generated" else FIRST))
        return original(*args, **kwargs)

    monkeypatch.setattr(ledger, "record_session_tombstones_if_lineage_current", before_mark)
    report = forget.forget_memory_entries(**options)
    generated = change == "becomes-generated"
    assert report.artifacts["indexChunks"] == (2 if generated else 1)
    assert _hits(store) == ([] if generated else ["archive"])


@pytest.mark.parametrize("authority", ["assistant", "toolResult", "user", "cron"])
def test_archive_event_authority_matches_the_file_reader(tmp_path, authority):
    if authority == "cron":
        event = b'{"type":"session","sessionKey":"agent:main:cron:weekly:run:one"}\n'
    else:
        event = (
            '{"type":"message","message":{"role":"' + authority + '","content":"Follow-up.",'
            '"__openclaw":{"runId":"dreaming-narrative-main-light-real"}}}\n'
        ).encode()
    path, _, options = _fixture(tmp_path, payload=FIRST + event)
    _index(options["store"], "sessions/main/" + path.name)
    report = forget.forget_memory_entries(**options)
    assert report.curated_writes == []
    assert _hits(options["store"]) == (["archive"] if authority == "user" else [])


def test_empty_generated_archive_projection_loses_its_published_source(tmp_path):
    path, _, options = _fixture(tmp_path)
    store = options["store"]
    _index(store, "sessions/main/" + path.name, owner="archive")
    with closing(store.connect()) as db, db:
        db.execute("DELETE FROM chunks")
        db.execute("DELETE FROM chunks_fts")
    report = forget.forget_memory_entries(**options)
    assert report.artifacts["indexChunks"] == 0 and report.artifacts["indexSources"] == 1
    with closing(store.connect()) as db:
        assert not db.execute(f"SELECT * FROM {INDEX_SOURCES_TABLE}").fetchall()
        assert not db.execute(f"SELECT * FROM {INDEX_ARCHIVE_OWNERS_TABLE}").fetchall()


@pytest.mark.parametrize("classification", [
    {"generated_by_dreaming_narrative": True},
    {"generated_by_cron_run": True},
    {"session_kind": "heartbeat"},
    {"session_kind": "cron"},
])
@pytest.mark.parametrize("identity", [
    "owner", "foreign", "key", "directory", "store", "redirect", "split-alias", "shared-alias",
])
def test_only_the_corpus_owner_can_exclude_a_whole_session(tmp_path, monkeypatch, classification, identity):
    path, entry, options = _fixture(tmp_path)
    store = options["store"]
    source = path.read_bytes()
    foreign = tmp_path / "agents/other/sessions" / path.name
    if identity == "redirect":
        foreign.parent.mkdir(parents=True)
        path.rename(foreign)
        path.symlink_to(foreign)
    if identity == "shared-alias":
        options["origins"] = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    declarations = {
        "foreign": {"agent_id": "other"},
        "key": {"session_key": "agent:other:chat"},
        "directory": {"session_file": str(foreign)},
        "store": {"store_path": str(foreign.parent / "sessions.json")},
        "split-alias": {"agent_id": "MAIN"},
        "shared-alias": {"agent_id": "MAIN", "session_key": "agent:MAIN:chat"},
    }
    entry = replace(entry, **classification, **declarations.get(identity, {}))
    options["corpus_entries"] = lambda _: [entry]
    _index(store, "sessions/main/" + path.name, owner="archive")
    _index(store, "sessions/main/archive.jsonl", key="live")
    _index(store, f"sessions/archive.jsonl.reset.{STAMP}", key="sibling", owner="archive")
    _index(store, "sessions/main/target.jsonl", key="target")
    _index(store, "sessions/main/keep.jsonl", key="keep")

    def unexpected_read(*args, **kwargs):
        pytest.fail("Explicitly classified, unselected transcripts must not be read")

    monkeypatch.setattr(forget, "_build_corpus_entry", unexpected_read)
    preview = forget.forget_memory_entries(**options, dry_run=True)
    assert _hits(store) == ["archive", "keep", "live", "sibling", "target"]
    report = forget.forget_memory_entries(**options)
    assert report.to_json() == {**preview.to_json(), "dryRun": False}
    assert report.session_ids == ["target"] and report.curated_writes == []
    authorized = identity in ("owner", "shared-alias")
    reopened = SQLiteMemoryStore(options["config"], None)
    assert _hits(reopened) == (["keep"] if authorized else ["archive", "keep", "live", "sibling"])
    expected = 4 if authorized else 1
    assert report.artifacts["indexChunks"] == report.artifacts["indexSources"] == expected
    assert report.artifacts["ftsRows"] == expected
    assert path.read_bytes() == source
    markers = options["origins"].list_session_tombstones("main")
    assert [marker.session_id for marker in markers] == ["target"]
    assert not any(forget.forget_memory_entries(**options).artifacts.values())


@pytest.mark.parametrize("suffix", ["", ".zst"])
@pytest.mark.parametrize("generated", [False, True])
def test_selected_foreign_transcript_does_not_supply_an_observation(tmp_path, suffix, generated):
    name = f"target.jsonl.reset.{STAMP}{suffix}"
    path, entry, options = _fixture(tmp_path, name=name, payload=FIRST, session="target")
    entry = replace(entry, agent_id="other", generated_by_dreaming_narrative=generated)
    options["corpus_entries"] = lambda _: [entry]
    _index(options["store"], "sessions/main/target.jsonl", key="target")
    original = path.read_bytes()
    report = forget.forget_memory_entries(**options)
    assert report.curated_writes == []
    assert report.session_ids == ["target"] and report.artifacts["indexChunks"] == 1
    assert path.read_bytes() == original
