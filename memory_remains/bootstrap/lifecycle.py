"""Seed the workspace from host templates and track bootstrap completion.

New workspaces store setup state in .memory-remains/workspace-state.json.
Existing workspaces keep their state directory. The SDK checks for an
unfinished state migration before each operation. Use
migrate_legacy_workspace_state to import an existing OpenClaw workspace.

The host supplies templates and owns workspace attestations and Git setup.
Configured workspaces can retire an unchanged BOOTSTRAP.md template.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
import threading
import time
import unicodedata
import uuid
from collections.abc import Collection, Iterator, Mapping
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from memory_remains.bootstrap._js import JS_WHITESPACE, js_json_stringify, js_trim, js_utf8_encode
from memory_remains.bootstrap.files import exact_workspace_entry_exists, read_workspace_bootstrap_file
from memory_remains.bootstrap.layout import AGENTS_FILENAME, DEFAULT_WORKSPACE_LAYOUT, WorkspaceLayout
from memory_remains.project_name import workspace_state_dir

WORKSPACE_STATE_VERSION = 1
MEMORY_REMAINS_WORKSPACE_STATE_FILENAME = "workspace-state.json"
MEMORY_CORE_WORKSPACE_STATE_FILENAME = MEMORY_REMAINS_WORKSPACE_STATE_FILENAME
# src/agents/workspace-legacy-state.ts: retired upstream setup files, read only by doctor.
OPENCLAW_WORKSPACE_STATE_FILENAME = "openclaw-workspace-state.json"
OPENCLAW_LEGACY_WORKSPACE_STATE_DIRNAME = ".openclaw"
OPENCLAW_LEGACY_WORKSPACE_STATE_FILENAME = "workspace-state.json"
WORKSPACE_DOCTOR_CLAIM_SUFFIX = ".doctor-importing"
# src/infra/state-migrations.workspace-setup-files.ts SETUP_MAX_BYTES.
LEGACY_WORKSPACE_SETUP_MAX_BYTES = 64 * 1024

BootstrapStatus = Literal["pending", "complete"]


@dataclass(frozen=True)
class WorkspaceSetupState:
    """``{version: 1, bootstrapSeededAt?, setupCompletedAt?}`` as upstream stores it."""

    version: int = WORKSPACE_STATE_VERSION
    bootstrap_seeded_at: str | None = None
    setup_completed_at: str | None = None

    @property
    def has_marker(self) -> bool:
        return bool(self.bootstrap_seeded_at or self.setup_completed_at)

    @property
    def setup_completed(self) -> bool:
        value = self.setup_completed_at
        return isinstance(value, str) and bool(js_trim(value))

    def to_json(self) -> dict[str, object]:
        data: dict[str, object] = {"version": WORKSPACE_STATE_VERSION}
        if self.bootstrap_seeded_at is not None:
            data["bootstrapSeededAt"] = self.bootstrap_seeded_at
        if self.setup_completed_at is not None:
            data["setupCompletedAt"] = self.setup_completed_at
        return data


@dataclass(frozen=True)
class WorkspaceInitResult:
    """Outcome of :func:`initialize_agent_workspace`.

    ``created_files`` and ``created_dirs`` name what this call created, in
    creation order. ``bootstrap_removed`` is true when completion evidence made
    the reconcile step delete BOOTSTRAP.md. ``bootstrap_pending`` is the ensure
    decision, which can differ from a separate bootstrap status query when
    seeding was disabled. Directory-only implicit provisioning skips state and
    status reads, so both fields are ``None`` for that new mode.
    """

    root: Path
    created_files: tuple[str, ...]
    created_dirs: tuple[str, ...]
    bootstrap_seeded: bool
    bootstrap_removed: bool
    state: WorkspaceSetupState | None
    bootstrap_status: BootstrapStatus | None
    bootstrap_pending: bool = False


class WorkspaceBootstrapSeedConflictError(RuntimeError):
    """Approved creation instructions conflict with a preserved workspace file."""


def strip_template_front_matter(content: str) -> str:
    """Port of ``stripFrontMatter`` (workspace.ts:106-118)."""
    if not content.startswith("---"):
        return content
    end_index = content.find("\n---", 3)
    if end_index == -1:
        return content
    return content[end_index + len("\n---") :].lstrip(JS_WHITESPACE)


def _iso_from_ms(now_ms: int | float) -> str:
    moment = datetime.fromtimestamp(int(now_ms) / 1000, tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(now_ms) % 1000:03d}Z"


def _root_path(root: str | os.PathLike[str]) -> Path:
    return Path(os.path.abspath(os.path.expanduser(os.fspath(root))))


def _state_path(root: Path) -> Path:
    return workspace_state_dir(root) / MEMORY_REMAINS_WORKSPACE_STATE_FILENAME


def legacy_workspace_state_paths(root: str | os.PathLike[str]) -> tuple[Path, Path]:
    """Upstream's retired setup files for a workspace (``resolveLegacyWorkspaceSourcePaths``).

    Bound to the canonical (real) workspace path like upstream's ``setupStatePaths``.
    """
    canonical = Path(os.path.realpath(_root_path(root)))
    return (
        canonical / OPENCLAW_WORKSPACE_STATE_FILENAME,
        canonical / OPENCLAW_LEGACY_WORKSPACE_STATE_DIRNAME / OPENCLAW_LEGACY_WORKSPACE_STATE_FILENAME,
    )


def _path_may_exist(path: Path) -> bool:
    # pathMayExistSync (src/infra/path-existence.ts): only a definite ENOENT means absent.
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _doctor_profile() -> str | None:
    profile = os.environ.get("OPENCLAW_PROFILE", "").strip()
    if profile.lower() != "default" and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", profile):
        return profile
    return None


def _doctor_repair_command() -> str:
    container = os.environ.get("OPENCLAW_CONTAINER_HINT", "").strip()
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", container):
        return f"openclaw --container {container} doctor --fix"
    profile = _doctor_profile()
    return f"openclaw --profile {profile} doctor --fix" if profile else "openclaw doctor --fix"


class StartupMaintenanceRequiredError(RuntimeError):
    """A legacy workspace needs explicit migration before a setup read or write.

    An OpenClaw host can run its Doctor. A standalone Python host can call
    ``error.repair()`` to import the same source into its SDK workspace.
    """

    def __init__(self, workspace_dir: str, blocked_paths: tuple[str, ...]):
        super().__init__(workspace_dir, blocked_paths)
        self.code = "gateway.maintenance_required"
        self.kind = "legacy-workspace"

    @property
    def workspace_dir(self) -> str:
        return self.args[0]

    @property
    def blocked_paths(self) -> tuple[str, ...]:
        return self.args[1]

    def __str__(self) -> str:
        return f"Legacy workspace setup state requires migration for {self.workspace_dir}; run {_doctor_repair_command()}."

    def repair(self) -> LegacyWorkspaceStateMigration:
        """Import into the owning SDK workspace, preserving existing state and source bytes."""
        return migrate_legacy_workspace_state(self.workspace_dir)


# Preserve the catch type and constructor used by existing Python callers.
WorkspaceStateMigrationRequiredError = StartupMaintenanceRequiredError


def assert_no_unmigrated_workspace_state(root: str | os.PathLike[str]) -> None:
    """Fail closed while an upstream legacy setup file or its doctor claim exists.

    Deviation: checked on every call; upstream skips source sets it already found clean in
    this process (``checkedWorkspaceSourceSets``).
    """
    blocked = tuple(
        str(candidate)
        for source in legacy_workspace_state_paths(root)
        for candidate in (source, Path(f"{source}{WORKSPACE_DOCTOR_CLAIM_SUFFIX}"))
        if _path_may_exist(candidate)
    )
    if blocked:
        raise WorkspaceStateMigrationRequiredError(
            os.path.realpath(_root_path(root)), blocked
        )


def _reject_constant(value: str) -> object:
    raise ValueError(f"invalid JSON constant: {value}")


def _parse_state(raw: str) -> WorkspaceSetupState | None:
    """Parse the SDK setup state file (the pin's ``parseWorkspaceSetupState`` shape)."""
    try:
        parsed = json.loads(raw, parse_constant=_reject_constant)
    except ValueError:
        return None
    if isinstance(parsed, list):
        return WorkspaceSetupState()
    if not isinstance(parsed, dict):
        return None

    def string_value(key: str) -> str | None:
        value = parsed.get(key)
        return value if isinstance(value, str) else None

    return WorkspaceSetupState(
        bootstrap_seeded_at=string_value("bootstrapSeededAt"),
        setup_completed_at=string_value("setupCompletedAt"),
    )


def _read_state_file(path: Path) -> WorkspaceSetupState | None:
    try:
        raw = path.read_bytes().decode("utf-8", errors="replace")
    except (FileNotFoundError, NotADirectoryError):
        return None
    return _parse_state(raw)


def _check_setup_root(root: Path, expected: os.stat_result) -> None:
    try:
        if os.path.samestat(root.stat(), expected):
            active = getattr(_setup_writers, "active", {})
            state = active.get((expected.st_dev, expected.st_ino))
            if state is None or os.path.samestat(workspace_state_dir(root).lstat(), state):
                return
    except OSError:
        pass
    raise WorkspaceBootstrapSeedConflictError("The workspace changed during setup")


_setup_writers = threading.local()


@contextmanager
def _setup_writer(root: Path) -> Iterator[os.stat_result]:
    """Queue cooperating setup and migration writers by physical workspace.

    Lock the setup state directory on POSIX. The root belongs to curation
    and can be locked by a live publisher while a second host is opening
    the workspace to check its recovery status.
    """
    expected = root.stat()
    key = expected.st_dev, expected.st_ino
    active = getattr(_setup_writers, "active", {})
    if key in active:
        raise WorkspaceBootstrapSeedConflictError("Recursive workspace setup cannot publish state")
    _setup_writers.active = {**active, key: None}
    try:
        with ExitStack() as stack:
            try:
                import fcntl
            except ImportError:
                from memory_remains._file_lock import exclusive_file_lock

                lock = _state_path(root).with_suffix(".lock")
                lock.parent.mkdir(parents=True, exist_ok=True)
                handle = stack.enter_context(lock.open("a+b"))
                stack.enter_context(exclusive_file_lock(handle))
            else:
                directory = workspace_state_dir(root)
                _check_setup_root(root, expected)
                directory.mkdir(exist_ok=True)
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(directory, flags)
                stack.callback(os.close, fd)
                _setup_writers.active[key] = os.fstat(fd)
                fcntl.flock(fd, fcntl.LOCK_EX)
            _check_setup_root(root, expected)
            yield expected
    finally:
        _setup_writers.active = active


def _write_state(
    root: Path, state: WorkspaceSetupState, *, expected_root: os.stat_result | None = None
) -> None:
    """``JSON.stringify(state, null, 2) + "\\n"``, written atomically."""
    if expected_root is not None:
        _check_setup_root(root, expected_root)
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = js_json_stringify(state.to_json(), indent=2) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(js_utf8_encode(content))
        if expected_root is not None:
            _check_setup_root(root, expected_root)
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def read_stored_workspace_setup_state(root: str | os.PathLike[str]) -> WorkspaceSetupState:
    """The stored setup state, without the legacy-state gate.

    Upstream ``readWorkspaceStateSnapshot(dir).setup`` (``src/agents/workspace-state-store.ts``,
    the SQLite row); memory-remains reads ``<root>/.memory-remains/workspace-state.json`` (absent,
    unreadable as a directory, or not a JSON object: no markers).
    """
    return _read_state_file(_state_path(_root_path(root))) or WorkspaceSetupState()


def _doctor_workspace_setup(root: Path) -> WorkspaceSetupState | None:
    """Read milestones imported for this workspace by the official OpenClaw Doctor."""
    home = Path((os.getenv("OPENCLAW_HOME") or "~").strip() or "~").expanduser()
    override = (os.getenv("OPENCLAW_STATE_DIR") or "").strip()
    if override:
        state_dir = home / override[2:] if override == "~" or override.startswith("~/") else Path(override)
    elif profile := _doctor_profile():
        state_dir = home / f".openclaw-{profile}"
    else:
        state_dir = home / ".openclaw"
        if not state_dir.exists() and (home / ".clawdbot").is_dir():
            state_dir = home / ".clawdbot"
    database = state_dir / "state" / "openclaw.sqlite"
    try:
        database.stat()
    except FileNotFoundError:
        return None
    workspace = unicodedata.normalize("NFC", os.path.realpath(root))
    if os.name == "nt":
        workspace = workspace.lower()
    workspace_key = hashlib.sha256(workspace.encode("utf-8")).hexdigest()
    # Keep source paths in their original filesystem spelling, including decomposed Unicode.
    sources = [str(path) for path in legacy_workspace_state_paths(root)]
    with closing(sqlite3.connect(database.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        row = db.execute(
            """SELECT version, bootstrap_seeded_at, setup_completed_at FROM workspace_setup_state
               WHERE workspace_key = ? AND workspace_path = ?
                 AND EXISTS (SELECT 1 FROM migration_sources
                             WHERE migration_kind = 'legacy-workspace-setup-files'
                               AND target_table = 'workspace_setup_state'
                               AND status = 'completed' AND removed_source = 1
                               AND source_path IN (?, ?))""",
            (workspace_key, workspace, *sources),
        ).fetchone()
    if row is None:
        return None
    if row[0] != WORKSPACE_STATE_VERSION:
        raise WorkspaceStateMigrationError("unsupported migrated workspace setup version")
    return WorkspaceSetupState(
        bootstrap_seeded_at=_parse_legacy_iso_timestamp(row[1], "bootstrap timestamp"),
        setup_completed_at=_parse_legacy_iso_timestamp(row[2], "completion timestamp"),
    )


def read_workspace_setup_state(root: str | os.PathLike[str]) -> WorkspaceSetupState:
    """Setup state of a workspace (upstream ``readCanonicalWorkspaceStateSnapshot().setup``).

    Raises :class:`WorkspaceStateMigrationRequiredError` while upstream's retired JSON state
    is present, then reads the SDK state. When it has none, a matching completed
    official Doctor migration for this workspace can supply the preserved setup milestones.
    """
    root_path = _root_path(root)
    assert_no_unmigrated_workspace_state(root_path)
    stored = _read_state_file(_state_path(root_path))
    return stored or _doctor_workspace_setup(root_path) or WorkspaceSetupState()


def is_workspace_setup_completed(root: str | os.PathLike[str]) -> bool:
    """Port of ``isWorkspaceSetupCompleted`` (``src/agents/workspace.ts``)."""
    return read_workspace_setup_state(root).setup_completed


def is_workspace_setup_completed_for_context(root: str | os.PathLike[str]) -> bool:
    """Context selection treats an unavailable setup record as incomplete."""
    try:
        return is_workspace_setup_completed(root)
    except (OSError, sqlite3.DatabaseError, WorkspaceStateMigrationError, WorkspaceStateMigrationRequiredError):
        return False


def bootstrap_status(
    root: str | os.PathLike[str], layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT
) -> BootstrapStatus:
    """Port of ``resolveWorkspaceBootstrapStatus`` (``src/agents/workspace.ts``)."""
    root_path = _root_path(root)
    setup_completed = read_workspace_setup_state(root_path).setup_completed
    return "pending" if not setup_completed and _path_may_exist(root_path / layout.bootstrap_file) else "complete"


def _write_file_if_missing(path: Path, content: str) -> bool:
    from memory_remains.atomic_publication import publish_bootstrap_file

    return publish_bootstrap_file(path, content)


def _differs_from_template(path: Path, template: str) -> bool:
    try:
        return path.read_bytes().decode("utf-8", errors="replace") != template
    except FileNotFoundError:
        return False


def _has_skill_evidence(root: Path) -> bool:
    try:
        entries = list(os.scandir(root / "skills"))
    except OSError:
        return False
    for entry in entries:
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if is_dir and os.path.exists(root / "skills" / entry.name / "SKILL.md"):
            return True
    return False


def has_workspace_user_content_evidence(
    root: str | os.PathLike[str],
    *,
    include_git: bool = False,
    layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT,
) -> bool:
    """``memory/``, exact ``MEMORY.md``, a ``skills/*/SKILL.md`` (``.git`` optional)."""
    root_path = _root_path(root)
    indicators = [root_path / "memory"]
    if include_git:
        indicators.append(root_path / ".git")
    if any(os.path.exists(indicator) for indicator in indicators):
        return True
    if exact_workspace_entry_exists(root_path, layout.memory_file):
        return True
    return _has_skill_evidence(root_path)


def _resolve_templates(
    layout: WorkspaceLayout, templates: Mapping[str, str] | None
) -> dict[str, str]:
    supplied = dict(templates or {})
    unknown = set(supplied) - set(layout.seed_order) - {layout.bootstrap_file}
    if unknown:
        raise ValueError(f"templates for files outside the layout: {sorted(unknown)}")
    names = (*layout.seed_order, layout.bootstrap_file)
    return {name: strip_template_front_matter(supplied.get(name, "")) for name in names}


def workspace_profile_looks_configured(
    root: str | os.PathLike[str],
    *,
    layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT,
    templates: Mapping[str, str] | None = None,
    include_git_evidence: bool = False,
) -> bool:
    """Port of ``workspaceProfileLooksConfigured`` (workspace.ts:332-347).

    True when any profile file (SOUL.md, IDENTITY.md, USER.md) differs from its
    template (a missing file does not differ) or user-content evidence exists.
    """
    root_path = _root_path(root)
    resolved = _resolve_templates(layout, templates)
    if any(
        _differs_from_template(root_path / name, resolved.get(name, ""))
        for name in layout.profile_files
    ):
        return True
    return has_workspace_user_content_evidence(
        root_path, include_git=include_git_evidence, layout=layout
    )


def _bootstrap_template_identity(path: Path, template: bytes) -> tuple[int, int, int, int] | None:
    """Only a stable, singly linked regular file can be an unchanged template."""
    def identity(info: os.stat_result) -> tuple[int, int, int, int] | None:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(template):
            return None
        return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns

    try:
        original = identity(path.lstat())
        if original is None:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            if identity(os.fstat(handle.fileno())) != original or handle.read(len(template) + 1) != template:
                return None
        return original if identity(path.lstat()) == original else None
    except OSError:
        return None


def _restore_checklist(staged: Path, path: Path, workspace: os.stat_result) -> None:
    """Move the checked-out file back only if the public slot is still vacant."""
    from memory_remains.atomic_publication import _rename_no_replace

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    target = os.open(path.parent, flags)
    try:
        if not os.path.samestat(os.fstat(target), workspace):
            raise WorkspaceBootstrapSeedConflictError("The workspace changed during setup")
        source = os.open(staged.parent.name, flags | getattr(os, "O_NOFOLLOW", 0), dir_fd=target)
        try:
            _rename_no_replace(source, staged.name, path.name, destination_fd=target)
        finally:
            os.close(source)
    finally:
        os.close(target)


def _retire_template(
    path: Path,
    template: bytes,
    original: tuple[int, int, int, int],
    workspace: os.stat_result,
) -> Literal["removed", "changed", "retained"]:
    """Detach the candidate before cleanup. Never unlink the public checklist name."""
    root = path.parent
    _check_setup_root(root, workspace)
    try:
        folder = Path(tempfile.mkdtemp(prefix=".bootstrap-cleanup-", dir=root))
    except OSError:
        return "retained" if _bootstrap_template_identity(path, template) == original else "changed"
    staged = folder / path.name
    try:
        _check_setup_root(root, workspace)
        try:
            os.rename(path, staged)
        except OSError:
            return "retained" if _bootstrap_template_identity(path, template) == original else "changed"
        # A rename changes ctime. Validate the inode, modification time and
        # exact bytes again in case an editor won the race to the old name.
        current = _bootstrap_template_identity(staged, template)
        unchanged = current is not None and current[:3] == original[:3]
        if unchanged:
            try:
                os.unlink(staged)
            except OSError:
                _check_setup_root(root, workspace)
            else:
                return "changed" if _path_may_exist(path) else "removed"
        _check_setup_root(root, workspace)
        if unchanged and _path_may_exist(path) and _bootstrap_template_identity(staged, template) == current:
            # A new checklist already won. Only the original template is in staging.
            try:
                os.unlink(staged)
            except OSError:
                pass
            return "changed"
        try:
            _restore_checklist(staged, path, workspace)
        except (OSError, RuntimeError) as exc:
            raise WorkspaceBootstrapSeedConflictError(
                f"Cannot restore the workspace checklist. Preserved a copy at {staged}"
            ) from exc
        restored = _bootstrap_template_identity(path, template)
        return "retained" if unchanged and restored and restored[:3] == original[:3] else "changed"
    finally:
        # A failed restore may own unique user data. Remove only empty directories.
        try:
            folder.rmdir()
        except OSError:
            pass


@dataclass(frozen=True)
class _ReconcileResult:
    repaired: bool
    bootstrap_exists: bool
    state: WorkspaceSetupState
    bootstrap_removed: bool = False


def _reconcile_completion_state(
    root: Path,
    *,
    layout: WorkspaceLayout,
    templates: Mapping[str, str],
    state: WorkspaceSetupState,
    bootstrap_exists: bool,
    workspace: os.stat_result,
    now_iso: str,
) -> _ReconcileResult:
    """Reconcile an outstanding first run against the host's resolved template."""
    if state.setup_completed:
        return _ReconcileResult(False, bootstrap_exists, state)
    if state.bootstrap_seeded_at and not bootstrap_exists:
        completed = replace(state, setup_completed_at=now_iso)
        _write_state(root, completed, expected_root=workspace)
        return _ReconcileResult(True, False, completed)
    if not bootstrap_exists:
        return _ReconcileResult(False, False, state)
    path = root / layout.bootstrap_file
    template = js_utf8_encode(templates[layout.bootstrap_file])
    original = _bootstrap_template_identity(path, template)
    if original is None or not workspace_profile_looks_configured(root, layout=layout, templates=templates):
        return _ReconcileResult(False, True, state)
    _check_setup_root(root, workspace)
    if _bootstrap_template_identity(path, template) != original:
        return _ReconcileResult(False, True, state)
    repaired = replace(
        state,
        bootstrap_seeded_at=state.bootstrap_seeded_at if state.bootstrap_seeded_at is not None else now_iso,
        setup_completed_at=now_iso,
    )
    _write_state(root, repaired, expected_root=workspace)
    _check_setup_root(root, workspace)

    def restore_pending() -> WorkspaceSetupState:
        # Only roll back our own completion. A new state belongs to its publisher.
        _check_setup_root(root, workspace)
        current = read_workspace_setup_state(root)
        if current == repaired:
            _write_state(root, state, expected_root=workspace)
            return state
        return current

    cleanup = "changed"
    if _bootstrap_template_identity(path, template) == original:
        try:
            cleanup = _retire_template(path, template, original, workspace)
        except WorkspaceBootstrapSeedConflictError:
            restore_pending()
            raise
    _check_setup_root(root, workspace)
    if cleanup == "changed" and _path_may_exist(path):
        return _ReconcileResult(True, True, restore_pending())
    return _ReconcileResult(True, cleanup == "retained", repaired, bootstrap_removed=cleanup == "removed")


def initialize_agent_workspace(
    root: str | os.PathLike[str],
    *,
    layout: WorkspaceLayout = DEFAULT_WORKSPACE_LAYOUT,
    templates: Mapping[str, str] | None = None,
    creation_templates: Mapping[str, str] | None = None,
    purpose: str | None = None,
    provisioning: Literal["standard", "runtime-managed-implicit"] = "standard",
    ensure_bootstrap_files: bool = True,
    seed_bootstrap: bool = True,
    skip_optional: bool | Collection[str] = False,
    now_ms: int | None = None,
) -> WorkspaceInitResult:
    """Seed a workspace and run the BOOTSTRAP.md lifecycle, like ``ensureAgentWorkspace``.

    The required file (AGENTS.md) is written when missing. Optional files
    (SOUL.md, IDENTITY.md, USER.md; with the memory-remains layout also
    PROACTIVE_PREFERENCES.md) are written unless ``skip_optional`` names them
    (``True`` = all) or setup is already complete. MEMORY.md is never seeded, and
    neither are the retired TOOLS.md and HEARTBEAT.md. Existing files are never overwritten. ``templates`` maps file names
    to host-supplied text; every file defaults to an empty template, so a
    workspace initialized without templates gets empty files. ``templates`` is the
    host's baseline for setup detection. ``creation_templates`` overrides only the
    creation-time AGENTS.md, SOUL.md and IDENTITY.md bytes and never changes that
    baseline. Existing files are preserved. ``purpose`` adds approved instructions
    to AGENTS.md and refuses a conflicting existing file or creation template.

    ``ensure_bootstrap_files=False`` provisions the directory and, when supplied,
    purpose instructions without seeding other files or changing setup state.
    ``provisioning="runtime-managed-implicit"`` provisions only the directory and
    skips setup reads as well as all bootstrap writes. Its result has ``state``
    and ``bootstrap_status`` set to ``None`` because those owners were not called.
    ``bootstrap_pending`` reports this ensure call's decision independently of
    a later status query; both provisioning modes report ``False``.

    BOOTSTRAP.md is written (from ``templates["BOOTSTRAP.md"]``, default empty)
    only when the state has neither ``bootstrapSeededAt`` nor
    ``setupCompletedAt``, BOOTSTRAP.md is absent, and the profile does not
    already look configured (a profile file differs from its template, or
    ``memory/``, ``MEMORY.md``, a workspace skill or ``.git`` exists). Create
    memory files after this call, or the workspace counts as configured.
    With an empty BOOTSTRAP.md template the workspace still reports
    ``pending`` until the file is removed or the profile is configured; pass
    ``seed_bootstrap=False`` (extension) when the host has no ritual. Where
    BOOTSTRAP.md would be written, setup is then marked complete instead, so
    optional files a user removes later are not recreated.

    When setup evidence appears, only an unchanged BOOTSTRAP.md matching the
    resolved template is eligible for cleanup. A customized or unreadable file
    keeps the first run pending until the host or user finishes it.
    Layout ``extra_dirs`` (extended layout: ``user/``, ``workspace/``) are created.

    Raises :class:`WorkspaceStateMigrationRequiredError`, before touching anything, while
    upstream's retired JSON setup state is in the workspace (upstream's ensure reads its
    canonical state first and fails the same way).
    """
    root_path = _root_path(root)
    purpose = js_trim(purpose) if purpose is not None else None
    if purpose and creation_templates is not None:
        raise WorkspaceBootstrapSeedConflictError(
            "A custom agent purpose requires a local workspace without a bundled role."
        )
    if provisioning == "runtime-managed-implicit":
        root_path.mkdir(parents=True, exist_ok=True)
        return WorkspaceInitResult(root_path, (), (), False, False, None, None, False)
    state = read_workspace_setup_state(root_path)
    root_path.mkdir(parents=True, exist_ok=True)
    stamp = _iso_from_ms(now_ms if now_ms is not None else time.time() * 1000)
    resolved = _resolve_templates(layout, templates)
    created_files: list[str] = []

    def publish_instructions(content: str) -> bool:
        text = f"# Agent purpose\n\n{purpose}\n\n{content}" if purpose else content
        target = root_path / AGENTS_FILENAME
        created = _write_file_if_missing(target, text)
        if purpose and not created:
            loaded = read_workspace_bootstrap_file(target, root_path)
            if loaded.status != "ok" or loaded.content != text:
                raise WorkspaceBootstrapSeedConflictError(
                    "Existing AGENTS.md was preserved. Choose a new workspace to seed the approved custom purpose."
                )
        return created

    if not ensure_bootstrap_files:
        if purpose and publish_instructions(resolved.get(AGENTS_FILENAME, "")):
            created_files.append(AGENTS_FILENAME)
        return WorkspaceInitResult(root_path, tuple(created_files), (), False, False,
            state, bootstrap_status(root_path, layout), False)

    creation = dict(resolved)
    for name in ("AGENTS.md", "SOUL.md", "IDENTITY.md"):
        override = (creation_templates or {}).get(name)
        if override is not None:
            creation[name] = override

    if skip_optional is True:
        skipped = set(layout.optional_files)
    elif skip_optional is False or skip_optional is None:
        skipped = set()
    elif isinstance(skip_optional, str):
        skipped = {skip_optional}
    else:
        skipped = set(skip_optional)
    # Re-read after admission. A previous writer may have finished while
    # this caller was waiting, including through a different workspace alias.
    with _setup_writer(root_path) as workspace:
        state = read_workspace_setup_state(root_path)
        # Completed setup: never recreate optional root files a user removed.
        if state.setup_completed:
            skipped.update(layout.optional_files)

        for name in layout.seed_order:
            if name in layout.optional_files and name in skipped:
                continue
            created = publish_instructions(creation[name]) if name == AGENTS_FILENAME else _write_file_if_missing(root_path / name, creation[name])
            if created:
                created_files.append(name)

        created_dirs: list[str] = []
        for dirname in layout.extra_dirs:
            target = root_path / dirname
            if not target.exists():
                target.mkdir(parents=True, exist_ok=True)
                created_dirs.append(dirname)

        _check_setup_root(root_path, workspace)
        dirty = False
        bootstrap_path = root_path / layout.bootstrap_file
        bootstrap_exists = _path_may_exist(bootstrap_path)
        bootstrap_seeded = False
        bootstrap_removed = False
        if not state.bootstrap_seeded_at and bootstrap_exists:
            state = replace(state, bootstrap_seeded_at=stamp)
            dirty = True

        if not state.setup_completed_at:
            repair = _reconcile_completion_state(
                root_path,
                layout=layout,
                templates=resolved,
                state=state,
                bootstrap_exists=bootstrap_exists,
                workspace=workspace,
                now_iso=stamp,
            )
            if repair.repaired:
                state = repair.state
                dirty = False
                bootstrap_exists = repair.bootstrap_exists
                bootstrap_removed = repair.bootstrap_removed

        if not state.bootstrap_seeded_at and not state.setup_completed_at and not bootstrap_exists:
            if workspace_profile_looks_configured(
                root_path, layout=layout, templates=resolved, include_git_evidence=True
            ):
                state = replace(state, setup_completed_at=stamp)
                dirty = True
            elif seed_bootstrap:
                wrote = _write_file_if_missing(bootstrap_path, resolved[layout.bootstrap_file])
                bootstrap_exists = True if wrote else os.path.exists(bootstrap_path)
                if wrote:
                    bootstrap_seeded = True
                    created_files.append(layout.bootstrap_file)
                if bootstrap_exists and not state.bootstrap_seeded_at:
                    state = replace(state, bootstrap_seeded_at=stamp)
                    dirty = True
            else:
                # Extension (seed_bootstrap=False): no first-run ritual means nothing
                # is pending, so setup completes here, as in the configured branch.
                state = replace(state, setup_completed_at=stamp)
                dirty = True

        _check_setup_root(root_path, workspace)
        if dirty:
            _write_state(root_path, state, expected_root=workspace)

        return WorkspaceInitResult(
            root=root_path,
            created_files=tuple(created_files),
            created_dirs=tuple(created_dirs),
            bootstrap_seeded=bootstrap_seeded,
            bootstrap_removed=bootstrap_removed,
            state=state,
            bootstrap_status=bootstrap_status(root_path, layout),
            bootstrap_pending=not bool(state.setup_completed_at) and bootstrap_exists,
        )


# --- legacy upstream setup state (doctor import) ---------------------------------------------


class WorkspaceStateMigrationError(RuntimeError):
    """A legacy setup file cannot be imported (doctor's refusal reasons)."""


@dataclass(frozen=True)
class LegacyWorkspaceStateMigration:
    """Outcome of :func:`migrate_legacy_workspace_state`.

    ``imported`` names the one source used to initialize the SDK setup state.
    If the SDK already has state, it only archives and removes the sources.
    ``archives`` lists the verified private archives beside the original paths.
    """

    sources: tuple[str, ...]
    imported: str | None
    archives: tuple[str, ...]
    state: WorkspaceSetupState


_ISO_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
_LEGACY_SETUP_FIELDS = frozenset(
    {"version", "bootstrapSeededAt", "setupCompletedAt", "onboardingCompletedAt"}
)


def _parse_legacy_iso_timestamp(value: object, field: str) -> str | None:
    """``parseIsoTimestamp`` (src/infra/state-migrations.workspace-setup-store.ts)."""
    if value is None:
        return None
    invalid = WorkspaceStateMigrationError(f"legacy workspace setup {field} is invalid")
    if not isinstance(value, str) or not value or not _ISO_TIMESTAMP_RE.match(value):
        raise invalid
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError as exc:
        raise invalid from exc
    return value


def parse_legacy_workspace_setup(raw: str) -> WorkspaceSetupState:
    """Port of doctor's ``parseSetup`` for a retired JSON setup file (strict, never lenient)."""
    try:
        value = json.loads(raw, parse_constant=_reject_constant)
    except ValueError as exc:
        raise WorkspaceStateMigrationError("legacy workspace setup contains invalid JSON") from exc
    if not isinstance(value, dict):
        raise WorkspaceStateMigrationError("legacy workspace setup is not an object")
    if any(key not in _LEGACY_SETUP_FIELDS for key in value):
        raise WorkspaceStateMigrationError("legacy workspace setup has an unexpected field")
    if "version" in value and (
        isinstance(value["version"], bool) or value["version"] != WORKSPACE_STATE_VERSION
    ):
        raise WorkspaceStateMigrationError("legacy workspace setup has an unsupported version")
    seeded = _parse_legacy_iso_timestamp(value.get("bootstrapSeededAt"), "bootstrap timestamp")
    completed = _parse_legacy_iso_timestamp(value.get("setupCompletedAt"), "completion timestamp")
    onboarding = _parse_legacy_iso_timestamp(
        value.get("onboardingCompletedAt"), "legacy completion timestamp"
    )
    if completed and onboarding and completed != onboarding:
        raise WorkspaceStateMigrationError(
            "legacy workspace setup has conflicting completion timestamps"
        )
    return WorkspaceSetupState(bootstrap_seeded_at=seeded, setup_completed_at=completed or onboarding)


def _read_legacy_source(path: Path) -> bytes:
    """``readBoundedRegularFile``: an unlinked regular file of at most 64 KiB, read no-follow."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LEGACY_WORKSPACE_SETUP_MAX_BYTES:
        raise WorkspaceStateMigrationError("legacy workspace source is not a safe regular file")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino, opened.st_size) != (info.st_dev, info.st_ino, info.st_size):
            raise WorkspaceStateMigrationError("legacy workspace source changed while reading")
        data = b""
        while len(data) <= info.st_size:
            chunk = os.read(fd, info.st_size + 1 - len(data))
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) != info.st_size:
        raise WorkspaceStateMigrationError("legacy workspace source ended unexpectedly")
    return data


@contextmanager
def _claim_legacy_source(
    source: Path, data: bytes, expected: os.stat_result, parent: os.stat_result,
) -> Iterator[Path]:
    """Move only the validated file into a private archive. Never unlink its public name."""
    from memory_remains.atomic_publication import _rename_no_replace

    claim = Path(f"{source}{WORKSPACE_DOCTOR_CLAIM_SUFFIX}")
    digest = hashlib.sha256(data).hexdigest()
    archive = Path(f"{source}.migrated.{digest}.{uuid.uuid4()}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    directory = os.open(source.parent, flags | getattr(os, "O_DIRECTORY", 0))
    try:
        if not os.path.samestat(parent, os.fstat(directory)):
            raise WorkspaceStateMigrationError("legacy workspace directory changed during migration")
        try:
            _rename_no_replace(directory, source.name, claim.name)
        except FileExistsError as exc:
            raise WorkspaceStateMigrationError(f"interrupted doctor claim left untouched: {claim}") from exc
        held = claim
        try:
            if (not os.path.samestat(expected, claim.lstat())
                    or _read_legacy_source(claim) != data or _path_may_exist(source)):
                raise WorkspaceStateMigrationError("legacy workspace source changed during migration")
            yield archive
            fd = os.open(claim.name, flags | getattr(os, "O_NONBLOCK", 0), dir_fd=directory)
            try:
                info = os.fstat(fd)
                if not os.path.samestat(expected, info) or info.st_nlink != 1:
                    raise WorkspaceStateMigrationError("legacy workspace claim changed during migration")
                os.fchmod(fd, 0o600)
                os.fsync(fd)
            finally:
                os.close(fd)
            _rename_no_replace(directory, claim.name, archive.name)
            held = archive
            if not os.path.samestat(expected, archive.lstat()) or _read_legacy_source(archive) != data:
                raise WorkspaceStateMigrationError("workspace setup archive differs from the claimed source")
        except BaseException:
            try:
                _rename_no_replace(directory, held.name, source.name)
            except OSError as exc:
                raise WorkspaceStateMigrationError(
                    f"Cannot restore the original legacy source. Check {source} and {held} before retrying"
                ) from exc
            raise
    finally:
        os.close(directory)


def migrate_legacy_workspace_state(root: str | os.PathLike[str]) -> LegacyWorkspaceStateMigration:
    """Import the old OpenClaw setup state into the SDK and remove the source JSON.

    Ports the setup part of doctor's ``migrateLegacyWorkspaceState``
    (``src/infra/state-migrations.workspace-setup*.ts``): sources in priority order
    (``openclaw-workspace-state.json``, then ``.openclaw/workspace-state.json``), each read as
    an unlinked regular file of at most 64 KiB, valid UTF-8, parsed strictly
    (:func:`parse_legacy_workspace_setup`; ``onboardingCompletedAt`` becomes
    ``setupCompletedAt``). The first source is imported unless memory-remains already has state;
    every source is then archived beside itself as ``<source>.migrated.<sha256>.<uuid>``
    (mode 0600, content hash verified) and removed. An interrupted upstream doctor claim
    (``<source>.doctor-importing``) is left alone and refused; so is any source that fails to
    parse, before anything is removed.
    """
    # Keep both state publication and the legacy source lookup on the same
    # physical workspace even if the caller later repoints its alias.
    root_path = Path(os.path.realpath(_root_path(root)))
    try:
        original = root_path.stat()
    except FileNotFoundError:
        return LegacyWorkspaceStateMigration((), None, (), WorkspaceSetupState())
    paths = legacy_workspace_state_paths(root_path)
    sources = [path for path in paths if _path_may_exist(path)]
    claims = [
        f"{path}{WORKSPACE_DOCTOR_CLAIM_SUFFIX}"
        for path in paths
        if _path_may_exist(Path(f"{path}{WORKSPACE_DOCTOR_CLAIM_SUFFIX}"))
    ]
    if claims:
        raise WorkspaceStateMigrationError(
            "interrupted doctor claim(s) left untouched: "
            + ", ".join(claims)
            + "; restore the original setup file before migrating"
        )
    if not sources:
        state = _read_state_file(_state_path(root_path)) or WorkspaceSetupState()
        return LegacyWorkspaceStateMigration((), None, (), state)

    imported: str | None = None
    archives: list[str] = []
    with _setup_writer(root_path) as workspace, ExitStack() as captured:
        if (not os.path.samestat(original, workspace)
                or legacy_workspace_state_paths(root_path) != paths
                or sources != [path for path in paths if _path_may_exist(path)]
                or any(_path_may_exist(Path(f"{path}{WORKSPACE_DOCTOR_CLAIM_SUFFIX}")) for path in paths)):
            raise WorkspaceStateMigrationError("legacy workspace sources changed while waiting for setup")
        snapshots = []
        for source in sources:
            parent, expected = source.parent.stat(), source.lstat()
            data = _read_legacy_source(source)
            try:
                raw = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise WorkspaceStateMigrationError("legacy workspace source is not valid UTF-8") from exc
            snapshots.append((source, data, expected, parent, parse_legacy_workspace_setup(raw)))
        # Hold every source as a Doctor claim until setup has published. On
        # failure, restore only to vacant slots, leaving new files untouched.
        for source, data, expected, parent, _ in snapshots:
            archive = captured.enter_context(_claim_legacy_source(source, data, expected, parent))
            archives.append(str(archive))
        _check_setup_root(root_path, workspace)
        if any(_path_may_exist(path) for path in paths):
            raise WorkspaceStateMigrationError("legacy workspace sources changed before import")
        state = _read_state_file(_state_path(root_path))
        if state is None:
            state = snapshots[0][-1]
            _write_state(root_path, state, expected_root=workspace)
            imported = str(sources[0])
    return LegacyWorkspaceStateMigration(
        sources=tuple(str(source) for source in sources),
        imported=imported,
        archives=tuple(archives),
        state=state or WorkspaceSetupState(),
    )
