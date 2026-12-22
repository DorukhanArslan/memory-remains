"""Session ingestion must remain retryable when the host omits the origins ledger."""

from dataclasses import replace
import json

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.dreaming import DreamingIngestion, run_dreaming_sweep
from memory_remains.consolidation.managed_dreaming import (
    DREAMING_EVENT_TEXT,
    DreamingWorkspace,
    ManagedDreamingOptions,
    run_managed_dreaming_turn,
)
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.session_ingestion import (
    SESSION_CORPUS_RELATIVE_DIR,
    SESSION_INGESTION_STATE_RELATIVE_PATH,
    SessionCorpusEntry,
    ingest_session_transcript_signals,
)
from memory_remains.consolidation.store import read_recall_store, recall_store_path

NOW = 1_797_076_800_000


def _export(root, session, mode="file"):
    path = root / f"{session}.jsonl"
    message = {"role": "user", "timestamp": NOW - 1000, "content": f"Remember the {session} shipment."}
    path.write_text(json.dumps({"type": "message", "message": message}) + "\n")
    return SessionCorpusEntry(
        "main", session, str(path), session_key=f"agent:main:direct:{session}", transcript_source=mode,
    )


@pytest.mark.parametrize("mode", ["file", "sqlite"])
def test_missing_ledger_defers_ingestion_without_consuming_checkpoints(tmp_path, mode):
    root = tmp_path / "workspace"
    root.mkdir()
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "separate.sqlite")
    ledger.record_session_tombstones("main", ["forgotten"])
    entries = [_export(tmp_path, "prior", mode)]
    events = []
    visits = []

    def ingest(origins):
        return ingest_session_transcript_signals(
            config=MemoryConfig(root), origins=origins, now_ms=NOW, agent_ids=["main"],
            corpus_entries=lambda agent: visits.append(agent) or entries,
            timezone="UTC", lookback_days=7, on_event=events.append,
        )

    assert ingest(ledger).batches
    entries.extend([_export(tmp_path, "forgotten", mode), _export(tmp_path, "current", mode)])
    state = root / SESSION_INGESTION_STATE_RELATIVE_PATH
    store = recall_store_path(root)
    corpus, = (root / SESSION_CORPUS_RELATIVE_DIR).glob("*.txt")
    before = [path.read_bytes() for path in (state, store, corpus)]
    visits.clear()
    events.clear()
    deferred = ingest(None)
    assert not deferred.batches and not deferred.changed and not events and not visits
    assert deferred.next_state.to_json() == json.loads(before[0])
    assert [path.read_bytes() for path in (state, store, corpus)] == before
    assert ingest(ledger).batches and not ingest(ledger).batches
    assert {row.session_id for row in ledger.list("main")} == {"prior", "current"}
    assert "forgotten" not in corpus.read_text() and corpus.read_text().count("current shipment") == 1


@pytest.mark.parametrize("managed", [False, True])
@pytest.mark.parametrize("explicit", [False, True])
def test_dreaming_ingests_with_the_selected_ledger(tmp_path, managed, explicit):
    root = tmp_path / "workspace"
    root.mkdir()
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    bound = MemoryEntryOriginLedger(lambda _: tmp_path / "bound.sqlite")
    override = MemoryEntryOriginLedger(lambda _: tmp_path / "override.sqlite") if explicit else None
    selected = override or bound
    selected.record_session_tombstones("main", ["forgotten"])
    entries = [_export(tmp_path, sid) for sid in ("forgotten", "current")]
    ingestion = DreamingIngestion(agent_ids=["main"], corpus_entries=lambda _: entries)
    with Memory.from_workspace(
        root, config=config, initialize=False, revision_fence=bound.revision_fence("main"),
    ) as memory:
        if managed:
            options = ManagedDreamingOptions(light_ingestion=ingestion, rem_limit=0)
            run_managed_dreaming_turn(
                trigger="heartbeat", cleaned_body=DREAMING_EVENT_TEXT,
                workspaces=[DreamingWorkspace(config, memory.store, ("main",), origins=override)],
                options=replace(options, light=replace(options.light, enabled=True)),
                now_ms=lambda: NOW,
            )
        else:
            run_dreaming_sweep(
                config=config, store=memory.store, phase="light", now_ms=NOW, timezone="UTC",
                origins=override, ingestion=ingestion,
            )
    corpus, = (root / SESSION_CORPUS_RELATIVE_DIR).glob("*.txt")
    assert "forgotten" not in corpus.read_text()
    row, = selected.list("main")
    assert row.session_id == "current"
    assert row.entry_key in read_recall_store(recall_store_path(root), NOW)["entries"]
    if explicit:
        assert not bound.list("main")
