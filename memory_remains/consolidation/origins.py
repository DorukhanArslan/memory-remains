"""Track the source sessions for each promoted entry in SQLite."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, get_ident
from typing import Literal, Protocol
from weakref import finalize

from memory_remains._file_lock import exclusive_file_lock
from memory_remains.bootstrap._js import js_trim
from memory_remains.consolidation.markers import PROMOTION_MARKER_PREFIXES, extract_promotion_markers
from memory_remains.runtime_identity import RuntimeIdentity

_LOG = logging.getLogger(__name__)

OriginClass = Literal["owner", "agent", "untrusted", "system"]

_SCHEMA = """CREATE TABLE IF NOT EXISTS memory_entry_origins (
    entry_key TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    session_key TEXT,
    origin_class TEXT NOT NULL CHECK (origin_class IN ('owner', 'agent', 'untrusted', 'system')),
    observed_at INTEGER NOT NULL,
    PRIMARY KEY (entry_key, agent_id, session_id)
  ) STRICT"""

# ``reserveMemoryEntryOrigins`` reads the marker line above a prior entry with this exact pattern
# for each supported prefix.
_MARKER_LINE_RE = re.compile(
    r"^<!--\s*(?:" + "|".join(re.escape(prefix) for prefix in PROMOTION_MARKER_PREFIXES) + r")([^\n]*?)\s*-->$"
)


_TOMBSTONE_SCHEMA = """CREATE TABLE IF NOT EXISTS memory_session_tombstones (
      session_id TEXT NOT NULL PRIMARY KEY,
      agent_id TEXT NOT NULL,
      reason TEXT NOT NULL,
      created_at INTEGER NOT NULL
    ) STRICT"""

_INDEX_STATE_SCHEMA = """CREATE TABLE IF NOT EXISTS memory_index_state (
      id INTEGER PRIMARY KEY CHECK (id = 1),
      revision INTEGER NOT NULL
    ) STRICT"""

# Four bindings per row stay below SQLite's historical 999-variable default.
TOMBSTONE_INSERT_BATCH_SIZE = 128
_ORIGIN_WAL_CHECKPOINT_LIMIT_BYTES = 1024 * 1024


def normalize_ledger_agent_id(value: str) -> str:
    """Match Forget selectors and markers without folding punctuation as catalog paths do."""
    return js_trim(value).lower()


def same_ledger_owner(owner: str, candidate: str, origins: MemoryEntryOriginLedger | None) -> bool:
    """Case and whitespace aliases require evidence of one shared ledger."""
    if owner == candidate:
        return True
    if origins is None or normalize_ledger_agent_id(candidate) != normalize_ledger_agent_id(owner):
        return False
    try:
        return origins.database_path(owner).resolve() == origins.database_path(candidate).resolve()
    except (LookupError, OSError, RuntimeError, ValueError):
        # A host may only expose a mapping for the requested spelling.
        return False


class MemoryIndexRevisionConflictError(Exception):
    """``MemoryIndexRevisionConflictError``: the index changed while a full reindex was building."""


@dataclass(frozen=True)
class MemorySessionTombstone:
    """``MemorySessionTombstone``: a session whose memory was forgotten."""

    session_id: str
    agent_id: str
    reason: str
    created_at: int


def read_owned_session_tombstones(
    path: Path, agent_id: str, session_ids: Sequence[str],
) -> Iterator[MemorySessionTombstone]:
    """Capture the database and requested IDs before returning the marker iterator."""
    selected = tuple(dict.fromkeys(session_ids))
    if not selected:
        return iter(())
    route = _OriginRoute(path.resolve())
    route.checked_path()
    if route.identity is None:
        return iter(())
    return _read_owned_session_tombstones(route, agent_id, selected)


def _read_owned_session_tombstones(
    route: _OriginRoute, agent_id: str, session_ids: tuple[str, ...],
) -> Iterator[MemorySessionTombstone]:
    path = route.checked_path()
    agent = normalize_ledger_agent_id(agent_id)
    # The host catalog has a table of the same name with a different schema.
    # Never create an origins table or copy markers into that catalog.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        db.execute("BEGIN")
        route.checked_path()
        if db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='memory_session_tombstones' COLLATE NOCASE"
        ).fetchone() is None:
            return
        # SQLite folds ASCII letters in identifiers, not arbitrary Unicode lookalikes.
        columns = {
            row[1].lower() for row in db.execute("PRAGMA table_info(memory_session_tombstones)")
            if row[1].isascii()
        }
        if not {"session_id", "agent_id", "reason", "created_at"} <= columns:
            return
        size = min(500, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
        for start in range(0, len(session_ids), size):
            batch = session_ids[start:start + size]
            marks = ",".join("?" * len(batch))
            for row in db.execute(
                "SELECT session_id, agent_id, reason, created_at FROM memory_session_tombstones "
                f"WHERE session_id IN ({marks})",
                batch,
            ):
                if normalize_ledger_agent_id(row[1]) == agent:
                    yield MemorySessionTombstone(*row)


@dataclass(frozen=True)
class MemoryEntryOrigin:
    """``MemoryEntryOrigin``: one session that contributed to one promoted entry."""

    entry_key: str
    agent_id: str
    session_id: str
    session_key: str | None
    origin_class: OriginClass
    observed_at: int


class ConsolidationOriginOperation(Protocol):
    """The part of a consolidation operation :func:`reserve_memory_entry_origins` reads."""

    @property
    def candidate_key(self) -> str: ...

    @property
    def action(self) -> str: ...

    @property
    def prior_entries(self) -> Sequence[str]: ...


def _row_to_origin(row: sqlite3.Row | tuple) -> MemoryEntryOrigin:
    return MemoryEntryOrigin(
        entry_key=row[0],
        agent_id=row[1],
        session_id=row[2],
        session_key=row[3],
        origin_class=row[4],
        observed_at=row[5],
    )


def _owner_predicate(
    db: sqlite3.Connection, agent_id: str, *, aliases: bool,
) -> tuple[str, str]:
    """Use Forget's owner equivalence only inside the already selected ledger."""
    owner = normalize_ledger_agent_id(agent_id) if aliases else ""
    if not owner:
        return "agent_id = ?", agent_id
    db.create_function("memory_ledger_owner", 1, normalize_ledger_agent_id, deterministic=True)
    return "memory_ledger_owner(agent_id) = ?", owner


