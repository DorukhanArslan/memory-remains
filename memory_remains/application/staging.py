"""Staged replacement of host-owned projections in a dedicated local subject."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains.consolidation.store import SHORT_TERM_LOCK_RELATIVE_PATH, memory_workspace_lock
from memory_remains.live import SubjectMemory, _validate_safe_id
from memory_remains.memory_paths import is_daily_memory_path
from memory_remains.privacy import in_private_session
from memory_remains.project_name import workspace_state_dir
from memory_remains.workspace import check_writable_memory_file, workspace_index_lock

from .native import NativePostgresStorage
from .postgres import _DIRECTORIES, _DURABLE
from .preferences import Preferences
from .records import _references
from .sqlite_records import SQLiteRecords, _DATABASE

_LOCK = SHORT_TERM_LOCK_RELATIVE_PATH
_DB_FILES = {Path(_DATABASE + suffix) for suffix in ("", "-wal", "-shm", "-journal")}
_RETAIN = {*_DB_FILES, _LOCK, Path(str(_LOCK) + ".guard"), _LOCK.parent / "automatic.lock"}


@dataclass
class SubjectUpdate:
    """Read previous settings and write the replacement projection to subject."""

    previous: SubjectMemory | None
    subject: SubjectMemory
    _publish: Callable[[], None] | None = field(repr=False)

    def publish(self) -> None:
        """Publish once before the host commit. Exceptions in the block restore the old state."""
        if self._publish is None or in_private_session():
            raise RuntimeError("Subject update is closed, private or already published")
        publish, self._publish = self._publish, None
        publish()


def _check_workspace(base: Path, subject_id: str) -> Path:
    _validate_safe_id(subject_id, label="subject_id")
    if base.is_symlink():
        raise ValueError("A workspace cannot be a symlink")
    prefix = f"subjects/{subject_id}"
    for name in ("USER.md", "MEMORY.md", *(p.as_posix() for p in _RETAIN)):
        check_writable_memory_file(base, f"{prefix}/{name}")
    current = base / prefix
    state = workspace_state_dir(current).name
    for suffix in ("", "-wal", "-shm", "-journal"):
        check_writable_memory_file(current, f"{state}/main.sqlite{suffix}")
    return current


def _old_paths(current: Path, profile_only: bool) -> Iterator[Path]:
    if profile_only:
        if (current / "USER.md").exists():
            yield current / "USER.md"
        return

    # Never move whole directories. A backup must not silently adopt unrelated
    # files or unlink a database or lock still used by another reader.
    state = workspace_state_dir(current).name
    directories = [current]
    while directories:
        for path in directories.pop().iterdir():
            relative = path.relative_to(current)
            name = relative.as_posix()
            if name in _DIRECTORIES or name == state:
                if path.is_symlink() or not path.is_dir():
                    raise ValueError(f"Unsafe projection directory: {name}")
                directories.append(path)
            elif relative not in _RETAIN:
                if name != f"{state}/main.sqlite" and (
                    not _DURABLE.fullmatch(name) or name == "PROACTIVE_PREFERENCES.md"
                ):
                    raise ValueError(f"Unmanaged subject path: {name}")
                check_writable_memory_file(current, name)
                yield path


@contextmanager
def _retirement(
    current: Path, storage: NativePostgresStorage | None, retire: list[str], refs: set[str]
) -> Iterator[set[str]]:
    """Keep the selected writer transaction open through the host update."""
    if storage is not None:
        from . import ApplicationMemory

        with ApplicationMemory.open(storage=storage, subject_id=current.name) as app:
            if retire:
                app.forget_many(reference_ids=retire)
            yield app.records.forgotten(list(refs))
    else:
        records = SQLiteRecords(current)
        denied = records.forgotten(list(refs)) if refs else set()
        if retire:
            with records.retirement(retire) as (links, _):
                yield denied.union(links)
        else:
            yield denied


@contextmanager
def _publish(
    current: Path,
    subject: SubjectMemory,
    previous: SubjectMemory | None,
    backup: Path,
    profile_only: bool,
    retire: list[str],
    storage: NativePostgresStorage | None,
) -> Iterator[None]:
    fresh = subject.memory.workspace.root
    preferences = Preferences(subject)
    # The fresh profile cannot consult the live deletion markers on its own.
    refs = {ref for group in preferences.snapshot().sources.values() for ref in group}
    refs.update(ref for revision in preferences.history() for ref in revision.source_ids)
    with ExitStack() as undo:
        with _retirement(current, storage, retire, refs) as denied:
            if denied:
                preferences.purge_sources(denied)
            files = [fresh / "USER.md"]
            if not profile_only:
                files.append(fresh / "MEMORY.md")
                files.extend(
                    path
                    for path in (fresh / "memory").iterdir()
                    if is_daily_memory_path(path.relative_to(fresh).as_posix())
                )
            refresh = None
            if profile_only and previous is not None:
                memory = previous.memory
                status = memory.store.index_identity()["status"]
                if status == "mismatched":
                    raise ValueError("Profile publication requires a matching local index")
                if status == "valid":
                    # Existing readers must not see the old USER.md between the
                    # host commit and the next cold open. Restore it last on rollback.
                    refresh = partial(
                        memory.store.reindex_sources,
                        memory.workspace,
                        sources=("memory",),
                        paths=("USER.md",),
                    )
                    undo.callback(refresh)
            for path in list(_old_paths(current, profile_only)):
                saved = backup / path.relative_to(current)
                saved.parent.mkdir(parents=True, exist_ok=True)
                path.replace(saved)
                undo.callback(saved.replace, path)
            for path in files:
                relative = path.relative_to(fresh)
                check_writable_memory_file(fresh, relative.as_posix())
                if path.exists():
                    target = current / relative
                    path.replace(target)
                    undo.callback(target.replace, path)
            if refresh:
                refresh()
            yield
        undo.pop_all()


@contextmanager
def stage_subject_update(
    *,
    workspace_dir: str | Path,
    subject_id: str,
    profile_only: bool,
    retire: Collection[str] = (),
    storage: NativePostgresStorage | None = None,
) -> Iterator[SubjectUpdate]:
    """Replace USER.md or rebuild a dedicated, host-owned projection from approved data.

    Full replacement rejects unmanaged paths and replaces old managed notes,
    Dreaming artifacts and the local core index. It keeps the application record
    database and active locks. Publish only USER.md, MEMORY.md and canonical daily files.
    The caller owns the transcript and must serialize subject access. For local
    records, commit the host update after publish() inside this block. Separate
    databases need host crash recovery. For native records, bind storage to the
    caller's transaction and save the temporary projection there too. An exception
    in the block rolls back retirement and restores the old files.
    """
    if storage is not None and not isinstance(storage, NativePostgresStorage):
        raise TypeError("Staged external records require native PostgreSQL storage")
    roots = _references(retire)
    if in_private_session() or type(profile_only) is not bool or (profile_only and roots):
        raise ValueError("Invalid or private subject update")
    base = Path(workspace_dir).absolute()
    current = _check_workspace(base, subject_id)
    with workspace_index_lock(current), memory_workspace_lock(current), ExitStack() as stack:
        scratch = Path(stack.enter_context(TemporaryDirectory(dir=base)))
        old = None
        if (
            (current / "USER.md").exists()
            or (current / "MEMORY.md").exists()
            or (workspace_state_dir(current) / "main.sqlite").exists()
        ):
            old = stack.enter_context(
                SubjectMemory.open(
                    workspace_dir=base, subject_id=subject_id, initialize=False, reindex=False
                )
            )
        new = stack.enter_context(SubjectMemory.open(workspace_dir=scratch, subject_id=subject_id))

        def publish() -> None:
            _check_workspace(base, subject_id)
            _check_workspace(scratch, subject_id)
            stack.enter_context(
                _publish(current, new, old, scratch / "previous", profile_only, roots, storage)
            )

        update = SubjectUpdate(old, new, publish)
        try:
            yield update
        finally:
            update._publish = None
