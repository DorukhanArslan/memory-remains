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