def _selection(
    db: sqlite3.Connection,
    column: Literal["session_id", "entry_key"],
    selected: Sequence[str] | None,
    params: list[object],
) -> str:
    """Filter both dimensions in one statement, including owner bindings in the budget."""
    if selected is None:
        return ""
    if not selected:
        return " AND 0"
    available = db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) - len(params)
    if len(selected) <= min(500, available):
        params.extend(selected)
        return f" AND {column} IN ({','.join('?' * len(selected))})"
    # Keep a single snapshot, stable SQL ordering and one atomic DELETE. A
    # connection-local set also preserves embedded NULs on older SQLite builds.
    function = f"memory_selected_{column}"
    db.create_function(function, 1, frozenset(selected).__contains__, deterministic=True)
    return f" AND {function}({column})"


def _checkpoint_small_origin_wal(db: sqlite3.Connection) -> None:
    # A pending rollback can keep a connection open and prevent SQLite's
    # usual last-close checkpoint. Do not wait for locks or start a large
    # checkpoint on behalf of a shared database.
    if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
        return
    path = db.execute("PRAGMA database_list").fetchone()[2]
    try:
        size = Path(path + "-wal").stat().st_size
    except FileNotFoundError:
        return
    if not 0 < size <= _ORIGIN_WAL_CHECKPOINT_LIMIT_BYTES:
        return
    timeout = int(db.execute("PRAGMA busy_timeout").fetchone()[0])
    db.execute("PRAGMA busy_timeout = 0")
    try:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    finally:
        db.execute(f"PRAGMA busy_timeout = {timeout}")


def _after_origin_commit(db: sqlite3.Connection) -> None:
    try:
        _checkpoint_small_origin_wal(db)
    except (OSError, sqlite3.Error) as error:
        # The transaction already succeeded. Avoid retrying a committed write
        # or discarding the caller's rollback because maintenance failed.
        _LOG.warning("The origin transaction committed but its WAL checkpoint failed (%s)", type(error).__name__)


@dataclass
class _OriginRoute:
    """A host choice for one operation. Keep the first database observed at this path."""

    path: Path
    identity: os.stat_result | None = None

    def checked_path(self) -> Path:
        try:
            current = self.path.stat()
        except FileNotFoundError:
            if self.identity is not None:
                raise RuntimeError("Memory origin database changed during dispatch") from None
        else:
            if self.identity is None:
                self.identity = current
            elif not os.path.samestat(self.identity, current):
                raise RuntimeError("Memory origin database changed during dispatch")
        return self.path


def _execution_owner() -> tuple[int, int, int | None]:
    # A copied context must not carry the caller's database into another
    # thread, asyncio task or forked process (which can reuse the thread ID).
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    return os.getpid(), get_ident(), id(task) if task is not None else None


@dataclass
class _DispatchedOrigins:
    owner: tuple[int, int, int | None]
    routes: dict[str, _OriginRoute]


