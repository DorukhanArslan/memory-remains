"""Inspect and archive the session corpus without losing its original files."""
from __future__ import annotations

import errno
from pathlib import Path
import stat
from uuid import uuid4

from memory_remains.consolidation._util import iso_ms
from memory_remains.consolidation.corpus_archive import prepare_corpus_archive
from memory_remains.consolidation.dreaming_repair import prune_archived_recall_entries, resume_corpus_cleanup
from memory_remains.consolidation.session_ingestion import SESSION_CORPUS_RELATIVE_DIR, SESSION_INGESTION_STATE_RELATIVE_PATH
from memory_remains.consolidation.store import memory_workspace_lock, promotion_lock_path, recall_store_path


def _directory(workspace: Path) -> Path:
    if not workspace.is_absolute():
        raise ValueError("workspaceDir must be an absolute path")
    return workspace.resolve()


def _artifact(workspace: Path, name: str | Path) -> Path:
    candidate = workspace / name
    if candidate.parent.resolve() != candidate.parent:
        raise ValueError(f"Refusing to use symlinked artifact directory: {candidate.parent}")
    return candidate


def _diary(workspace: Path) -> Path | None:
    return next((workspace / name for name in ("DREAMS.md", "dreams.md") if (workspace / name).exists()), None)


def audit_dreaming_artifacts(workspace: Path) -> dict:
    """Count contaminated session-corpus lines and report the original artifact locations."""
    workspace = _directory(workspace)
    corpus = _artifact(workspace, SESSION_CORPUS_RELATIVE_DIR)
    ingestion = _artifact(workspace, SESSION_INGESTION_STATE_RELATIVE_PATH)
    diary = _diary(workspace)
    issues = []
    counts = []
    files = []
    try:
        if corpus.is_symlink():
            raise ValueError(f"Refusing to inspect symlinked path: {corpus}")
        files = sorted(p for p in corpus.iterdir() if not p.is_symlink() and p.is_file() and p.suffix == ".txt")
        for file in files:
            counts.append(sum("Write a dream diary entry from these memory fragments" in line
                              and "dreaming-narrative-" in line
                              for line in file.read_bytes().decode("utf-8", "replace").splitlines()))
    except FileNotFoundError:
        pass
    except OSError as exc:
        code = errno.errorcode.get(exc.errno, "error")
        issues.append({"severity": "error", "code": "dreaming-session-corpus-unreadable",
                       "message": f"Dreaming session corpus could not be inspected: {code}.", "fixable": False})
    total = sum(counts)
    if total:
        issues.append({"severity": "warn", "code": "dreaming-session-corpus-self-ingested",
                       "message": f"Dreaming session corpus appears to contain self-ingested narrative "
                                  f"content ({total} suspicious line{'s' if total != 1 else ''}).", "fixable": True})
    return {**({"dreamsPath": str(diary)} if diary else {}), "sessionCorpusDir": str(corpus),
            "sessionCorpusFileCount": len(files), "suspiciousSessionCorpusFileCount": sum(n > 0 for n in counts),
            "suspiciousSessionCorpusLineCount": total, "sessionIngestionPath": str(ingestion),
            "sessionIngestionExists": ingestion.exists(), "issues": issues}


def repair_dreaming_artifacts(workspace: Path, *, now_ms: int, archive_diary: bool = False) -> dict:
    """Archive sources and retire their stale recall evidence under the workspace lock."""
    workspace = _directory(workspace)
    stamp = iso_ms(now_ms).replace(":", "-").replace(".", "-")
    archive = _artifact(workspace, Path(".openclaw-repair/dreaming") / stamp)
    archived: list[str] = []
    warnings: list[str] = []

    def move(target: Path) -> bool:
        pending = None
        try:
            target = _artifact(workspace, target.relative_to(workspace))
            mode = target.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"Refusing to archive symlinked path: {target}")
            if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                raise ValueError(f"Refusing to archive non-file artifact: {target}")
            if archive.is_symlink():
                raise ValueError(f"Refusing to use symlinked archive directory: {archive}")
            archive.mkdir(parents=True, exist_ok=True)
            destination = archive / f"{target.name}.{uuid4()}"
            if target == workspace / SESSION_CORPUS_RELATIVE_DIR:
                resume_corpus_cleanup(workspace)
                pending = prepare_corpus_archive(recall_store_path(workspace), destination)
            try:
                target.rename(destination)
            except OSError:
                if pending and not destination.exists():
                    pending.finish()
                raise
            archived.append(str(destination))
        except FileNotFoundError:
            return False
        except (ValueError, OSError) as exc:
            warnings.append(str(exc))
            return False
        try:
            prune_archived_recall_entries(workspace, target, now_ms, pending)
        except Exception as exc:
            warnings.append(
                f"Archive completed but recall cleanup failed for {target.name}. "
                f"Run repair_workspace_recall or wait for the next managed deep sweep. "
                f"If the recall store is unreadable, restore and repair it before reusing the path. {exc}"
            )
        return True

    # Lock acquisition itself creates files in the artifact directory.
    lock = promotion_lock_path(workspace)
    corpus = ingestion = did_diary = False
    try:
        _artifact(workspace, lock.relative_to(workspace))
        for path in (lock, lock.with_name(lock.name + ".guard")):
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ValueError(f"Refusing to use unsafe workspace lock: {path}")
    except (ValueError, OSError) as exc:
        warnings.append(str(exc))
    if not warnings and (lock.parent.exists() or (archive_diary and _diary(workspace))):
        with memory_workspace_lock(workspace, now_ms=now_ms):
            corpus = move(workspace / SESSION_CORPUS_RELATIVE_DIR)
            ingestion = move(workspace / SESSION_INGESTION_STATE_RELATIVE_PATH)
            diary = _diary(workspace) if archive_diary else None
            did_diary = move(diary) if diary else False
    return {"changed": bool(archived), "archiveDir": str(archive), "archivedDreamsDiary": did_diary,
            "archivedSessionCorpus": corpus, "archivedSessionIngestion": ingestion,
            "archivedPaths": archived, "warnings": warnings}
