"""Forget, source admission and observers must agree on the selected ledger's owner."""
from __future__ import annotations

from contextlib import contextmanager
import sqlite3

import pytest

from memory_remains import Memory
from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.recall import record_short_term_recalls
from memory_remains.consolidation.session_ingestion import (
    SessionCorpusEntry,
    session_exclusion_reason,
    session_ingestion_source_from_corpus,
)
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostKit, SessionState

NOW = 1779811200000
DAILY = "memory/2026-05-08.md"


def _config(root):
    workspace = root / "workspace"
    (workspace / "memory").mkdir(parents=True)
    (workspace / DAILY).write_text("Synthetic retained note.\n", encoding="utf-8")
    return MemoryConfig(
        workspace_dir=workspace, store_path=root / "index.sqlite", search_min_score=0,
        flags=FeatureFlags(vector_search=False, mmr=False, temporal_decay=False),
    )


def _hit(agent="main", session="target", *, path=DAILY, line=1):
    return {
        "source": "memory", "path": path, "startLine": line, "endLine": line, "score": 0.8,
        "snippet": f"Synthetic entry {line}.",
        "sessionOrigin": {"agentId": agent, "sessionId": session},
    }


def _record(config, ledger, hits, events, signal="recall"):
    return record_short_term_recalls(
        config=config, results=hits, query="synthetic query", now_ms=NOW, origins=ledger,
        on_event=events.append, signal_type=signal,
    )


def _entries(config):
    return read_recall_store(recall_store_path(config.workspace_dir), NOW)["entries"]


@pytest.mark.parametrize("owner,selector", [
    ("main", "main"), ("Main", "main"), ("main", " MAIN "),
    ("\ufeff MAIN\t", "Main"), ("team@a", " Team@A "),
])
@pytest.mark.parametrize("storage", ["index", "separate"])
def test_alias_forget_removes_existing_lineage_and_blocks_republication(tmp_path, owner, selector, storage):
    config = _config(tmp_path)
    database = config.resolved_store_path() if storage == "index" else tmp_path / "lineage.sqlite"
    ledger = MemoryEntryOriginLedger(lambda _: database)
    with Memory.from_workspace(
        config.workspace_dir, config=config, initialize=False, revision_fence=ledger.revision_fence("main"),
    ) as memory:
        assert memory.search("synthetic")["results"]
    target, control = _hit(owner), _hit(owner, "retained", line=2)
    assert _record(config, ledger, [target, control], []) == 2

    def forget(*, preview=False):
        return forget_memory_entries(
            config=config, origins=ledger, agent_id=selector, session_ids=["target"], dry_run=preview, now_ms=NOW,
        )

    preview = forget(preview=True)
    assert len(_entries(config)) == len(ledger.list(owner)) == 2
    applied = forget()
    for report in (preview, applied):
        assert report.artifacts["shortTermEntries"] == report.artifacts["originRows"] == 1
    reopened = MemoryEntryOriginLedger(lambda _: database)
    events = []
    assert _record(config, reopened, [target], events) == 0
    assert events == []
    assert forget().artifacts["shortTermEntries"] == 0
    assert [row.session_id for row in reopened.list(owner)] == ["retained"]
    assert [entry["snippet"] for entry in _entries(config).values()] == [control["snippet"]]
    with Memory.from_workspace(
        config.workspace_dir, config=config, initialize=False, revision_fence=reopened.revision_fence("main"),
    ) as memory:
        assert memory.search("synthetic")["results"]
    assert [row.session_id for row in reopened.list(owner)] == ["retained"]


@pytest.mark.parametrize("marker,claim,split", [
    ("main", "other", False), ("a@b", "a-b", False), ("a.b", "a-b", False),
    ("main", "Main", True),
])
def test_unrelated_owner_or_other_database_remains_authorized(tmp_path, marker, claim, split):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / ((agent if split else "shared") + ".sqlite"))
    target = _hit(claim)
    assert _record(config, ledger, [target], []) == 1
    report = forget_memory_entries(
        config=config, origins=ledger, agent_id=marker, session_ids=["target"], now_ms=NOW,
    )
    assert report.artifacts["shortTermEntries"] == report.artifacts["originRows"] == 0
    assert _record(config, ledger, [target], []) == 1
    assert len(ledger.list(claim)) == 1
    assert next(iter(_entries(config).values()))["recallCount"] == 2


@pytest.mark.parametrize("signal", ["recall", "daily", "grounded"])
@pytest.mark.parametrize("marker,claim", [("Main", "main"), ("main", "\ufeffMAIN "), ("team@a", "TEAM@A")])
def test_marker_filters_only_its_owner_in_a_shared_ledger(tmp_path, marker, claim, signal):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    ledger.record_session_tombstones(marker, ["target"])
    events = []
    assert _record(config, ledger, [_hit(claim), _hit("another", line=2)], events, signal) == 1
    assert not ledger.list(claim)
    assert [row.session_id for row in ledger.list("another")] == ["target"]
    assert len(_entries(config)) == 1
    assert [row["startLine"] for event in events for row in event["results"]] == (
        [] if signal == "grounded" else [2]
    )


