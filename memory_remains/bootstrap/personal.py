"""Optional per-turn USER.md overlay for a host-authenticated private session."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
import os
import re
import stat
from typing import Protocol

from memory_remains.bootstrap.files import MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES, WorkspaceBootstrapFile
from memory_remains.bootstrap.layout import USER_FILENAME

_PROFILE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_UNAVAILABLE = "Personal USER.md could not be verified. Using shared defaults."


class UserProfileCatalog(Protocol):
    """Live host authority. Both lookups must observe current catalog state."""

    def has_multiple_session_sharing_identities(self) -> bool: ...

    def resolve_profile_id(self, profile_id: str) -> str | None:
        """Return the authorized canonical ID, or None for a retired or unknown selection."""
        ...


@dataclass(frozen=True, repr=False)
class PersonalUserProfile:
    """A trusted host supplies the authenticated selection and its catalog lifetime."""

    profile_id: str
    open_catalog: Callable[[], AbstractContextManager[UserProfileCatalog]]


def _valid(value: object) -> bool:
    return type(value) is str and _PROFILE_ID.fullmatch(value) is not None


def _read_profile(
    root: str, workspace: os.stat_result, profile: PersonalUserProfile, catalog: UserProfileCatalog, canonical: str,
) -> WorkspaceBootstrapFile | None:
    # Keep all four handles open through the catalog recheck. Never follow a
    # profile alias, even if its target is still inside this workspace.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as handles:
        parent = None
        paths = []
        for name in (root, "users", canonical, USER_FILENAME):
            leaf = name == USER_FILENAME
            if parent is not None:
                with os.scandir(parent) as entries:
                    if not any(entry.name == name for entry in entries):
                        return None
            fd = os.open(name, flags | (os.O_NONBLOCK if leaf else os.O_DIRECTORY), dir_fd=parent)
            handles.callback(os.close, fd)
            info = os.fstat(fd)
            if parent is None and not os.path.samestat(info, workspace):
                return None
            paths.append((parent, name, info))
            parent = fd
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES:
            raise OSError
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES + 1)
        if len(data) != info.st_size:
            raise OSError
        current = catalog.resolve_profile_id(profile.profile_id)
        if not _valid(current) or current != canonical or catalog.has_multiple_session_sharing_identities() is not True:
            return None
        # Refreshing the set of sharing identities can retire the selected
        # profile while the workspace still has multiple users.
        confirmed = catalog.resolve_profile_id(profile.profile_id)
        if not _valid(confirmed) or confirmed != canonical:
            return None
        for directory, name, before in paths:
            now = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not os.path.samestat(now, before):
                return None
        if now.st_nlink != 1 or now.st_ctime_ns != info.st_ctime_ns or now.st_mtime_ns != info.st_mtime_ns:
            return None
        folder = os.path.join(root, "users", canonical)
        file = WorkspaceBootstrapFile(
            USER_FILENAME, os.path.join(folder, USER_FILENAME), data.decode("utf-8", errors="replace"),
            personal_user=True,
        )
        return file.with_origin({"kind": "personal", "rootPath": folder})


def load_personal_user_bootstrap_file(
    root: str | os.PathLike[str], profile: PersonalUserProfile, *,
    expected_workspace: os.stat_result | None = None, warn: Callable[[str], None] | None = None,
) -> WorkspaceBootstrapFile | None:
    """Read one optional profile. Never retain a previous selection after a failure."""
    if not _valid(profile.profile_id):
        return None
    try:
        directory = os.path.abspath(os.path.expanduser(root))
        workspace = os.stat(directory, follow_symlinks=False)
        if expected_workspace is not None and not os.path.samestat(workspace, expected_workspace):
            return None
        with profile.open_catalog() as catalog:
            if catalog.has_multiple_session_sharing_identities() is not True:
                return None
            canonical = catalog.resolve_profile_id(profile.profile_id)
            if not _valid(canonical):
                return None
            return _read_profile(directory, workspace, profile, catalog, canonical)
    except FileNotFoundError:
        return None
    except Exception:
        # Hosts can raise domain-specific errors, including on catalog release.
        # Do not put provider messages, identifiers or paths in shared warnings.
        if warn is not None:
            warn(_UNAVAILABLE)
    return None