class MemoryEntryOriginLedger:
    """The origins ledger of a set of agents; ``path_for_agent`` names each agent's database."""

    def __init__(
        self,
        path_for_agent: Callable[[str], str | Path],
        *,
        indexed_promotion_keys: Callable[[str], set[str] | None] | None = None,
    ) -> None:
        self._path_for_agent = path_for_agent
        self._indexed_promotion_keys = indexed_promotion_keys
        self._routes: ContextVar[_DispatchedOrigins | None] = ContextVar("origin_routes", default=None)

    # -- connections --------------------------------------------------------------------

    def _active_routes(self) -> dict[str, _OriginRoute]:
        current = self._routes.get()
        return current.routes if current is not None and current.owner == _execution_owner() else {}

    def database_path(self, agent_id: str) -> Path:
        active = self._active_routes()
        if agent_id in active:
            return active[agent_id].checked_path()
        return Path(self._path_for_agent(agent_id))

    @contextmanager
    def _dispatch(self, agent_ids: Iterable[str]) -> Iterator[None]:
        """Select each host database once for a compound operation and its nested calls."""
        agents = tuple(dict.fromkeys(agent_ids))
        previous = self._active_routes()
        if all(agent in previous for agent in agents):
            yield
            return
        selected = previous.copy()
        for agent in agents:
            if agent not in selected:
                route = _OriginRoute(self.database_path(agent).resolve())
                route.checked_path()
                selected[agent] = route
        token = self._routes.set(_DispatchedOrigins(_execution_owner(), selected))
        try:
            yield
        finally:
            self._routes.reset(token)
            # A context copied by a callback must not retain a completed operation.
            selected.clear()

    def _check_route(self, agent_id: str) -> None:
        route = self._active_routes().get(agent_id)
        if route is not None:
            route.checked_path()

    def _open_write(self, agent_id: str) -> sqlite3.Connection:
        path = self.database_path(agent_id)
        route = self._active_routes().get(agent_id)
        if route is not None and route.identity is not None:
            db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=30)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(path, isolation_level=None, timeout=30)
        try:
            if route is not None:
                route.checked_path()
            db.execute(_SCHEMA)
            return db
        except BaseException:
            db.close()
            raise

    def _open_read(self, agent_id: str) -> sqlite3.Connection | None:
        path = self.database_path(agent_id)
        if not path.exists():
            return None
        return sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, isolation_level=None, timeout=30)

    @staticmethod
    def _table_exists(db: sqlite3.Connection, name: str) -> bool:
        return db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ? COLLATE NOCASE", (name,)
        ).fetchone() is not None

    # -- reads --------------------------------------------------------------------------

    def list(
        self,
        agent_id: str,
        *,
        session_ids: Sequence[str] | None = None,
        entry_keys: Sequence[str] | None = None,
        include_owner_aliases: bool = False,
    ) -> list[MemoryEntryOrigin]:
        """Read rows in entry and session order.

        Forget includes case and whitespace variants in the selected ledger.
        Promotion and rollback keep the exact spelling of the original writer.
        """
        session_ids = None if session_ids is None else tuple(session_ids)
        entry_keys = None if entry_keys is None else tuple(entry_keys)
        if session_ids is not None and len(session_ids) == 0:
            return []
        if entry_keys is not None and len(entry_keys) == 0:
            return []
        db = self._open_read(agent_id)
        if db is None:
            return []
        with closing(db):
            if not self._table_exists(db, "memory_entry_origins"):
                return []
            return self._read(db, agent_id, session_ids, entry_keys, include_owner_aliases=include_owner_aliases)

    @staticmethod
    def _read(
        db: sqlite3.Connection,
        agent_id: str,
        session_ids: Sequence[str] | None,
        entry_keys: Sequence[str] | None,
        *,
        include_owner_aliases: bool = False,
    ) -> list[MemoryEntryOrigin]:
        predicate, owner = _owner_predicate(db, agent_id, aliases=include_owner_aliases)
        sql = (
            "SELECT entry_key, agent_id, session_id, session_key, origin_class, observed_at "
            f"FROM memory_entry_origins WHERE {predicate}"
        )
        params: list[object] = [owner]
        sql += _selection(db, "session_id", session_ids, params)
        sql += _selection(db, "entry_key", entry_keys, params)
        sql += " ORDER BY entry_key ASC, session_id ASC"
        return [_row_to_origin(row) for row in db.execute(sql, params)]

    # -- writes -------------------------------------------------------------------------

    def record(
        self,
        agent_id: str,
        origins: Sequence[MemoryEntryOrigin],
        *,
        entry_key: str | None = None,
    ) -> list[MemoryEntryOrigin]:
        """``recordMemoryEntryOrigins``: insert new rows, return the ones actually added.

        ``entry_key`` re-keys every origin onto one entry (how a merged entry inherits its
        parents' sessions). An existing ``(entry_key, agent_id, session_id)`` row is kept.
        """
        origins = tuple(origins)
        if not origins:
            return []
        with closing(self._open_write(agent_id)) as db:
            db.execute("BEGIN IMMEDIATE")
            with db:
                added = self._insert(db, agent_id, origins, entry_key)
                self._check_route(agent_id)
            _after_origin_commit(db)
            return added

    @staticmethod
    def _insert(
        db: sqlite3.Connection, agent_id: str, origins: Iterable[MemoryEntryOrigin], entry_key: str | None,
    ) -> list[MemoryEntryOrigin]:
        added: list[MemoryEntryOrigin] = []
        claimed = False
        for origin in origins:
            claimed = True
            if origin.agent_id != agent_id:
                raise ValueError("memory entry origin belongs to another agent")
            key = entry_key if entry_key is not None else origin.entry_key
            cursor = db.execute(
                "INSERT INTO memory_entry_origins "
                "(entry_key, agent_id, session_id, session_key, origin_class, observed_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (entry_key, agent_id, session_id) DO NOTHING",
                (
                    key,
                    origin.agent_id,
                    origin.session_id,
                    origin.session_key,
                    origin.origin_class,
                    origin.observed_at,
                ),
            )
            if cursor.rowcount == 1:
                added.append(
                    MemoryEntryOrigin(
                        key,
                        origin.agent_id,
                        origin.session_id,
                        origin.session_key,
                        origin.origin_class,
                        origin.observed_at,
                    )
                )
        if claimed and not added:
            # A second publisher can adopt an existing reservation even when
            # INSERT ... DO NOTHING changed no rows. Make this a real commit
            # visible to the first publisher's data_version, without updating
            # any origin, firing UPDATE triggers or changing the host version.
            # The caller owns the writer transaction throughout both steps.
            version = int(db.execute("PRAGMA user_version").fetchone()[0])
            db.execute(f"PRAGMA user_version = {version}")
        return added

    def delete(
        self,
        agent_id: str,
        entry_keys: Sequence[str],
        session_ids: Sequence[str] | None = None,
        *,
        include_owner_aliases: bool = False,
    ) -> int:
        """Remove selected rows. Forget alone requests the original owner's aliases."""
        if not entry_keys or (session_ids is not None and len(session_ids) == 0):
            return 0
        entry_keys = tuple(entry_keys)
        session_ids = None if session_ids is None else tuple(session_ids)
        with self._dispatch([agent_id]):
            return self._delete(agent_id, entry_keys, session_ids, include_owner_aliases)

    def _delete(
        self, agent_id: str, entry_keys: Sequence[str], session_ids: Sequence[str] | None,
        include_owner_aliases: bool, *, recheck_index: bool = False, identity: RuntimeIdentity | None = None,
    ) -> int:
        reader = self._open_read(agent_id)
        if reader is None:
            return 0
        with closing(reader):
            if not self._table_exists(reader, "memory_entry_origins"):
                return 0
            if not self._read(
                reader, agent_id, session_ids, entry_keys, include_owner_aliases=include_owner_aliases,
            ):
                return 0
        # A missing or replaced file cannot inherit the preflight selection.
        with closing(self._open_write(agent_id)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._check_route(agent_id)
                if recheck_index:
                    # An index publisher can commit after the read-only pruning
                    # preflight. Read its markers on the deleting connection.
                    retained = self._indexed_keys_in_database(db, identity)
                    entry_keys = tuple(key for key in entry_keys if key not in retained)
                predicate, owner = _owner_predicate(db, agent_id, aliases=include_owner_aliases)
                sql = f"DELETE FROM memory_entry_origins WHERE {predicate}"
                params: list[object] = [owner]
                sql += _selection(db, "session_id", session_ids, params)
                sql += _selection(db, "entry_key", entry_keys, params)
                removed = db.execute(sql, params).rowcount
                self._check_route(agent_id)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return removed

    # -- session tombstones and the index revision fence ---------------------------------

    @contextmanager
    def guard_session_publication(self, agent_ids: Iterable[str]) -> Iterator[None]:
        """Order tombstones against recall through the JSON write after the lineage commit.

        A ledger may serve multiple workspaces. Lock each database only once, in path order,
        even when two agents share it or writers receive the same agents in reverse order.
        """
        agents = tuple(dict.fromkeys(agent_ids))
        with self._dispatch(agents), ExitStack() as locks:
            databases = {self.database_path(agent) for agent in agents}
            for path in sorted(databases):
                path.parent.mkdir(parents=True, exist_ok=True)
                guard = path.with_name(path.name + ".recall.guard")
                handle = locks.enter_context(guard.open("a+b"))
                locks.enter_context(exclusive_file_lock(handle))
            yield

    def list_session_tombstones(
        self, agent_id: str, session_ids: Sequence[str] | None = None
    ) -> list[MemorySessionTombstone]:
        """Read this ledger owner's markers, retaining their spelling and exact session IDs."""
        session_ids = None if session_ids is None else tuple(session_ids)
        if session_ids is not None and len(session_ids) == 0:
            return []
        db = self._open_read(agent_id)
        if db is None:
            return []
        with closing(db):
            if not self._table_exists(db, "memory_session_tombstones"):
                return []
            predicate, owner = _owner_predicate(db, agent_id, aliases=True)
            sql = (
                "SELECT session_id, agent_id, reason, created_at FROM memory_session_tombstones "
                f"WHERE {predicate}"
            )
            params: list[object] = [owner]
            sql += _selection(db, "session_id", session_ids, params)
            sql += " ORDER BY session_id ASC"
            return [MemorySessionTombstone(*row) for row in db.execute(sql, params)]

    def record_session_tombstones(
        self,
        agent_id: str,
        session_ids: Sequence[str],
        *,
        reason: str = "forgotten",
        created_at: int | None = None,
    ) -> int:
        """``recordMemorySessionTombstonesInDatabase``: tombstone sessions, return how many were new.

        One immediate transaction. A recorded tombstone bumps the index revision, so a rebuild
        prepared before this call fails :meth:`assert_index_revision` (the fence holds even when
        the shadow index has no published chunks yet). Already tombstoned sessions are kept.
        """
        unique = list(dict.fromkeys(session_ids))
        if not unique:
            return 0
        stamp = int(time.time() * 1000) if created_at is None else created_at
        with self.guard_session_publication([agent_id]), closing(self._open_write(agent_id)) as db:
            db.execute(_TOMBSTONE_SCHEMA)
            db.execute(_INDEX_STATE_SCHEMA)
            db.execute("INSERT OR IGNORE INTO memory_index_state (id, revision) VALUES (1, 0)")
            db.execute("BEGIN IMMEDIATE")
            try:
                recorded = 0
                for start in range(0, len(unique), TOMBSTONE_INSERT_BATCH_SIZE):
                    for session_id in unique[start : start + TOMBSTONE_INSERT_BATCH_SIZE]:
                        recorded += db.execute(
                            "INSERT INTO memory_session_tombstones (session_id, agent_id, reason, created_at) "
                            "VALUES (?, ?, ?, ?) ON CONFLICT (session_id) DO NOTHING",
                            (session_id, agent_id, reason, stamp),
                        ).rowcount
                if recorded > 0:
                    db.execute("UPDATE memory_index_state SET revision = revision + 1 WHERE id = 1")
                self._check_route(agent_id)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return recorded

    def record_session_tombstones_if_lineage_current(
        self,
        agent_id: str,
        session_ids: Sequence[str],
        *,
        is_current: Callable[[list[MemoryEntryOrigin]], bool],
        fence_existing: bool = True,
        reason: str = "forgotten",
        created_at: int | None = None,
    ) -> bool:
        """The forget flow's guarded tombstone write (``memory-forget.ts``, the ``marked`` transaction).

        One immediate transaction: the agent's origin rows are read inside it, ``is_current`` decides
        whether the lineage the forget planned against still holds (``False`` rolls back and returns
        ``False``: the caller plans again). New markers always fence earlier rebuilds. By default,
        existing markers also advance the fence. A completed Forget with no pending work can
        revalidate ownership and lineage without advancing the clock.
        """
        unique = list(dict.fromkeys(session_ids))
        stamp = int(time.time() * 1000) if created_at is None else created_at
        with self.guard_session_publication([agent_id]), closing(self._open_write(agent_id)) as db:
            db.execute(_TOMBSTONE_SCHEMA)
            db.execute(_INDEX_STATE_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            try:
                origins = (
                    self._read(db, agent_id, None, None, include_owner_aliases=True)
                    if self._table_exists(db, "memory_entry_origins")
                    else []
                )
                if not is_current(origins):
                    db.execute("ROLLBACK")
                    return False
                retry_owner = normalize_ledger_agent_id(agent_id)
                advance = fence_existing
                size = min(TOMBSTONE_INSERT_BATCH_SIZE, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
                for start in range(0, len(unique), size):
                    batch = unique[start : start + size]
                    marks = ",".join("?" * len(batch))
                    owners = dict(db.execute(
                        f"SELECT session_id, agent_id FROM memory_session_tombstones WHERE session_id IN ({marks})",
                        batch,
                    ))
                    if any(normalize_ledger_agent_id(owner) != retry_owner for owner in owners.values()):
                        raise ValueError(
                            "Cannot forget a session marked by another agent in this origins database. "
                            "Use separate origins databases for agents with overlapping session IDs."
                        )
                    if len(owners) != len(batch):
                        db.executemany(
                            "INSERT INTO memory_session_tombstones (session_id, agent_id, reason, created_at) "
                            "VALUES (?, ?, ?, ?)",
                            ((sid, agent_id, reason, stamp) for sid in batch if sid not in owners),
                        )
                        advance = True
                if advance:
                    db.execute(
                        "INSERT INTO memory_index_state (id, revision) VALUES (1, 1) "
                        "ON CONFLICT(id) DO UPDATE SET revision = revision + 1"
                    )
                self._check_route(agent_id)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
        return True

    def index_revision(self, agent_id: str) -> int | None:
        """``readMemoryDatabaseRevision``: the index revision, ``None`` without a database or state row."""
        db = self._open_read(agent_id)
        if db is None:
            return None
        with closing(db):
            if not self._table_exists(db, "memory_index_state"):
                return None
            row = db.execute("SELECT revision FROM memory_index_state WHERE id = 1").fetchone()
        return row[0] if row is not None else None

    def bump_index_revision(self, agent_id: str) -> None:
        """The revision bump of an index mutation (upstream's triggers on the index tables)."""
        with closing(self._open_write(agent_id)) as db:
            db.execute(_INDEX_STATE_SCHEMA)
            db.execute("INSERT OR IGNORE INTO memory_index_state (id, revision) VALUES (1, 0)")
            db.execute("UPDATE memory_index_state SET revision = revision + 1 WHERE id = 1")

    def assert_index_revision(self, agent_id: str, expected_revision: int) -> None:
        """The publication fence: raise :class:`MemoryIndexRevisionConflictError` when the index moved on."""
        live = self.index_revision(agent_id)
        if live is None:
            raise ValueError("Memory index revision is missing or invalid")
        if live != expected_revision:
            raise MemoryIndexRevisionConflictError(_conflict_message(expected_revision, live))

    def revision_fence(self, agent_id: str) -> IndexRevisionFence:
        """The fence an index passes to :class:`~memory_remains.index.sqlite_store.SQLiteMemoryStore`."""
        return IndexRevisionFence(self, agent_id)

    # -- the index ----------------------------------------------------------------------

    def indexed_promotion_keys(self, agent_id: str, *, identity: RuntimeIdentity | None = None) -> set[str] | None:
        """Promotion keys inside the agent's indexed MEMORY chunks, ``None`` when it has no database.

        Upstream reads ``memory_index_chunks`` (``source = 'memory'``, text containing a promotion
        marker) of the agent's database; the host can supply its own reader instead.
        """
        if self._indexed_promotion_keys is not None:
            # This callback is the host's opaque source authority. Its selected
            # keys cannot be re-filtered without its underlying source text.
            return self._indexed_promotion_keys(agent_id)
        db = self._open_read(agent_id)
        if db is None:
            return None
        with closing(db):
            return self._indexed_keys_in_database(db, identity)

    def _indexed_keys_in_database(self, db: sqlite3.Connection, identity: RuntimeIdentity | None) -> set[str]:
        if not self._table_exists(db, "memory_index_chunks"):
            return set()
        keys: set[str] = set()
        prefixes = PROMOTION_MARKER_PREFIXES if identity is None else (identity.promotion_marker_prefix,)
        for (text,) in db.execute(
            "SELECT text FROM memory_index_chunks WHERE source = 'memory' AND ("
            + " OR ".join("text LIKE ?" for _ in prefixes)
            + ")",
            [f"%{prefix}%" for prefix in prefixes],
        ):
            keys.update(extract_promotion_markers(text, identity=identity))
        return keys


class IndexRevisionFence:
    """The ``memory_index_state`` revision fence of one agent, for an index that publishes a rebuild.

    Upstream's full reindex (``manager-sync-ops.ts``) reads the database revision before it builds the
    shadow index (:meth:`read`) and publishes it in one immediate transaction that first compares the
    live revision (``publishMemoryDatabaseTables``): a forget that tombstoned a session, or any other
    index mutation, in between bumps the revision and the publication fails with
    :class:`MemoryIndexRevisionConflictError`. :class:`~memory_remains.index.sqlite_store.SQLiteMemoryStore`
    takes a fence (``revision_fence=``) and does the same around :meth:`SQLiteMemoryStore.reindex`.

    When the index lives in the ledger's own database file (``same_database``) the check and the bump
    run on the index's connection, inside its publication transaction (atomic, like upstream); for a
    separate index file a ledger writer transaction holds the checked revision until the index has
    committed, then bumps the ledger revision. Both files use the ledger-before-index lock order;
    this prevents a concurrent forget from passing between the check and publication, without claiming
    crash atomicity across the two database files.
    """

    def __init__(self, ledger: MemoryEntryOriginLedger, agent_id: str) -> None:
        self._ledger = ledger
        self.agent_id = agent_id

    @property
    def ledger(self) -> MemoryEntryOriginLedger:
        """The actual origins owner supplied by the host when this fence was created."""
        return self._ledger

    @property
    def database_path(self) -> Path:
        return self._ledger.database_path(self.agent_id)

    def same_database(self, path: str | Path) -> bool:
        try:
            return self.database_path.resolve() == Path(path).resolve()
        except OSError:
            return False

    def read(self) -> int | None:
        """The live revision, ``None`` while the database or its state row does not exist."""
        return self._ledger.index_revision(self.agent_id)

    def assert_unchanged(self, expected: int | None) -> None:
        """Raise :class:`MemoryIndexRevisionConflictError` when the revision is not ``expected``."""
        live = self.read()
        if live != expected:
            raise MemoryIndexRevisionConflictError(_conflict_message(expected, live))

    def assert_unchanged_in(self, db: sqlite3.Connection, expected: int | None) -> None:
        """:meth:`assert_unchanged` on the index's own connection (``same_database``)."""
        db.execute(_INDEX_STATE_SCHEMA)
        row = db.execute("SELECT revision FROM memory_index_state WHERE id = 1").fetchone()
        live = row[0] if row is not None else None
        if live != expected:
            raise MemoryIndexRevisionConflictError(_conflict_message(expected, live))

    @contextmanager
    def publication_guard(self, expected: int | None) -> Iterator[None]:
        """Hold the ledger writer while a separate index publishes its checked revision.

        Acquire this guard before the index's own writer transaction. A forget
        either commits its marker first (and this check rejects the old build),
        or waits until publication has committed and advanced the ledger. A
        process failure between the two commits is not a cross-file transaction.
        """
        with closing(self._ledger._open_write(self.agent_id)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self.assert_unchanged_in(db, expected)
                yield
                self.bump_in(db)
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def bump(self) -> None:
        self._ledger.bump_index_revision(self.agent_id)

    def bump_in(self, db: sqlite3.Connection) -> None:
        db.execute(_INDEX_STATE_SCHEMA)
        db.execute("INSERT OR IGNORE INTO memory_index_state (id, revision) VALUES (1, 0)")
        db.execute("UPDATE memory_index_state SET revision = revision + 1 WHERE id = 1")


def _conflict_message(expected: int | None, live: int | None) -> str:
    return (
        "Memory index changed while full reindex was building "
        f"(expected revision {expected}, found {live}); retry the full reindex."
    )


class _OriginRollback:
    """Keep each reserved SQLite connection available until the caller settles once."""

    def __init__(self) -> None:
        self.connections = ExitStack()
        self.undo = ExitStack()
        self._lock = Lock()
        # Public callers may still discard the callback after publication.
        self._release = finalize(self, self.connections.close)

    def close(self) -> None:
        """Keep the committed rows and release all handles."""
        with self._lock:
            self._release()

    def __call__(self) -> None:
        with self._lock:
            if self._release.alive:
                try:
                    # Attempt every independent database even if one has changed.
                    self.undo.close()
                finally:
                    self._release()


@dataclass
class _ReservedOrigins:
    ledger: MemoryEntryOriginLedger
    agents: list[str]
    identity: os.stat_result
    db: sqlite3.Connection
    version: int
    batches: list[list[MemoryEntryOrigin]]

    def check(self) -> None:
        try:
            current = (self.ledger.database_path(agent).stat() for agent in self.agents)
            same = all(
                os.path.samestat(self.identity, item) and item.st_nlink == self.identity.st_nlink
                for item in current
            )
        except FileNotFoundError:
            same = False
        # data_version is meaningful only on the same open connection. A
        # delete and reinsert can reproduce even the rowid and every value.
        if not same or self.db.execute("PRAGMA data_version").fetchone()[0] != self.version:
            raise RuntimeError("Memory origin database changed during reservation")

    def rollback(self) -> None:
        with self.ledger._dispatch(self.agents):
            for rows in reversed(self.batches):
                self.check()
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    self.check()
                    removed = self.db.executemany(
                        "DELETE FROM memory_entry_origins WHERE entry_key = ? AND agent_id = ? "
                        "AND session_id = ? AND session_key IS ? AND origin_class = ? AND observed_at = ?",
                        ((r.entry_key, r.agent_id, r.session_id, r.session_key, r.origin_class, r.observed_at)
                         for r in rows),
                    ).rowcount
                    if removed != len(rows):
                        raise RuntimeError("Memory origin rows changed during reservation")
                    self.check()


def _check_hardlink_journal(path: Path) -> None:
    # Different names for one inode can give SQLite independent WAL files.
    # Probe only the journal mode. A read-only, no-lock probe cannot attach a
    # WAL and fails closed before a second set of sidecars can be created.
    # Do not open the file with ordinary Python I/O. Closing that descriptor
    # can release SQLite locks held elsewhere in this process.
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&nolock=1", uri=True)) as probe:
            mode = probe.execute("PRAGMA journal_mode").fetchone()[0]
    except sqlite3.OperationalError as error:
        raise RuntimeError("Cannot verify a hardlinked memory origin database outside WAL mode") from error
    if mode == "wal":
        raise RuntimeError("Cannot reserve a hardlinked memory origin database in WAL mode")


def reserve_memory_entry_origins(
    ledger: MemoryEntryOriginLedger,
    *,
    agent_ids: Iterable[str],
    previous_memory: str,
    operations: Sequence[ConsolidationOriginOperation],
) -> _OriginRollback:
    """``reserveMemoryEntryOrigins``: give each candidate the sessions of its parents; return the rollback.

    The parents of an operation are its candidate key and the key of the marker line above each of
    its prior entries in ``previous_memory``. Agents are visited in sorted order. A failure rolls
    back what was reserved and re-raises; the returned callback rolls back a successful reserve
    (newest first), removing only the rows this call added. Call its close() method after
    publication to release the connections without undoing the reservation.
    """
    previous_lines = previous_memory.replace("\r\n", "\n").split("\n")
    operation_parents = []
    for operation in operations:
        candidate_key = operation.candidate_key
        parent_keys = {candidate_key}
        for entry in operation.prior_entries:
            entry_index = next(
                (index for index, line in enumerate(previous_lines) if js_trim(line) == entry), -1
            )
            # previousLines[-1] and previousLines[-2] are undefined in JavaScript, not the last lines.
            marker = js_trim(previous_lines[entry_index - 1]) if entry_index - 1 >= 0 else None
            match = _MARKER_LINE_RE.fullmatch(marker) if marker is not None else None
            parent_key = js_trim(match.group(1)) if match else ""
            if parent_key:
                parent_keys.add(parent_key)
        operation_parents.append((candidate_key, parent_keys))
    affected_keys = list(dict.fromkeys(key for _op, keys in operation_parents for key in keys))
    rollback = _OriginRollback()
    if not affected_keys:
        return rollback
    # Hardlinks as well as symlinks share a transaction and version.
    owners: dict[tuple[int, int], tuple[Path, os.stat_result, list[str]]] = {}
    agents_to_reserve = sorted(set(agent_ids))
    with ledger._dispatch(agents_to_reserve):
        for agent in agents_to_reserve:
            path = ledger.database_path(agent)
            try:
                identity = path.stat()
            except FileNotFoundError:
                continue
            file_id = (identity.st_dev, identity.st_ino)
            _, _, group = owners.setdefault(file_id, (path, identity, []))
            group.append(agent)
        try:
            for path, identity, agents in owners.values():
                if identity.st_nlink > 1:
                    _check_hardlink_journal(path)
                db = rollback.connections.enter_context(closing(sqlite3.connect(
                    path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=30,
                    check_same_thread=False,
                )))
                if not ledger._table_exists(db, "memory_entry_origins"):
                    continue
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    journal = db.execute("PRAGMA journal_mode").fetchone()[0]
                    if identity.st_nlink > 1 and journal == "wal":
                        raise RuntimeError("Cannot reserve a hardlinked memory origin database in WAL mode")
                    version = db.execute("PRAGMA data_version").fetchone()[0]
                    reserved = _ReservedOrigins(ledger, agents, identity, db, version, [])
                    reserved.check()
                    claimed = False
                    for agent in agents:
                        originals = ledger._read(db, agent, None, affected_keys)
                        claimed = claimed or bool(originals)
                        for candidate_key, parent_keys in operation_parents:
                            added = ledger._insert(
                                db, agent, (row for row in originals if row.entry_key in parent_keys),
                                candidate_key,
                            )
                            if added:
                                reserved.batches.append(added)
                    reserved.check()
                if reserved.batches:
                    rollback.undo.callback(reserved.rollback)
                    reserved.check()
                if claimed and journal == "wal":
                    _after_origin_commit(db)
        except BaseException:
            rollback()
            raise
    return rollback


def prune_memory_entry_origins(
    ledger: MemoryEntryOriginLedger,
    *,
    workspace_dir: str | Path,
    agent_ids: Iterable[str],
    entry_keys: Iterable[str],
    retained_entry_keys: set[str] | frozenset[str],
    identity: RuntimeIdentity | None = None,
) -> None:
    """``pruneMemoryEntryOrigins``: drop the rows of ``entry_keys`` nothing retains any more.

    Retained: ``retained_entry_keys``, every key of the workspace's DREAMS.md / dreams.md diaries
    (so a diary keeps its origins through backup rotation) and, per agent, every key an indexed
    MEMORY chunk of that agent's index still carries. Callers hold the workspace lock.
    """
    from memory_remains.consolidation.artifacts import DREAMS_FILENAMES, read_dreams_file

    agents = tuple(dict.fromkeys(agent_ids))
    keys = [key for key in dict.fromkeys(entry_keys) if key not in retained_entry_keys]
    if not keys:
        return
    diary_keys: set[str] = set()
    for name in DREAMS_FILENAMES:
        try:
            diary = read_dreams_file(Path(workspace_dir) / name)
        except (OSError, UnicodeDecodeError):
            # Either diary could still reference any of the expired keys. Keep
            # all origins without interrupting an already published rotation.
            return
        diary_keys.update(extract_promotion_markers(diary, identity=identity))
    for agent_id in agents:
        with ledger._dispatch([agent_id]):
            indexed = (ledger.indexed_promotion_keys(agent_id) if identity is None
                       else ledger.indexed_promotion_keys(agent_id, identity=identity))
            selected = [key for key in keys if key not in diary_keys and (indexed is None or key not in indexed)]
            if not selected:
                continue
            if ledger._indexed_promotion_keys is not None:
                # The host owns its external snapshot and may use a different index.
                ledger.delete(agent_id, selected)
            else:
                ledger._delete(
                    agent_id, selected, session_ids=None, include_owner_aliases=False,
                    recheck_index=True, identity=identity,
                )
