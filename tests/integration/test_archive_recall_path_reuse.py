"""An interrupted archive must not attach old recall evidence to a new session."""

import json
import multiprocessing
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.consolidation import (
    audit_short_term_promotion_artifacts,
    recall,
    repair_dreaming_artifacts,
    repair_short_term_promotion_artifacts,
    session_ingestion,
    session_repair,
    store,
)
from memory_remains.consolidation._util import iso_ms
from memory_remains.consolidation.promotion import run_short_term_promotion
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY as IDENTITY

NOW = 1_800_000_000_000
DAY = "2026-12-11"
CORPUS = Path(session_ingestion.SESSION_CORPUS_RELATIVE_DIR) / f"{DAY}.txt"
NOTE = "memory/2026-12-12.md"


def _record(root, hit, now, *, daily=False):
    config = MemoryConfig(root)
    assert (
        recall.record_short_term_recalls(
            config=config,
            query="preference",
            results=[hit],
            now_ms=now,
            signal_type="daily" if daily else "recall",
        )
        == 1
    )
    entries = store.read_recall_store(store.recall_store_path(root), now)["entries"]
    (key,) = [key for key, row in entries.items() if row["snippet"] == hit["snippet"]]
    assert (
        recall.record_short_term_phase_signals(
            config=config, keys=[key], phase="rem" if daily else "light", now_ms=now
        )
        == 1
    )
    return key


def _ingest(root, session, snippet, now):
    source = f"sessions/main/{session}"
    event = session_ingestion.SessionIngestionCandidate(
        day=DAY,
        snippet=snippet,
        rendered=f"[main/{source}#L1] {snippet}",
        provenance={"originClass": "owner", "sessionKind": "interactive", "observedAt": now},
        content_index=0,
        hash=session,
        line_number=1,
        scope=f"main:{session}",
        state_key=f"main:{source}",
        session_origin={"agentId": "main", "sessionId": session},
    )
    with store.memory_workspace_lock(root, now_ms=now):
        (hit,) = session_ingestion.append_session_corpus_lines(
            workspace_dir=root, day=DAY, lines=[event]
        )
        assert hit["path"] == CORPUS.as_posix() and hit["startLine"] == 1
        return _record(root, hit, now, daily=True)


def _interrupt_archive(root):
    rename = Path.rename

    def stop_after_move(source, destination):
        result = rename(source, destination)
        if source == root / CORPUS.parent:
            assert store.workspace_lock_held(root)
            os._exit(73)  # Leave the lock and skip both store cleanups.
        return result

    with patch.object(Path, "rename", stop_after_move):
        repair_dreaming_artifacts(root, now_ms=NOW)


@pytest.mark.parametrize(
    "repair_first", [True, False], ids=["repair-then-reuse", "reuse-then-repair"]
)
def test_interrupted_archive_with_reused_corpus_path(tmp_path, repair_first):
    config = MemoryConfig(tmp_path)
    note = "The retained cedar preference."
    (tmp_path / NOTE).parent.mkdir()
    (tmp_path / NOTE).write_text(note, encoding="utf-8")
    retained = _record(tmp_path, {"path": NOTE, "snippet": note, "score": 0.9}, NOW - 2)
    obsolete = _ingest(tmp_path, "source", "User: Cobalt preference.", NOW - 1)
    source = tmp_path / CORPUS
    original = source.read_bytes()
    stores = store.recall_store_path(tmp_path), store.phase_signal_store_path(tmp_path)
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {retained, obsolete}

    ctx = multiprocessing.get_context("spawn")
    worker = ctx.Process(target=_interrupt_archive, args=(tmp_path,))
    worker.start()
    try:
        worker.join(20)
    finally:
        if worker.is_alive():
            worker.kill()
            worker.join()
    assert worker.exitcode == 73 and not source.exists()
    (archive,) = (tmp_path / ".openclaw-repair/dreaming").rglob(CORPUS.name)

    now = NOW + store.SHORT_TERM_LOCK_STALE_MS + 1
    retry = repair_dreaming_artifacts(tmp_path, now_ms=now)
    assert not retry["archivedPaths"] and not retry["warnings"]
    if repair_first:
        repair_short_term_promotion_artifacts(config, now + 1, identity=IDENTITY)
        for path in stores:
            assert set(json.loads(path.read_bytes())["entries"]) == {retained}

    replacement = "User: Coral preference."
    new = _ingest(tmp_path, "replacement", replacement, now + 2)
    assert new != obsolete
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {retained, new}
    repair_short_term_promotion_artifacts(config, now + 3, identity=IDENTITY)

    # Inspect both files directly. A filtered read could hide an obsolete signal.
    before = [path.read_bytes() for path in stores]
    entries, signals = [json.loads(data)["entries"] for data in before]
    assert set(entries) == set(signals) == {retained, new}
    assert entries[retained]["snippet"] == note and signals[retained]["lightHits"] == 1
    assert entries[new]["snippet"] == replacement and signals[new]["remHits"] == 1
    assert archive.read_bytes() == original
    assert source.read_bytes() == f"[main/sessions/main/replacement#L1] {replacement}\n".encode()
    assert (tmp_path / NOTE).read_text(encoding="utf-8") == note

    reopened = MemoryConfig(tmp_path)
    audit = audit_short_term_promotion_artifacts(reopened, now + 4, identity=IDENTITY)
    assert audit.entry_count == 2 and audit.dangling_entry_count == 0
    assert not repair_short_term_promotion_artifacts(reopened, now + 5, identity=IDENTITY).changed
    assert [path.read_bytes() for path in stores] == before


@pytest.mark.parametrize("promote", [False, True], ids=["direct", "promote-first"])
def test_same_claim_in_new_session_starts_with_fresh_counters(tmp_path, promote):
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    snippet = "User: Cobalt preference."
    claim = _ingest(tmp_path, "original", snippet, NOW - 2)
    original = (tmp_path / CORPUS).read_bytes()
    note = "The retained cedar preference."
    (tmp_path / NOTE).write_text(note, encoding="utf-8")
    retained = _record(tmp_path, {"path": NOTE, "snippet": note, "score": 0.9}, NOW - 1)
    with patch.object(session_repair, "prune_archived_recall_entries", side_effect=OSError("stop")):
        report = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert report["archivedSessionCorpus"] and report["warnings"]
    archive = Path(report["archivedPaths"][0]) / CORPUS.name

    if promote:
        # A promotion rewrites the store from its ranking view. It must not strand
        # a phase signal when that view already excludes the archived observation.
        run = run_short_term_promotion(
            config=config,
            store=SQLiteMemoryStore(config, None),
            now_ms=NOW + 1,
            timezone="UTC",
            min_score=0,
            min_recall_count=1,
            min_unique_queries=0,
        )
        assert run.appended == 1 and run.applied_candidates[0].path == NOTE
        assert note in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")

    assert _ingest(tmp_path, "replacement", snippet, NOW + 2) == claim
    entries = json.loads(store.recall_store_path(tmp_path).read_bytes())["entries"]
    signals = json.loads(store.phase_signal_store_path(tmp_path).read_bytes())["entries"]
    assert set(entries) == set(signals) == {claim, retained}
    assert entries[claim]["firstRecalledAt"] == iso_ms(NOW + 2)
    assert entries[claim]["dailyCount"] == signals[claim]["remHits"] == 1
    assert signals[retained]["lightHits"] == 1
    assert archive.read_bytes() == original
