"""LIFE-002. Archiving a source retires only the recall evidence that depended on it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import (
    repair_dreaming_artifacts,
    repair_short_term_promotion_artifacts,
)
from memory_remains.consolidation._util import write_json_atomic
from memory_remains.consolidation.store import phase_signal_store_path, recall_store_path
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

NOW = 1_775_210_460_000
CORPUS = "memory/.dreams/session-corpus/2026-04-01.txt"
DAILY = "memory/2026-04-01.md"
INGESTION = "memory/.dreams/session-ingestion.json"


def _file(root: Path, relative: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"Original source.\r\n")
    return path


def _seed(root: Path, **extra: str) -> tuple[Path, Path]:
    _file(root, CORPUS)
    _file(root, DAILY)
    paths = {"boundary": DAILY, "corpus": CORPUS, **extra}
    entries = {
        key: {
            "key": key,
            "path": path,
            "source": "memory",
            "startLine": 1,
            "endLine": 1,
            "snippet": "A durable note about a glacier expedition.",
            "recallCount": 2,
            "custom": "preserve me",
        }
        for key, path in paths.items()
    }
    signals = {key: {"key": key, "lightHits": 2, "remHits": 1} for key in paths}
    recall, phase = recall_store_path(root), phase_signal_store_path(root)
    for path, rows in ((recall, entries), (phase, signals)):
        write_json_atomic(
            path, {"version": 1, "updatedAt": "2026-04-01T00:00:00.000Z", "entries": rows}
        )
    return recall, phase


def test_archive_removes_corpus_recall_and_phase_only_once(tmp_path: Path) -> None:
    stores = _seed(tmp_path)
    expected = [json.loads(path.read_bytes()) for path in stores]
    for store in expected:
        del store["entries"]["corpus"]

    first = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert first["changed"] and first["archivedSessionCorpus"] and not first["warnings"]
    [archive] = first["archivedPaths"]
    assert not (tmp_path / CORPUS).exists()
    assert (Path(archive) / Path(CORPUS).name).read_bytes() == b"Original source.\r\n"
    assert [json.loads(path.read_bytes()) for path in stores] == expected

    after = [path.read_bytes() for path in stores]
    second = repair_dreaming_artifacts(tmp_path, now_ms=NOW + 1)
    assert not second["changed"] and not second["archivedPaths"] and not second["warnings"]
    assert [path.read_bytes() for path in stores] == after


@pytest.mark.parametrize("alternate", [True, False])
def test_archive_scope_and_live_alternatives(tmp_path: Path, alternate: bool) -> None:
    stores = _seed(
        tmp_path,
        windows=".\\" + CORPUS.replace("/", "\\"),
        absolute=str(tmp_path / CORPUS),
        sibling=CORPUS.replace("session-corpus", "session-corpus-old"),
        missing="memory/unrelated.md",
        ingestion=INGESTION,
        diary="DREAMS.md",
    )
    _file(tmp_path, INGESTION)
    _file(tmp_path, "DREAMS.md")
    if alternate:
        _file(tmp_path, "memory/DREAMS.md")
        _file(tmp_path, "memory/2026-04-01.txt")

    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW, archive_diary=True)
    assert result["archivedSessionIngestion"] and result["archivedDreamsDiary"]
    assert result["archivedSessionCorpus"] and not result["warnings"]
    expected = {"boundary", "sibling", "missing"}
    if alternate:
        expected.update({"diary", "absolute"})
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == expected


def test_failed_archive_keeps_source_and_evidence(tmp_path: Path, monkeypatch) -> None:
    stores = _seed(tmp_path)
    before = [path.read_bytes() for path in stores]

    def deny_rename(self, destination):
        raise PermissionError("Archive denied")

    monkeypatch.setattr(Path, "rename", deny_rename)
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert not result["changed"] and result["warnings"] == ["Archive denied"]
    assert (tmp_path / CORPUS).is_file()
    assert [path.read_bytes() for path in stores] == before


def test_cleanup_never_deletes_a_key_invented_by_normalization(tmp_path: Path) -> None:
    recall, phase = _seed(tmp_path)
    collision = f"memory:{CORPUS}:1:1"
    payload = json.loads(recall.read_bytes())
    rows = payload["entries"]
    rows[collision] = rows["boundary"]
    rows[""] = rows["corpus"]
    write_json_atomic(recall, payload)
    write_json_atomic(phase, {"entries": {collision: {"lightHits": 1}, "corpus": {"remHits": 1}}})

    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert result["archivedSessionCorpus"]
    rows = json.loads(recall.read_bytes())["entries"]
    assert rows[collision] == rows["boundary"]
    assert "corpus" not in rows
    assert set(json.loads(phase.read_bytes())["entries"]) == {collision}


def test_cleanup_uses_the_same_signal_keys_as_ranking(tmp_path: Path) -> None:
    _, phase = _seed(tmp_path)
    retained = {"corpus": {"key": "boundary", "lightHits": 2}, "orphan": {"remHits": 1}}
    write_json_atomic(phase, {"entries": {**retained, "alias": {"key": "corpus", "remHits": 1}}})
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert result["archivedSessionCorpus"] and not result["warnings"]
    assert json.loads(phase.read_bytes())["entries"] == retained


def test_missing_phase_store_stays_absent(tmp_path: Path) -> None:
    recall, phase = _seed(tmp_path)
    phase.unlink()
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert not result["warnings"] and not phase.exists()
    assert set(json.loads(recall.read_bytes())["entries"]) == {"boundary"}


def test_no_artifacts_leave_an_empty_workspace_untouched(tmp_path: Path) -> None:
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW, archive_diary=True)
    assert not result["changed"] and not result["warnings"]
    assert not list(tmp_path.iterdir())


def test_symlinked_dreams_directory_cannot_receive_lock_or_archive_writes(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "memory/.dreams").symlink_to(outside, target_is_directory=True)
    result = repair_dreaming_artifacts(root, now_ms=NOW)
    assert not result["changed"] and result["warnings"]
    assert not list(outside.iterdir())


@pytest.mark.parametrize("failed_store", [0, 1], ids=["recall", "phase"])
def test_cleanup_failure_preserves_evidence_for_repair(
    tmp_path: Path, monkeypatch, failed_store: int
) -> None:
    stores = _seed(tmp_path)
    before = [path.read_bytes() for path in stores]
    replace = Path.replace

    def fail_publication(self, target):
        if target == stores[failed_store]:
            raise OSError("Synthetic write failure")
        return replace(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_publication)
        result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert result["changed"] and result["archivedSessionCorpus"]
    assert Path(result["archivedPaths"][0]).is_dir()
    [warning] = result["warnings"]
    assert "Archive completed but recall cleanup failed" in warning
    assert "Synthetic write failure" in warning
    assert [path.read_bytes() for path in stores] == before

    # Repeating the archive has no source left to move. The managed repair handles retries.
    retry = repair_dreaming_artifacts(tmp_path, now_ms=NOW + 1)
    assert not retry["changed"] and not retry["warnings"]
    assert [path.read_bytes() for path in stores] == before

    repaired = repair_short_term_promotion_artifacts(
        MemoryConfig(tmp_path), NOW, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY
    )
    assert repaired.removed_dangling_entries == 1
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {"boundary"}


@pytest.mark.parametrize("damaged", [0, 1], ids=["recall", "phase"])
def test_unreadable_store_blocks_cleanup_without_overwriting_either_store(
    tmp_path: Path, damaged: int
) -> None:
    stores = _seed(tmp_path)
    stores[damaged].write_bytes(b'{"entries":')
    before = [path.read_bytes() for path in stores]
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert result["archivedSessionCorpus"]
    [warning] = result["warnings"]
    assert "Archive completed but recall cleanup failed" in warning
    assert [path.read_bytes() for path in stores] == before


def _leave_cleanup_pending(root, monkeypatch):
    stores = _seed(root)
    replace = Path.replace

    def fail_recall(path, destination):
        if destination == stores[0]:
            raise OSError("Interrupted recall update")
        return replace(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_recall)
        report = repair_dreaming_artifacts(root, now_ms=NOW)
    assert report["archivedSessionCorpus"] and "Interrupted recall update" in report["warnings"][0]
    replacement = root / CORPUS
    replacement.parent.mkdir()
    replacement.write_bytes(b"Replacement session.\n")
    return stores


@pytest.mark.parametrize("compat", [True, False], ids=["openclaw", "sdk"])
def test_repaired_archive_does_not_claim_a_recreated_file(tmp_path, monkeypatch, compat):
    from memory_remains.consolidation import audit_short_term_promotion_artifacts
    from memory_remains.consolidation.store import read_canonical_recall_store

    root = tmp_path / "real"
    stores = _leave_cleanup_pending(root, monkeypatch)
    # A host can publish replacement evidence independently of the SDK.
    for path in stores:
        payload = json.loads(path.read_bytes())
        rows = payload["entries"]
        rows["new"] = {**rows["corpus"], "key": "new"}
        if path == stores[0]:
            rows["new"]["snippet"] = "Replacement session."
        write_json_atomic(path, payload)
    alias = tmp_path / "workspace"
    alias.symlink_to(root, target_is_directory=True)
    config = MemoryConfig(alias)
    options = {"identity": OPENCLAW_COMPAT_RUNTIME_IDENTITY} if compat else {}
    before = [path.read_bytes() for path in stores]
    audit = audit_short_term_promotion_artifacts(config, NOW + 1, **options)
    assert audit.dangling_entry_count == 1
    ranked = read_canonical_recall_store(recall_store_path(alias), NOW + 1)
    assert set(ranked["entries"]) == {"new", "boundary"}
    assert [path.read_bytes() for path in stores] == before

    result = repair_short_term_promotion_artifacts(config, NOW + 2, **options)
    assert result.removed_dangling_entries == 1
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {"new", "boundary"}
    assert (root / CORPUS).read_bytes() == b"Replacement session.\n"
    assert not repair_short_term_promotion_artifacts(config, NOW + 3, **options).changed


def test_failed_second_move_keeps_the_replacement_and_finishes_the_first_cleanup(tmp_path, monkeypatch):
    stores = _leave_cleanup_pending(tmp_path, monkeypatch)

    def fail_rename(path, destination):
        raise OSError("Second move failed")

    monkeypatch.setattr(Path, "rename", fail_rename)
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW + 1)
    assert not result["changed"] and result["warnings"] == ["Second move failed"]
    assert (tmp_path / CORPUS).read_bytes() == b"Replacement session.\n"
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {"boundary"}


def test_path_recreated_immediately_after_rename_does_not_retain_old_claims(tmp_path, monkeypatch):
    stores = _seed(tmp_path)
    rename = Path.rename

    def recreate(path, destination):
        moved = rename(path, destination)
        _file(tmp_path, CORPUS).write_bytes(b"Replacement session.\n")
        return moved

    monkeypatch.setattr(Path, "rename", recreate)
    result = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert result["archivedSessionCorpus"] and not result["warnings"]
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {"boundary"}
    assert (tmp_path / CORPUS).read_bytes() == b"Replacement session.\n"


def test_interruption_before_rename_keeps_live_observations(tmp_path, monkeypatch):
    from memory_remains.consolidation.store import read_canonical_recall_store

    stores = _seed(tmp_path)

    def interrupt(path, destination):
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "rename", interrupt)
    with pytest.raises(KeyboardInterrupt):
        repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    ranked = read_canonical_recall_store(stores[0], NOW + 1)
    assert set(ranked["entries"]) == {"boundary", "corpus"}
    repair_short_term_promotion_artifacts(MemoryConfig(tmp_path), NOW + 2)
    assert (tmp_path / CORPUS).is_file()
    for path in stores:
        assert set(json.loads(path.read_bytes())["entries"]) == {"boundary", "corpus"}


@pytest.mark.parametrize("prefix", [".//", "./././", ".\\\\"])
def test_corpus_archive_preserves_recall_with_a_live_alternative(tmp_path, prefix):
    stores = _seed(tmp_path, alternative=prefix + CORPUS)
    _file(tmp_path, "memory/2026-04-01.txt")
    expected = [json.loads(path.read_bytes())["entries"] for path in stores]
    for rows in expected:
        del rows["corpus"]

    report = repair_dreaming_artifacts(tmp_path, now_ms=NOW)
    assert report["archivedSessionCorpus"] and not report["warnings"]
    assert [json.loads(path.read_bytes())["entries"] for path in stores] == expected


def _interrupt_after_move(root, monkeypatch):
    from memory_remains.consolidation import session_repair

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(session_repair, "prune_archived_recall_entries", interrupt)
        with pytest.raises(KeyboardInterrupt):
            repair_dreaming_artifacts(root, now_ms=NOW)
    assert not (root / CORPUS).exists()
    _file(root, CORPUS).write_bytes(b"Replacement session.\n")


@pytest.mark.parametrize("compat", [True, False], ids=["openclaw", "sdk"])
@pytest.mark.parametrize("collision", [True, False], ids=["shared-key", "unique-key"])
def test_archived_unkeyed_row_cannot_reclaim_a_reused_path(
    tmp_path, monkeypatch, compat, collision
):
    from memory_remains.consolidation import audit_short_term_promotion_artifacts
    from memory_remains.consolidation.store import read_canonical_recall_store

    recall, signals = _seed(tmp_path)
    rows = json.loads(recall.read_bytes())["entries"]
    generated = f"memory:{CORPUS}:1:1"
    if collision:
        rows[generated] = {**rows["boundary"], "key": generated}
    rows[""] = rows.pop("corpus")
    write_json_atomic(recall, {"entries": rows})
    write_json_atomic(signals, {"entries": {"boundary": {"lightHits": 2}, generated: {"remHits": 4}}})
    _interrupt_after_move(tmp_path, monkeypatch)

    config = MemoryConfig(tmp_path)
    options = {"identity": OPENCLAW_COMPAT_RUNTIME_IDENTITY} if compat else {}
    expected = {"boundary", generated} if collision else {"boundary"}
    ranked = read_canonical_recall_store(recall, NOW + 1)["entries"]
    assert set(ranked) == expected
    assert all(row["path"] == DAILY for row in ranked.values())
    assert audit_short_term_promotion_artifacts(config, NOW + 1, **options).dangling_entry_count == 1
    result = repair_short_term_promotion_artifacts(config, NOW + 2, **options)
    assert result.removed_dangling_entries == 1
    for path in (recall, signals):
        assert set(json.loads(path.read_bytes())["entries"]) == expected
    if collision:
        assert json.loads(signals.read_bytes())["entries"][generated]["remHits"] == 4
    assert not repair_short_term_promotion_artifacts(config, NOW + 3, **options).changed


def test_intervening_phase_update_uses_the_same_key_as_ranking(tmp_path, monkeypatch):
    from memory_remains.consolidation.recall import record_short_term_phase_signals
    from memory_remains.consolidation.store import read_canonical_phase_signal_store

    _, phase = _seed(tmp_path)
    write_json_atomic(phase, {"entries": {
        "corpus": {"key": "boundary", "lightHits": 2},
        "boundary": {"key": "corpus", "lightHits": 9},
    }})
    _interrupt_after_move(tmp_path, monkeypatch)
    config = MemoryConfig(tmp_path)
    assert record_short_term_phase_signals(
        config=config, keys=["boundary"], phase="rem", now_ms=NOW + 1
    ) == 1
    repair_short_term_promotion_artifacts(config, NOW + 2)
    entries = read_canonical_phase_signal_store(phase, NOW + 3)["entries"]
    assert set(entries) == {"boundary"}
    assert entries["boundary"]["lightHits"] == 2
    assert entries["boundary"]["remHits"] == 1


@pytest.mark.parametrize("alias, count, expected", [("shadow", 0, 2), ("1", 9, 2), ("alias", 9, 9)])
def test_phase_alias_updates_preserve_the_ranked_count(tmp_path, monkeypatch, alias, count, expected):
    from memory_remains.consolidation.recall import record_short_term_phase_signals
    from memory_remains.consolidation.store import read_canonical_phase_signal_store

    _, phase = _seed(tmp_path)
    write_json_atomic(phase, {"entries": {
        "corpus": {"key": "corpus", "lightHits": 5},
        "boundary": {"key": "boundary", "lightHits": 2},
        alias: {"key": "boundary", "lightHits": count},
    }})
    _interrupt_after_move(tmp_path, monkeypatch)
    before = read_canonical_phase_signal_store(phase, NOW)["entries"]["boundary"]
    assert before["lightHits"] == expected
    config = MemoryConfig(tmp_path)
    record_short_term_phase_signals(config=config, keys=["boundary"], phase="rem", now_ms=NOW + 1)
    repair_short_term_promotion_artifacts(config, NOW + 2)
    after = read_canonical_phase_signal_store(phase, NOW + 3)["entries"]
    assert set(after) == {"boundary"}
    assert after["boundary"]["lightHits"] == expected
    assert after["boundary"]["remHits"] == 1


@pytest.mark.parametrize("publication", [True, False])
def test_ranking_during_receipt_retirement_cannot_restore_old_rows(
    tmp_path, monkeypatch, publication
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from memory_remains.consolidation.promotion import rank_short_term_promotion_candidates

    recall, _ = _leave_cleanup_pending(tmp_path, monkeypatch)
    config = MemoryConfig(tmp_path)
    started, resume = Event(), Event()
    read = Path.read_text

    def pause_after_read(path, *args, **kwargs):
        text = read(path, *args, **kwargs)
        if path == recall and not started.is_set():
            started.set()
            assert resume.wait(10)
        return text

    def rank():
        return [row.key for row in rank_short_term_promotion_candidates(
            config=config, now_ms=NOW + 1, limit=20, min_score=0, min_recall_count=1,
            min_unique_queries=0, for_publication=publication,
        )]

    assert rank() == ["boundary"]
    monkeypatch.setattr(Path, "read_text", pause_after_read)
    with ThreadPoolExecutor(max_workers=1) as executor:
        worker = executor.submit(rank)
        try:
            assert started.wait(10)
            repair = repair_short_term_promotion_artifacts(
                config, NOW + 2, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY
            )
            assert repair.removed_dangling_entries == 1
        finally:
            resume.set()
        assert worker.result(timeout=10) == ["boundary"]
    assert rank() == ["boundary"]
