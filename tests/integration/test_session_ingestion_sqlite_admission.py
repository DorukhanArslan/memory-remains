"""Live SQLite admission must follow current catalog ownership through publication."""

from contextlib import closing
from dataclasses import replace
import sqlite3

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.session_catalog import MemorySessionCatalog

NOW = 1_797_076_800_000
PRIVATE = "The private blueglen meeting has moved."
PUBLIC = "The public hazelwood event is still on the schedule."


def _entry(catalog, key, sid="target", text=PRIVATE, **metadata):
    catalog.upsert_session(key, {"sessionId": sid, **metadata})
    message = {"role": "user", "timestamp": NOW, "content": text}
    catalog.append_events(sid, [{"type": "message", "message": message}], session_key=key)
    return ingestion.SessionCorpusEntry(
        catalog.agent_id, sid, key, session_key=key, transcript_source="sqlite",
        store_path=str(catalog.store_path), catalog=catalog,
    )


def _ingest(root, ledger, entries, redact, **options):
    return ingestion.ingest_session_transcript_signals(
        config=MemoryConfig(root), agent_ids=["main"], now_ms=NOW, timezone="UTC", lookback_days=7,
        corpus_entries=lambda _: entries, origins=ledger, redact_text=redact, **options,
    )


def _assert_only_control(root, ledger, result):
    folder = root / "memory/.dreams/session-corpus"
    body = "".join(path.read_text(encoding="utf-8") for path in folder.glob("*.txt"))
    assert PRIVATE not in body and body.count(PUBLIC) == 1
    assert [row.session_id for row in ledger.list("main")] == ["visible"]
    assert set(result.next_state.seen_messages) == {"main:sessions/main/visible"}
    assert len(result.batches) == 1 and len(result.batches[0].results) == 1


@pytest.mark.parametrize("case", [
    "rotated", "incognito-key", "incognito-flag", "helper", "helper-alias", "cron", "retained",
    "checkpoint", "wrong-store", "wrong-owner", "ledger-tombstone", "catalog-tombstone",
    "policy", "policy-without-loader", "policy-alias", "other-agent-alias", "cron-ancestor",
])
def test_catalog_admission_precedes_redaction(tmp_path, case):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    catalog = MemorySessionCatalog(tmp_path / "shared.sqlite", clock_ms=lambda: NOW)
    control = _entry(catalog, "agent:main:direct:visible", "visible", PUBLIC)
    key = {
        "incognito-key": "agent:main:dashboard:incognito-private",
        "cron": "agent:main:cron:job:run:r1",
        "wrong-owner": "global",
        "other-agent-alias": "agent:other:direct:target",
    }.get(case, "agent:main:direct:target")
    metadata = {
        "incognito-flag": {"incognito": True},
        "helper": {"pluginOwnerId": "active-memory"},
        "cron-ancestor": {"parentSessionKey": "agent:main:direct:parent"},
        "policy": {"chatType": "group"},
        "policy-without-loader": {"chatType": "group"},
    }.get(case, {})
    target = _entry(catalog, key, **metadata)
    options = {}
    if case == "rotated":
        catalog.upsert_session(key, {"sessionId": "replacement", "previousSessionId": "target"})
        assert catalog.read_transcript("target", session_key=key) is not None
    elif case == "helper-alias":
        catalog.upsert_session(f"{key}:active-memory:0123456789ab", {"sessionId": "target"})
    elif case in {"policy-alias", "other-agent-alias"}:
        alias = "agent:main:direct:alias"
        catalog.upsert_session(alias, {"sessionId": "target", "chatType": "group"})
        target = replace(target, session_file=alias, session_key=alias)
        if case == "policy-alias":
            options["admission_policy"] = ingestion.SessionAdmissionPolicy(chat_types=("group",))
    elif case == "cron-ancestor":
        catalog.upsert_session("agent:main:direct:parent", {
            "sessionId": "parent", "parentSessionKey": "agent:main:cron:job:run:r1",
        })
    elif case == "retained":
        target = replace(target, artifact_kind="retained-session")
    elif case == "checkpoint":
        target = replace(target, session_file="target.checkpoint.123.jsonl")
    elif case == "wrong-store":
        target = replace(target, store_path=str(tmp_path / "another" / "sessions.json"))
        options.update(admission_policy=ingestion.SessionAdmissionPolicy(), load_session_metadata=catalog.load_session_metadata)
    elif case == "wrong-owner":
        other = MemorySessionCatalog(catalog.path, agent_id="other", clock_ms=lambda: NOW)
        _entry(other, key)
        target = replace(target, catalog=other)
    elif case == "ledger-tombstone":
        ledger.record_session_tombstones("main", ["target"])
    elif case == "catalog-tombstone":
        catalog.tombstone_session("target")
    elif case in {"policy", "policy-without-loader"}:
        options["admission_policy"] = ingestion.SessionAdmissionPolicy(chat_types=("group",))
        if case == "policy":
            options["load_session_metadata"] = catalog.load_session_metadata

    visited = []
    result = _ingest(tmp_path, ledger, [target, control],
                     lambda text: visited.append(text) or text, **options)
    assert visited == [PUBLIC]
    _assert_only_control(tmp_path, ledger, result)


def test_catalog_metadata_loader_cannot_recreate_an_unavailable_database(tmp_path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=lambda: NOW)
    entry = _entry(catalog, "agent:main:direct:target")
    catalog.path.rename(tmp_path / "offline")
    result = _ingest(tmp_path, ledger, [entry], pytest.fail, admission_policy=ingestion.SessionAdmissionPolicy(),
                     load_session_metadata=catalog.load_session_metadata)
    assert not result.batches and not catalog.path.exists()


def test_catalog_reservation_holds_through_append_and_releases_afterwards(tmp_path, monkeypatch):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=lambda: NOW)
    entries = [_entry(catalog, "agent:main:direct:target"),
               _entry(catalog, "agent:main:direct:visible", "visible", PUBLIC)]
    append = ingestion._append_session_corpus_batches

    def observe(*args, **kwargs):
        with closing(sqlite3.connect(catalog.path, timeout=0)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        return append(*args, **kwargs)

    monkeypatch.setattr(ingestion, "_append_session_corpus_batches", observe)
    assert len(_ingest(tmp_path, ledger, entries, None).batches[0].results) == 2
    catalog.tombstone_session("target")
    assert catalog.is_session_tombstoned("target")


@pytest.mark.parametrize("owner", ["catalog", "ledger"])
def test_tombstone_during_later_source_redaction_blocks_pending_corpus_rows(tmp_path, owner):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", clock_ms=lambda: NOW)
    entries = [
        _entry(catalog, "agent:main:direct:target"),
        _entry(catalog, "agent:main:direct:visible", "visible", PUBLIC),
    ]
    visited = []

    def redact(text):
        visited.append(text)
        if text == PUBLIC:
            if owner == "catalog":
                catalog.tombstone_session("target")
            else:
                ledger.record_session_tombstones("main", ["target"])
        return text

    result = _ingest(tmp_path, ledger, entries, redact)
    assert visited == [PRIVATE, PUBLIC]
    _assert_only_control(tmp_path, ledger, result)
    assert not _ingest(tmp_path, ledger, entries, lambda text: text).batches