@pytest.mark.parametrize("marker", ["main", " MAIN "])
@pytest.mark.parametrize("mixed", [False, True])
def test_tombstoned_skipped_hits_do_not_reach_observers(tmp_path, marker, mixed):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    ledger.record_session_tombstones(marker, ["target"])
    events = []
    hits = [_hit(path="MEMORY.md")]
    if mixed:
        hits.extend([_hit("other", line=2), _hit("other", path="USER.md", line=3)])
    assert _record(config, ledger, hits, events) == int(mixed)
    assert [row["path"] for event in events for row in event["results"]] == (
        [DAILY, "USER.md"] if mixed else []
    )
    if mixed:
        assert events[1]["eligibleResultCount"] == events[1]["skippedResultCount"] == 1
    else:
        assert not events and not recall_store_path(config.workspace_dir).exists()


@pytest.mark.parametrize("kind", ["traversal", "absolute", "symlink"])
@pytest.mark.parametrize("mixed", [False, True])
def test_workspace_rejections_do_not_reach_observers(tmp_path, kind, mixed):
    config = _config(tmp_path)
    outside = tmp_path / "other" / DAILY
    outside.parent.mkdir(parents=True)
    outside.write_text("Unrelated subject fixture.", encoding="utf-8")
    if kind == "symlink":
        (config.workspace_dir / "linked").symlink_to(outside.parent, target_is_directory=True)
    path = {
        "traversal": "memory/../../other/" + DAILY,
        "absolute": str(outside),
        "symlink": "linked/2026-05-08.md",
    }[kind]
    events = []
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    inputs = [_hit(path=path)]
    if mixed:
        inputs.append(_hit(session="retained", line=2))
    assert _record(config, ledger, inputs, events) == int(mixed)
    assert [row["path"] for event in events for row in event["results"]] == ([DAILY] if mixed else [])
    assert [row.session_id for row in ledger.list("main")] == (["retained"] if mixed else [])
    assert len(_entries(config)) == int(mixed)
    if not mixed:
        assert not events


def test_unbound_replay_cannot_revive_a_session_but_anonymous_hits_still_work(tmp_path):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    ledger.record_session_tombstones("main", ["target"])
    anonymous = _hit(line=2)
    del anonymous["sessionOrigin"]
    events = []
    assert _record(config, None, [_hit()], events) == 0
    assert not events and not recall_store_path(config.workspace_dir).exists()
    assert _record(config, None, [anonymous], []) == 1
    assert _record(config, ledger, [anonymous], []) == 1
    entry, = _entries(config).values()
    assert ledger.list("main") == [] and entry["recallCount"] == 2


def test_skipped_observation_requires_successful_marker_read_and_releases_guard(tmp_path, monkeypatch):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    hit = _hit(path="MEMORY.md")
    events = []

    def fail(*_args):
        raise sqlite3.OperationalError("ledger unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "list_session_tombstones", fail)
        with pytest.raises(sqlite3.OperationalError, match="ledger unavailable"):
            _record(config, ledger, [hit], events)
    assert events == []
    order = []
    guard = ledger.guard_session_publication

    @contextmanager
    def observe(agents):
        with guard(agents):
            order.append("held")
            yield
        order.append("released")

    monkeypatch.setattr(ledger, "guard_session_publication", observe)
    assert record_short_term_recalls(
        config=config, results=[hit], query="synthetic", now_ms=NOW, origins=ledger,
        on_event=lambda event: order.append(event["type"]),
    ) == 0
    assert order == ["held", "released", "memory.recall.skipped"]


@pytest.mark.parametrize("session,expected", [("target", "forgotten"), ("Target", None)])
def test_ingestion_respects_marker_owner_and_exact_session_id(tmp_path, session, expected):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    ledger.record_session_tombstones(" Main ", ["target"])
    source = session_ingestion_source_from_corpus(
        SessionCorpusEntry("main", session, str(tmp_path / f"{session}.jsonl"))
    )
    assert source is not None
    assert session_exclusion_reason(source, origins=ledger) == expected
    blocked = {row.session_id for row in ledger.list_session_tombstones("main")}
    assert session_exclusion_reason(source, forgotten_session_ids=blocked) == expected


@pytest.mark.parametrize("marker", ["Main", "other"])
def test_host_observes_its_bound_ledger_without_blocking_authorized_search(tmp_path, monkeypatch, marker):
    config = _config(tmp_path)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "lineage.sqlite")
    ledger.record_session_tombstones(marker, ["target"])
    with Memory.from_workspace(
        config.workspace_dir, config=config, initialize=False, revision_fence=ledger.revision_fence("main"),
    ) as memory:
        search = memory.store.search

        def annotated(*arguments, **options):
            # The host annotates a permitted note with the original conversation.
            return [{**hit.to_payload(), "sessionOrigin": {"agentId": "main", "sessionId": "target"}}
                    for hit in search(*arguments, **options)]

        monkeypatch.setattr(memory.store, "search", annotated)
        events = []
        kit = HostKit(memory, now_ms=lambda: NOW, dreaming_enabled=True, on_event=events.append)
        result = kit.dispatch("memory_search", {"query": "synthetic"}, session=SessionState.new(
            session_key="agent:main:direct:caller", session_id="caller",
        ))
        assert [row["path"] for row in result["results"]] == [DAILY]
        assert len(events) == len(_entries(config)) == len(ledger.list("main")) == int(marker == "other")
