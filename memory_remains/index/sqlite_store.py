from __future__ import annotations

import dataclasses
from copy import copy, deepcopy
import errno
import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import stat
import threading
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import closing, contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, TypeVar

from memory_remains._icu import character_category, normalize_nfc, normalize_nfd
from memory_remains.cancellation import CancellationSignal
from memory_remains.tools.deadline import MemorySearchDeadlineControl
from memory_remains.config import DEFAULT_MEMORY_WATCH_DEBOUNCE_MS, MemoryConfig
from memory_remains.project_name import LEGACY_PACKAGE_NAME
from memory_remains.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_remains.consolidation.origins import (
    IndexRevisionFence,
    MemoryIndexRevisionConflictError,
    normalize_ledger_agent_id,
    read_owned_session_tombstones,
)
from memory_remains.embeddings.base import EmbeddingProvider
from memory_remains.embeddings.input_format import embedding_input_format_version, embedding_input_prefixes
from memory_remains.index.chunking import MemoryChunk, attach_memory_headings, chunk_markdown
from memory_remains.index.embedding_limits import enforce_embedding_max_input_tokens
from memory_remains.index.embedding_cache import (
    clear_memory_embedding_cache_identities,
    collect_memory_cached_embeddings,
    ensure_embedding_cache_schema,
    is_valid_memory_embedding,
    load_memory_embedding_cache,
    reject_retired_memory_index,
    upsert_memory_embedding_cache,
    validate_memory_embedding_batch,
)
from memory_remains.index.embedding_policy import (
    build_memory_embedding_batches,
    run_memory_embedding_batch_retry_with_split,
    run_memory_embedding_retry_loop,
)
from memory_remains.index.fts import bm25_rank_to_score, build_fallback_fts_query, build_fts_query, keyword_query_terms
from memory_remains.bootstrap._js import js_json_stringify, js_trim, js_utf8_encode, locale_sort_key
from memory_remains.index.cjk_chars import truncate_utf16_safe
from memory_remains.index.hybrid import (
    HYBRID_METADATA_MISSING,
    HybridKeywordResult,
    HybridResult,
    HybridVectorResult,
    _project_score_multiplier,
    apply_importance_multiplier,
    apply_project_ranking,
    merge_hybrid_results,
    score_exact_path_tie_for_temporal_decay,
    select_hybrid_search_results,
)
from memory_remains.index.keyword_search import (
    EXACT_PATH_CANDIDATE_LIMIT,
    SNIPPET_MAX_CHARS,
    KeywordHit,
    build_exact_path_candidate_patterns,
    keyword_hit_sort_key,
    limit_keyword_search_hits,
    merge_keyword_search_hits,
    prepare_exact_path_matcher,
    prepare_literal_contains,
    prepare_query_matchers,
    score_fallback_keyword_result,
)
from memory_remains.index.identity import (
    DEFAULT_FTS_TOKENIZER,
    FTS_ONLY_MODEL,
    INDEX_ARCHIVE_OWNERS_TABLE,
    INDEX_SOURCES_TABLE,
    INDEX_SYNC_TABLE,
    MEMORY_CHUNKING_VERSION,
    MEMORY_INDEX_META_KEY,
    MEMORY_INDEX_PROVENANCE_VERSION,
    MEMORY_INDEX_META_TABLE,
    NO_PROVIDER_ID,
    lexical_format_upgrade,
    parse_index_meta,
    resolve_configured_scope_hash,
    resolve_configured_sources_for_meta,
    resolve_memory_index_identity_state,
    resolve_memory_index_provider_identities,
)
from memory_remains.index.publication import (
    CHUNK_DETAILS_TABLE,
    CHUNK_PROVENANCE_TABLE,
    CHUNK_RECALL_TABLE,
    PreparedChunk,
    PreparedIndexRevision,
    PreparedSource,
    check_fts_ownership,
    ensure_publication_schema,
    missing_metadata_sources,
    read_published_rows,
    write_prepared_index,
)
from memory_remains.index.preparation import (
    classify_memory_path,
    extract_curated_entry_recall_metadata,
    resolve_chunk_provenance,
    strip_memory_annotation_carriers,
)
from memory_remains.index.source_schema import check_source_schema
from memory_remains.index.temporal_decay import (
    TemporalDecayConfig,
    apply_temporal_decay_to_hybrid_results,
)
from memory_remains.index.vector import cosine_similarity, decode_memory_embedding, sqlite_vec_scorer
from memory_remains.session_artifacts import parse_usage_counted_session_id_from_file_name
from memory_remains.privacy import in_private_session
from memory_remains.session_catalog import MemorySessionCatalog, _is_private_session, normalize_session_agent_id
from memory_remains.session_corpus import MemoryRemainsSessionCorpus
from memory_remains.session_visibility import ActiveMemoryRecallSources, is_active_memory_recall_session
from memory_remains.workspace import (
    MemoryFile,
    MemoryWorkspace,
    is_builtin_index_path,
    is_live_extra_index_path,
    matches_extra_index_path,
    read_extra_index_file,
    workspace_index_lock,
)

# OpenClaw caps per-keyword FTS fallback probes so long conversational queries
# cannot fan out into unbounded sqlite work (memory-core manager.ts).
KEYWORD_FALLBACK_SEARCH_TERM_LIMIT = 6
# manager-search-orchestration.ts SEARCH_CANDIDATE_UNIVERSE and src/agents/memory-search.ts
# DEFAULT_HYBRID_CANDIDATE_MULTIPLIER.
SEARCH_CANDIDATE_UNIVERSE = 200
HYBRID_CANDIDATE_MULTIPLIER = 4
VECTOR_FALLBACK_BATCH_SIZE = 256
_EmbeddingResult = TypeVar("_EmbeddingResult")
_RecallCandidate = TypeVar("_RecallCandidate", KeywordHit, HybridVectorResult)

# Chunking recorded in the index identity (chunk_markdown defaults; upstream
# DEFAULT_CHUNK_TOKENS / DEFAULT_CHUNK_OVERLAP, src/agents/memory-search.ts).
CHUNK_TOKENS = 400
CHUNK_OVERLAP = 80
# memory-remains always indexes memory files and session transcripts.
CONFIGURED_SOURCES = ("memory", "sessions")
_INDEX_MUTATION_TABLE = f"{LEGACY_PACKAGE_NAME}_index_mutation_state"
# Native src/agents/memory-search.ts DEFAULT_CACHE_MAX_ENTRIES.
EMBEDDING_CACHE_MAX_ENTRIES = 50_000


class MemoryIndexSourceChangedError(RuntimeError):
    """A prepared source or index generation changed before publication."""


@dataclasses.dataclass(frozen=True)
class _EmbeddingOwner:
    adapter: EmbeddingProvider | None
    provider: dict[str, Any] | None
    identities: list[dict[str, str]]

    @property
    def dimensions(self) -> int | None:
        return self.provider.get("dimensions") if self.provider is not None else None


class _EmbeddingOwnerChanged(MemoryIndexSourceChangedError):
    """An in-flight provider no longer describes the admitted vector space."""


class MemoryIndexRequiresFullReindexError(RuntimeError):
    """A selected refresh cannot establish or change the full index owner."""


@dataclasses.dataclass(frozen=True)
class _IndexSourceSelection:
    sources: frozenset[str]
    paths: frozenset[str] | None

    def includes(self, key: tuple[str, str]) -> bool:
        return key[0] in self.sources and (self.paths is None or key[1] in self.paths)


@dataclasses.dataclass(frozen=True)
class IndexSourceSnapshot:
    path: str
    source: str
    hash: str
    text: str
    mtime: float
    size: int
    kind: str = "markdown"
    canonical_path: str | None = None
    index_entry: Any | None = None
    archive_session_id: str | None = None
    hidden_lines: frozenset[int] = frozenset()
    extra_index_source: bool = False

    @property
    def publication_identity(self) -> tuple[str, str | None]:
        return self.hash, self.archive_session_id


def _text_hash(text: str) -> str:
    return hashlib.sha256(js_utf8_encode(text)).hexdigest()


def _chunk_publication_fields(chunk: MemoryChunk, entry: IndexSourceSnapshot, model: str) -> dict:
    start, end = chunk.start_line, chunk.end_line
    line_map = entry.index_entry.line_map if entry.index_entry is not None else None
    if line_map:
        start = line_map[start - 1] if start <= len(line_map) and line_map[start - 1] is not None else start
        end = line_map[end - 1] if end <= len(line_map) and line_map[end - 1] is not None else end
    chunk_hash = _text_hash(chunk.text)
    return {"id": _text_hash(f"{chunk.source}:{chunk.path}:{start}:{end}:{chunk_hash}:{model}"),
            "start_line": start, "end_line": end, "hash": chunk_hash}


def _eligible_index_rows(db: sqlite3.Connection, key: tuple[str, str], model: str, *, semantic: bool,
                         dimensions: int | None) -> dict[str, int]:
    """Content IDs and dimensions eligible for a source-local incremental plan."""
    columns = "c.id, c.embedding" if semantic else "c.id, NULL"
    rows = db.execute(f"SELECT {columns} FROM chunks c JOIN {CHUNK_DETAILS_TABLE} d ON d.chunk_id=c.id "
                      "WHERE c.source=? AND c.path=? AND d.model=?", (*key, model))
    eligible = {}
    for chunk_id, encoded in rows:
        if not semantic:
            eligible[chunk_id] = 0
            continue
        try:
            vector = json.loads(encoded)
        except (TypeError, ValueError):
            continue
        valid = (is_valid_memory_embedding(vector) if dimensions is None
                 else is_valid_memory_embedding(vector, dimensions))
        if valid:
            eligible[chunk_id] = len(vector)
    return eligible


def _read_index_file(path: Path) -> tuple[bytes, os.stat_result] | None:
    """Read a regular file and check that its name still identifies the read."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    for delay in (0.025, 0.05, None):
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                return None
            descriptor = os.open(path, flags)
            try:
                before = os.fstat(descriptor)
                if not stat.S_ISREG(before.st_mode):
                    return None
                with os.fdopen(descriptor, "rb", closefd=False) as stream:
                    raw = stream.read()
                # A descriptor can still read successfully after an unlink or
                # atomic rename. An in-place rewrite can also span the read.
                after = path.lstat()
                if (not os.path.samestat(before, after) or before.st_size != len(raw)
                        or after.st_size != len(raw) or before.st_mtime_ns != after.st_mtime_ns
                        or before.st_ctime_ns != after.st_ctime_ns):
                    raise MemoryIndexSourceChangedError(
                        "Memory source changed during the file read; retry the index refresh."
                    )
                return raw, after
            finally:
                os.close(descriptor)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            return None
        except OSError as error:
            if error.errno == errno.ELOOP:
                return None
            if delay is None or error.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK):
                raise
            time.sleep(delay)


def read_index_source(file: MemoryFile) -> IndexSourceSnapshot | None:
    """Inspect one source without changing newline or invalid-UTF-8 semantics.

    Native ``buildFileEntry`` hashes the replacement-decoded text, retaining
    CRLF bytes in its string. Session projections supplied by the host are
    authoritative and must not be replaced with their raw JSONL file contents.
    The final component is opened without following symlinks and special files
    are never read, including a FIFO introduced after discovery.
    """
    index_entry = getattr(file, "index_entry", None)
    if file.index_text is not None or index_entry is not None:
        text = index_entry.content if index_entry is not None else file.index_text
        mtime = file.index_mtime_ms
        size = file.index_size
        if mtime is None or size is None:
            try:
                info = file.abs_path.stat()
                if mtime is None:
                    mtime = info.st_mtime_ns / 1_000_000
                if size is None:
                    size = info.st_size if index_entry is not None else len(js_utf8_encode(text))
            except (FileNotFoundError, NotADirectoryError):
                if mtime is None:
                    mtime = 0.0
                if size is None:
                    size = len(js_utf8_encode(text))
        source_hash = index_entry.hash if index_entry is not None else _text_hash(text)
        if file.source == "sessions" and index_entry is not None:
            revision = getattr(index_entry, "_extra", {}).get("revisionMs")
            if revision is not None:
                # SQLite mutation timestamps are positive millisecond numbers;
                # REAL-backed integral values use the same spelling as JS.
                revision_text = str(int(revision)) if isinstance(revision, float) and revision.is_integer() else str(revision)
                source_hash = f"sqlite:{revision_text}:{source_hash}"
        return IndexSourceSnapshot(
            file.rel_path, file.source,
            source_hash, text, mtime, size,
            index_entry=deepcopy(index_entry),
            archive_session_id=getattr(file, "archive_session_id", None),
        )
    extra = getattr(file, "extra_index_source", False)
    read = read_extra_index_file(file.abs_path) if extra else _read_index_file(file.abs_path)
    if read is None:
        return None
    raw, info = read
    text = raw.decode("utf-8", errors="replace")
    return IndexSourceSnapshot(
        file.rel_path, file.source, _text_hash(text), text, info.st_mtime_ns / 1_000_000, info.st_size,
        extra_index_source=extra,
    )


def validate_store_config(config: MemoryConfig, embeddings: EmbeddingProvider | None) -> Path:
    """Check everything that makes store construction raise, without side effects.

    Explicit vector search requires a provider. With no flags, the store
    selects the search mode from the host-supplied provider.
    """
    if config.flags is not None and config.flags.vector_search and embeddings is None:
        raise ValueError(
            "vector_search is enabled but no embedding provider was given; "
            "pass an embedding provider or disable it via "
            "FeatureFlags(vector_search=False) for FTS-only mode"
        )
    return config.resolved_store_path()


_INDEX_AGENT_KEY = "sdk_index_agent"


class _UnspecifiedFenceRevision:
    pass


_UNSPECIFIED_FENCE_REVISION = _UnspecifiedFenceRevision()


class SQLiteMemoryStore:
    # Backends opting into the tool's partial-result callback implement the
    # same optional search keyword. Legacy backends need not accept it.
    supports_partial_results = True

    def _uses_row_mutation_revision(self) -> bool:
        """Opt-in full rebuild fencing against actual source and chunk writes."""
        return False

    def _tracks_memory_file_metadata(self) -> bool:
        """Whether a file timestamp or size change requires fresh memory rows."""
        return False

    def _allow_full_reindex(self, workspace: MemoryWorkspace, *, force: bool) -> bool:
        """Check host policy after admission under the workspace publisher guard."""
        return True

    def __init__(
        self,
        config: MemoryConfig,
        embeddings: EmbeddingProvider | None,
        *,
        revision_fence: IndexRevisionFence | None = None,
        artifact_provenance: MemoryArtifactProvenanceStore | None = None,
        embedding_cache_enabled: bool = True,
    ):
        # The ``memory_index_state`` fence a rebuild is published against (see :meth:`reindex`);
        # assignable after construction, ``None`` (default) means no fence.
        self.revision_fence = revision_fence
        self.session_catalog: MemorySessionCatalog | None = None
        self._recall_source_reader: Callable[[], ActiveMemoryRecallSources] | None = None
        # Hosts may share their write observer's trust ledger with indexing.
        # Merely binding it must not create or read the provenance database.
        self.artifact_provenance = artifact_provenance
        self.path = validate_store_config(config, embeddings)
        self.config = config
        self.flags = config.effective_flags()
        self._automatic_keywords = config.flags is None and embeddings is None
        self._verified_keyword_revision: int | None = None
        if self._automatic_keywords:
            self.flags = dataclasses.replace(self.flags, vector_search=False)
        self.embeddings = embeddings
        self.embedding_cache_enabled = embedding_cache_enabled
        self._flush_lock = threading.Condition()
        self._flush_due = 0.0
        self._pending_flush: MemoryWorkspace | None = None
        self._flush_generation = 0
        self._flush_publisher: threading.Thread | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def _search_connection(self, signal: CancellationSignal | None) -> Iterator[sqlite3.Connection]:
        # A read-only connection the caller's signal can interrupt from another
        # thread (sqlite3 interrupt), closed when the search ends.
        db = self.connect()
        remove_listener = signal.add_listener(db.interrupt) if signal is not None else None
        try:
            # All lexical/path/vector probes and their identity gate use one
            # reader generation. Later keyword annotations use a fresh reader
            # while this retrieval transaction remains open. An early partial
            # keyword lease is released before provider work.
            db.execute("BEGIN")
            yield db
        finally:
            if remove_listener is not None:
                remove_listener()
            db.close()

    def _prepared_search_db(self) -> sqlite3.Connection | None:
        """A retrieval transaction already pinned by the managed search, if any."""
        return None

    def defer_warm_flush(self, workspace: MemoryWorkspace) -> bool:
        """Queue a committed daily note for publication without waiting on the writer."""
        if self.flags.vector_search or (workspace.index_sources is not None and "memory" not in workspace.index_sources):
            return False
        self._validated_source_selection(workspace, ("memory",), None, False)
        with closing(self.connect()) as db:
            if self._automatic_keywords and self._has_semantic_index(db):
                return False
            if self.index_identity(db=db)["status"] != "valid":
                return False
            # WAL permits checking a pinned FTS hit against its current metadata.
            # If another reader prevents switching, SQLite still serializes the
            # refresh safely in the current journal mode.
            db.execute("PRAGMA busy_timeout=0")
            try:
                db.execute("PRAGMA journal_mode=WAL").fetchone()
            except sqlite3.OperationalError as error:
                if error.sqlite_errorcode & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
        with self._flush_lock:
            self._flush_generation += 1
            self._pending_flush = workspace
            self._flush_due = time.monotonic() + DEFAULT_MEMORY_WATCH_DEBOUNCE_MS / 1000
            self._start_flush_publisher()
            self._flush_lock.notify_all()
        return True

    def _on_search_snapshot(self, db: sqlite3.Connection) -> None:
        """An actual reader can admit the waiting update before the debounce expires."""
        with self._flush_lock:
            if self._pending_flush is not None:
                self._flush_due = 0
                self._start_flush_publisher()
                self._flush_lock.notify_all()

    def _start_flush_publisher(self) -> None:
        # Caller holds _flush_lock. A burst of writes shares one short-lived worker.
        if self._pending_flush is None or self._flush_publisher is not None:
            return
        worker = threading.Thread(target=self._publish_pending_flush,
                                  name="memory-flush-publication", daemon=False)
        worker.start()
        self._flush_publisher = worker

    def _publish_pending_flush(self) -> None:
        try:
            while True:
                with self._flush_lock:
                    if self._pending_flush is None:
                        self._flush_publisher = None
                        return
                    remaining = self._flush_due - time.monotonic()
                    if remaining > 0:
                        self._flush_lock.wait(remaining)
                        continue
                    generation = self._flush_generation
                    workspace = self._pending_flush
                # Recheck after admission: an explicit reindex may already have
                # covered the flush, or a newer write may have reset the deadline.
                with workspace_index_lock(workspace.root):
                    with self._flush_lock:
                        if self._pending_flush is None or generation != self._flush_generation:
                            continue
                    try:
                        self.reindex_sources(workspace, sources=("memory",))
                    except Exception:
                        logging.getLogger(__name__).exception("Flush index update failed; the next search can retry")
                    else:
                        self._acknowledge_flush(generation, workspace)
                    with self._flush_lock:
                        if generation == self._flush_generation:
                            self._flush_publisher = None
                            return
        finally:
            with self._flush_lock:
                if self._flush_publisher is threading.current_thread():
                    self._flush_publisher = None

    def _acknowledge_flush(self, generation: int, workspace: MemoryWorkspace) -> None:
        with self._flush_lock:
            if generation == self._flush_generation and self._pending_flush is workspace:
                self._pending_flush = None
                self._flush_lock.notify_all()

    def _init_schema(self) -> None:
        path = self.path.resolve()
        if path.is_file():
            # Closing the last writable connection could checkpoint a retired
            # index even on refusal. Read any outstanding frames first.
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
                reader.execute("BEGIN")
                reject_retired_memory_index(reader)
                check_fts_ownership(reader, initializing=True)
                check_source_schema(reader, allow_missing=True)
        with closing(self.connect()) as db, db:
            # The cache checks the host layout before the first schema write.
            # Keep that decision and all initialization under one writer lock.
            db.execute("BEGIN IMMEDIATE")
            check_fts_ownership(db, initializing=True)
            check_source_schema(db, allow_missing=True)
            ensure_embedding_cache_schema(db)
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(id UNINDEXED, text)"
            )
            # One row per indexed file, for path and filename matching (memory_index_paths_fts).
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS paths_fts USING fts5(path, source UNINDEXED)"
            )
            # memory-host-sdk memory-schema.ts. Stores created before this table
            # existed read as "index metadata is missing" until their next reindex.
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {MEMORY_INDEX_META_TABLE} "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            # Source state is private to this Python schema. An empty source
            # still gets a row so later deletion/reopen decisions are sound.
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {INDEX_SOURCES_TABLE} ("
                "source TEXT NOT NULL, path TEXT NOT NULL, hash TEXT NOT NULL, "
                "mtime REAL NOT NULL, size INTEGER NOT NULL, chunk_count INTEGER NOT NULL, "
                "PRIMARY KEY (source, path))"
            )
            # An internal generation protects selective publications even when
            # the host has not supplied a separate origins/revision fence.
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {INDEX_SYNC_TABLE} ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL, "
                "workspace TEXT, needs_rebuild INTEGER NOT NULL DEFAULT 0)"
            )
            db.execute(f"INSERT OR IGNORE INTO {INDEX_SYNC_TABLE}(id, revision) VALUES (1, 0)")
            ensure_publication_schema(db)
            if self._uses_row_mutation_revision():
                self._ensure_row_mutation_revision(db)

    @staticmethod
    def _ensure_row_mutation_revision(db: sqlite3.Connection) -> None:
        """Enroll this database in a prospective, transactional mutation clock.

        Existing databases begin at zero when first enrolled: their earlier
        write history is unknown. Persisted triggers then count every actual
        INSERT, UPDATE and DELETE on either canonical row owner, including
        writes from other connections. The private publication generation and
        an explicitly supplied origins fence retain their separate meanings.
        """
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {_INDEX_MUTATION_TABLE} ("
            "id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL)"
        )
        db.execute(f"INSERT OR IGNORE INTO {_INDEX_MUTATION_TABLE} VALUES (1, 0)")
        for table in ("chunks", INDEX_SOURCES_TABLE):
            for event in ("insert", "update", "delete"):
                db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_mutation_after_{event} "
                    f"AFTER {event.upper()} ON {table} BEGIN "
                    f"UPDATE {_INDEX_MUTATION_TABLE} SET revision=revision+1 WHERE id=1; END"
                )

    def _row_mutation_revision(self, *, db: sqlite3.Connection) -> int:
        row = db.execute(f"SELECT revision FROM {_INDEX_MUTATION_TABLE} WHERE id=1").fetchone()
        if row is None or type(row[0]) is not int or abs(row[0]) > 2 ** 53 - 1:
            raise RuntimeError("Memory index mutation revision is missing or invalid")
        return row[0]

    def bind_session_catalog(self, workspace: MemoryWorkspace) -> None:
        """Share the host's archive identities and the index's origins lookup."""
        self._bind_recall_sources(workspace)
        if workspace.session_catalog is not None:
            self.session_catalog = workspace.session_catalog
            workspace.origin_tombstones = self.origin_tombstones

    def _bind_recall_sources(self, workspace: MemoryWorkspace) -> None:
        if workspace.session_catalog is not None:
            self._recall_source_reader = workspace.session_catalog.active_memory_recall_sources
        elif workspace.openclaw_state_dir is not None:
            self._recall_source_reader = MemoryRemainsSessionCorpus(
                workspace.openclaw_state_dir, agent_id=workspace.agent_id,
            ).file_recall_sources

    def _search_source_filter(self, db: sqlite3.Connection, sources: set[str] | None) -> _SourceFilter:
        """Apply the same ownership decision before every body, path and vector limit."""
        result = _source_filter_clause(sources)
        if not sources or "memory" in sources:
            # Direct path/vector candidate APIs can bypass the ordinary identity
            # gate. Never let them expose a publication from a revoked scope.
            roots = self.config.index_extra_paths
            meta = self.read_index_meta(db=db)
            scope = meta.get("scopeHash") if isinstance(meta, dict) else None
            if ((roots or scope is not None) and scope != resolve_configured_scope_hash(extra_paths=roots)
                    or roots and self._owned_keyword_revision(db) is None):
                result.and_sql += " AND c.source <> 'memory'"
                result.memory_admitted = lambda path: False
            elif not roots and scope is None:
                # A damaged publication cannot establish an external grant.
                result.and_sql += (" AND (c.source <> 'memory' OR c.path IN ('MEMORY.md', 'USER.md')"
                                   " OR c.path GLOB 'memory/*')")
                result.memory_admitted = is_builtin_index_path
            elif roots:
                workspace = Path(self.config.workspace_dir).resolve()

                @lru_cache(maxsize=256)
                def admitted(path: str) -> bool:
                    return (is_builtin_index_path(path)
                            or is_live_extra_index_path(workspace, roots, path))

                # Apply before top-K, including early keyword results. A missing
                # file or new symlink is ineligible while the watcher catches up.
                result.memory_admitted = admitted
                db.create_function("memory_index_path_admitted", 1, admitted)
                result.and_sql += " AND (c.source <> 'memory' OR memory_index_path_admitted(c.path))"
        if sources and "sessions" not in sources:
            return result
        helpers = ActiveMemoryRecallSources(normalize_session_agent_id(self.config.agent_id))
        if self._recall_source_reader is not None:
            # Empty transcripts retain source and path rows, but every hit
            # requires a chunk. Skip the catalog in this case and exclude
            # sessions explicitly even on a caller's autocommit connection.
            if not db.execute("SELECT 1 FROM chunks WHERE source='sessions' LIMIT 1").fetchone():
                result.and_sql += " AND c.source <> 'sessions'"
                return result
            helpers = self._recall_source_reader()
        # A recorded owner can survive the loss of its catalog entry. If
        # the binding changed, wait for a refresh of that archive. Unregistered
        # historical archives retain their ordinary filename-derived identity.
        current = dict(helpers.archive_owners)
        excluded = set()
        for path, owner in db.execute(
            f"SELECT path,session_id FROM {INDEX_ARCHIVE_OWNERS_TABLE} WHERE source='sessions'"
        ):
            name = path.replace("\\", "/").rsplit("/", 1)[-1]
            if is_active_memory_recall_session(owner) or (
                self._recall_source_reader is not None
                and (current.get(name) or parse_usage_counted_session_id_from_file_name(name)) != owner
            ):
                excluded.add(name)
        if excluded:
            helpers = dataclasses.replace(helpers, archives=helpers.archives | excluded)
        result.recall_sources = helpers
        db.create_function("memory_recall_prompt", 1, lru_cache(maxsize=256)(helpers.excludes), deterministic=True)
        result.and_sql += " AND (c.source <> 'sessions' OR memory_recall_prompt(c.path) = 0)"
        return result

    def is_session_forgotten(self, session_id: str) -> bool:
        """Read the current origins marker without changing the host catalog."""
        return bool(self.origin_tombstones([session_id]))

    def origin_tombstones(self, session_ids: Sequence[str]) -> set[str]:
        """Look up just the candidate sessions, once per database and discovery."""
        if not session_ids:
            return set()
        agent = normalize_ledger_agent_id(self.config.agent_id)
        paths = [self.path]
        fence = self.revision_fence
        if (fence is not None and normalize_ledger_agent_id(fence.agent_id) == agent
                and not fence.same_database(self.path)):
            paths.append(fence.database_path)
        return {
            marker.session_id
            for path in paths
            for marker in read_owned_session_tombstones(path, agent, session_ids)
        }

    @staticmethod
    def _existing_forget_revision(db: sqlite3.Connection) -> int | None:
        """Read an already-owned forget marker clock without creating ledger state."""
        if db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='memory_index_state' COLLATE NOCASE"
        ).fetchone() is None:
            return None
        row = db.execute("SELECT revision FROM memory_index_state WHERE id=1").fetchone()
        if row is None:
            return None
        if type(row[0]) is not int or abs(row[0]) > 2 ** 53 - 1:
            raise RuntimeError("Memory forget revision is missing or invalid")
        return row[0]

    def index_revision(self, *, db: sqlite3.Connection | None = None) -> int:
        """The private publication generation, checked like the native owner."""
        if db is None:
            with closing(self.connect()) as connection:
                return self.index_revision(db=connection)
        row = db.execute(f"SELECT revision FROM {INDEX_SYNC_TABLE} WHERE id=1").fetchone()
        if row is None or type(row[0]) is not int or abs(row[0]) > 2 ** 53 - 1:
            raise RuntimeError("Memory index revision is missing or invalid")
        return row[0]

    def read_published_index(self, *, db: sqlite3.Connection | None = None) -> dict:
        """Return complete published rows under one deferred read snapshot.

        A supplied connection may retain its transaction across publications;
        this method leaves that caller-owned snapshot and handle open.
        """
        if db is None:
            with closing(self.connect()) as connection:
                connection.execute("BEGIN")
                return self.read_published_index(db=connection)
        if not db.in_transaction:
            try:
                db.execute("BEGIN")
                return read_published_rows(db, self.index_revision(db=db))
            finally:
                db.rollback()
        return read_published_rows(db, self.index_revision(db=db))

    def _on_index_publication_write(
        self, db: sqlite3.Connection, *, changes: int, error: BaseException | None,
    ) -> None:
        """Observe a real prepared-write attempt before its transaction commits or rolls back."""

    def _on_index_preparation_admitted(self) -> None:
        """A checked publisher may now prepare its selected sources."""
        return None

    def publish_prepared_index(
        self,
        prepared: PreparedIndexRevision,
        expected_revision: int,
        *,
        on_begin: Callable[[sqlite3.Connection], None] | None = None,
        with_commit: Callable[[Callable[[], None]], None] | None = None,
        owner_check: Callable[[sqlite3.Connection], None] | None = None,
        expected_fence_revision: int | None | _UnspecifiedFenceRevision = _UNSPECIFIED_FENCE_REVISION,
    ) -> int:
        """Atomically publish prepared chunks, metadata and source state.

        The connection owns BEGIN IMMEDIATE through COMMIT. Hooks run inside
        that owner, permitting admission/commit services and failure injection
        without making partial rows visible to independent readers. Generated
        embedding cache entries are deliberately outside this transaction.
        """
        fence = self.revision_fence
        if isinstance(expected_fence_revision, _UnspecifiedFenceRevision):
            expected_fence_revision = fence.read() if fence is not None else None
        same_database = fence is not None and fence.same_database(self.path)
        guard = (fence.publication_guard(expected_fence_revision)
                 if fence is not None and not same_database else nullcontext())
        with guard, closing(self.connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
                if on_begin is not None:
                    on_begin(db)
                if fence is not None:
                    if same_database:
                        fence.assert_unchanged_in(db, expected_fence_revision)
                    else:
                        fence.assert_unchanged(expected_fence_revision)
                if owner_check is not None:
                    owner_check(db)
                current_revision = self.index_revision(db=db)
                if isinstance(expected_revision, bool) or current_revision != expected_revision:
                    raise MemoryIndexRevisionConflictError(
                        "Memory index changed while full reindex was building "
                        f"(expected revision {expected_revision}, found {current_revision}); "
                        "retry the full reindex."
                    )
                changes_before = db.total_changes
                try:
                    write_prepared_index(db, prepared)
                except BaseException as error:
                    self._on_index_publication_write(
                        db, changes=db.total_changes - changes_before, error=error,
                    )
                    raise
                else:
                    self._on_index_publication_write(
                        db, changes=db.total_changes - changes_before, error=None,
                    )
                db.execute(
                    f"INSERT OR REPLACE INTO {MEMORY_INDEX_META_TABLE}(key, value) VALUES (?, ?)",
                    (_INDEX_AGENT_KEY, normalize_session_agent_id(self.config.agent_id)),
                )
                db.execute(
                    f"UPDATE {INDEX_SYNC_TABLE} SET revision=revision+1, "
                    "workspace=?, needs_rebuild=0 WHERE id=1", (prepared.workspace,),
                )
                if fence is not None and same_database:
                    fence.bump_in(db)
                new_revision = self.index_revision(db=db)
                if with_commit is None:
                    db.commit()
                else:
                    with_commit(db.commit)
                    if db.in_transaction:
                        raise RuntimeError("Index publication did not commit")
            except BaseException:
                db.rollback()
                raise
        return new_revision

    def _index_provider(self) -> dict[str, Any] | None:
        return self._index_provider_for(self.embeddings)

    def _index_provider_for(self, embeddings: EmbeddingProvider | None) -> dict[str, Any] | None:
        # The embedder only counts while vector search is on; otherwise the
        # index is FTS-only (provider none / model fts-only).
        if not self.flags.vector_search or embeddings is None:
            return None
        provider: dict[str, Any] = {"id": embeddings.provider_id, "model": embeddings.model}
        dimensions = getattr(embeddings, "output_dimensions", None)
        if dimensions is not None:
            provider["dimensions"] = dimensions
        return provider

    def _provider_identities(self) -> list[dict[str, str]]:
        return self._embedding_owner(self.embeddings).identities

    def _embedding_owner(self, embeddings: EmbeddingProvider | None) -> _EmbeddingOwner:
        provider = self._index_provider_for(embeddings)
        cache_key_data = getattr(embeddings, "cache_key_data", None)
        if callable(cache_key_data):
            cache_key_data = cache_key_data()
        aliases = getattr(embeddings, "index_identity_aliases", ())
        if callable(aliases):
            aliases = aliases()
        identities = resolve_memory_index_provider_identities(
            provider,
            cache_key_data=cache_key_data if provider is not None else None,
            aliases=aliases if provider is not None else (),
            document_prefix=(self.config.embedding_input_format.document
                             if self.config.embedding_input_format is not None else None),
        )
        return _EmbeddingOwner(embeddings, provider, identities)

    def _embedding_owner_changed(self, owner: _EmbeddingOwner) -> bool:
        # An equivalent replacement can take over the store, but the original
        # adapter still performs this request. Check both against the same snapshot.
        def changed(adapter: EmbeddingProvider | None) -> bool:
            active = self._embedding_owner(adapter)
            # Read the declaration again after the adapter's identity callbacks.
            provider = self._index_provider_for(adapter)
            width = provider.get("dimensions") if provider is not None else None
            return (active.identities != owner.identities or provider != owner.provider
                    or type(width) is not type(owner.dimensions))

        current = self.embeddings
        adapters = (current,) if current is owner.adapter else (current, owner.adapter)
        # A key or alias callback can refresh weights while returning the old
        # key. Confirm the complete identity after those callbacks, checking
        # the adapter that will send the request last. Providers must expose
        # stable metadata between refreshes.
        for _ in range(2):
            if any(changed(adapter) for adapter in adapters) or self.embeddings is not current:
                return True
        return False

    def _dispatch_embedding(
        self, owner: _EmbeddingOwner, send: Callable[[], _EmbeddingResult],
        *, signal: CancellationSignal | None = None,
    ) -> _EmbeddingResult:
        def check() -> None:
            _checkpoint(signal)
            changed = self._embedding_owner_changed(owner)
            _checkpoint(signal)
            if changed:
                raise _EmbeddingOwnerChanged("Memory index owner changed during embedding. Retry with the active owner.")

        check()
        try:
            result = send()
        except Exception:
            # The retry loop propagates the original error on cancellation.
            # Otherwise skip waits and splits for a retired owner.
            if signal is None or not signal.aborted:
                check()
            raise
        check()
        return result

    def _provider_key(self) -> str:
        return self._provider_identities()[0]["providerKey"]

    def read_index_meta(self, *, db: sqlite3.Connection | None = None) -> object:
        """The stored index identity JSON, or ``None`` (``readMeta``)."""
        if db is None:
            with closing(self.connect()) as connection:
                return self.read_index_meta(db=connection)
        row = db.execute(
            f"SELECT value FROM {MEMORY_INDEX_META_TABLE} WHERE key = ?",
            (MEMORY_INDEX_META_KEY,),
        ).fetchone()
        return parse_index_meta(row[0] if row else None)

    def _has_indexed_chunks(self) -> bool:
        with self.connect() as db:
            return db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is not None

    def index_identity(self, *, db: sqlite3.Connection | None = None) -> dict[str, Any]:
        """Whether the index matches this store's provider and settings.

        ``{"status": "valid"}``, or ``missing``/``mismatched`` with an upstream
        reason (``manager-reindex-state.ts`` ``resolveMemoryIndexIdentityState``).
        Searches return no hits and ``memory_search`` pauses until
        :meth:`reindex` writes fresh metadata.
        """
        if db is None:
            with closing(self.connect()) as connection:
                connection.execute("BEGIN")
                return self.index_identity(db=connection)
        return self._resolve_index_identity(db=db, provider_key_known=True)

    def _resolve_index_identity(self, *, db: sqlite3.Connection, provider_key_known: bool) -> dict[str, Any]:
        """Read identity under the caller's actual provider-knowledge phase.

        Public inspection and all ordinary retrieval gates remain strict. The
        managed owner can use its not-yet-initialized phase for plain status.
        """
        meta = self.read_index_meta(db=db)
        provider = self._index_provider()
        identities = self._provider_identities()
        provider_key = identities[0]["providerKey"]
        if self.config.index_extra_paths and isinstance(meta, dict) and self._owned_keyword_revision(db) is None:
            return {"status": "mismatched", "owner": "configuration", "code": "scope",
                    "reason": "The extra index paths belong to a different or invalidated workspace"}
        if self._automatic_keywords and isinstance(meta, dict):
            revision = self._owned_keyword_revision(db)
            if revision is None:
                return {"status": "mismatched", "owner": "configuration", "code": "scope",
                        "reason": "No current keyword index for this workspace and agent"}
            if (isinstance(meta.get("provider"), str) and meta["provider"] != NO_PROVIDER_ID
                    and isinstance(meta.get("model"), str) and isinstance(meta.get("providerKey"), str)):
                if self._verified_keyword_revision != revision:
                    return {"status": "mismatched", "owner": "configuration", "code": "scope",
                            "reason": "The published vector index does not match the current memory sources"}
                # Validate the published namespace for lexical reads. It never authorizes
                # new vector writes or calls to an unavailable embedding provider.
                provider = {"id": meta["provider"], "model": meta["model"]}
                provider_key = meta["providerKey"]
        return resolve_memory_index_identity_state(
            meta=meta,
            provider=provider,
            provider_key=provider_key,
            provider_aliases=identities[1:],
            provider_key_known=provider_key_known,
            declared_dimensions=provider.get("dimensions") if provider is not None else None,
            configured_sources=resolve_configured_sources_for_meta(CONFIGURED_SOURCES),
            configured_scope_hash=resolve_configured_scope_hash(extra_paths=self.config.index_extra_paths),
            chunk_tokens=CHUNK_TOKENS,
            chunk_overlap=CHUNK_OVERLAP,
            vector_ready=self._index_provider() is not None,
            has_indexed_chunks=db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is not None,
            fts_tokenizer=DEFAULT_FTS_TOKENIZER,
            )

    def _build_index_meta(
        self, vector_dims: int | None, *, provider: dict[str, Any] | None, provider_key: str,
    ) -> dict:
        model = provider["model"] if provider is not None else FTS_ONLY_MODEL
        versions = {"chunkingVersion": MEMORY_CHUNKING_VERSION}
        versions["embeddingInputFormatVersion"] = embedding_input_format_version(model)
        meta = {
            "model": model,
            "provider": provider["id"] if provider is not None else NO_PROVIDER_ID,
            "providerKey": provider_key,
            "sources": resolve_configured_sources_for_meta(CONFIGURED_SOURCES),
            "scopeHash": resolve_configured_scope_hash(extra_paths=self.config.index_extra_paths),
            "chunkTokens": CHUNK_TOKENS,
            "chunkOverlap": CHUNK_OVERLAP,
            **versions,
            "ftsTokenizer": DEFAULT_FTS_TOKENIZER,
            "provenanceVersion": MEMORY_INDEX_PROVENANCE_VERSION,
        }
        if provider is not None and vector_dims:
            meta["vectorDims"] = vector_dims
        return meta

    def _has_semantic_index(self, db: sqlite3.Connection) -> bool:
        meta = self.read_index_meta(db=db)
        if isinstance(meta, dict) and meta.get("model") not in (None, FTS_ONLY_MODEL):
            return True
        if isinstance(meta, dict) and meta.get("model") == FTS_ONLY_MODEL and meta.get("provider") == NO_PROVIDER_ID:
            return False
        return db.execute(
            f"SELECT 1 FROM {CHUNK_DETAILS_TABLE} WHERE model <> ? LIMIT 1", (FTS_ONLY_MODEL,)
        ).fetchone() is not None

    def _owned_keyword_revision(self, db: sqlite3.Connection) -> int | None:
        row = db.execute(
            f"SELECT revision FROM {INDEX_SYNC_TABLE}, {MEMORY_INDEX_META_TABLE} "
            "WHERE id=1 AND workspace=? AND needs_rebuild=0 AND key=? AND value=?",
            (str(Path(self.config.workspace_dir).resolve()), _INDEX_AGENT_KEY,
             normalize_session_agent_id(self.config.agent_id)),
        ).fetchone()
        return row[0] if row else None

    def project_memory_candidates(self, keys: set[str]) -> list[tuple[int, int, str]]:
        """Read at most 48 trusted facts for the current workspace and all requested projects."""
        from memory_remains.bootstrap.files import read_workspace_bootstrap_file
        from memory_remains.index.preparation import INVALID_PROJECT_ANNOTATION_KEY

        root = Path(self.config.workspace_dir)
        with self._search_connection(None) as db:
            if self._owned_keyword_revision(db) is None or self.index_identity(db=db)["status"] != "valid":
                return []
            source = db.execute(
                f"SELECT hash FROM {INDEX_SOURCES_TABLE} WHERE source='memory' AND path='MEMORY.md'"
            ).fetchone()
            if not source:
                return []
            note = read_workspace_bootstrap_file(root / "MEMORY.md", root)
            if note.content is None or _text_hash(note.content) != source[0]:
                return []
            if self.artifact_provenance is not None:
                recorded = self.artifact_provenance.read(
                    workspace_dir=root, relative_path="MEMORY.md", require_valid=True,
                )
                if recorded is not None and recorded.origin_class == "untrusted":
                    return []
            rows = db.execute(
                "SELECT COALESCE(r.importance, 0), c.start_line, c.text, r.project_key FROM chunks c "
                f"JOIN {CHUNK_RECALL_TABLE} r ON r.chunk_id=c.id "
                f"JOIN {CHUNK_PROVENANCE_TABLE} p ON p.chunk_id=c.id "
                "WHERE c.source='memory' AND c.path='MEMORY.md' AND r.project_key IS NOT NULL "
                "AND p.origin_class IN ('owner', 'agent') ORDER BY COALESCE(r.importance, 0) DESC, c.id"
            )
            selected = []
            for importance, start, text, projects in rows:
                stored = {key.strip() for key in projects.split(";") if key.strip()}
                if stored and INVALID_PROJECT_ANNOTATION_KEY not in stored and stored <= keys:
                    selected.append((importance, start, text))
                    if len(selected) == 48:
                        break
            return selected

    def _verify_keyword_snapshot(self, db: sqlite3.Connection, workspace: MemoryWorkspace) -> None:
        """Admit lexical reads only from an unchanged publication owned by this caller."""
        self._verified_keyword_revision = None
        revision = self._owned_keyword_revision(db)
        if revision is None or workspace.root.resolve() != Path(self.config.workspace_dir).resolve():
            return
        published = {(source, path): (digest, owner) for source, path, digest, owner in db.execute(
            f"SELECT source, path, hash, session_id FROM {INDEX_SOURCES_TABLE} "
            f"LEFT JOIN {INDEX_ARCHIVE_OWNERS_TABLE} USING (source, path)"
        )}
        snapshots = self._read_source_snapshots(workspace)
        # A legacy vector index can only be read until its provider returns.
        # Require every admitted path and content hash, and verify ownership
        # whenever the publication recorded it.
        if published.keys() == snapshots.keys() and all(
            snapshots[key].hash == digest and (owner is None or snapshots[key].archive_session_id == owner)
            for key, (digest, owner) in published.items()
        ):
            self._verified_keyword_revision = revision

    def refresh_on_open(self, workspace: MemoryWorkspace, *, reindex: bool = True) -> None:
        """Refresh the workspace or open an existing semantic publication for keyword reads."""
        if self._automatic_keywords:
            with closing(self.connect()) as db:
                db.execute("BEGIN")
                if self._has_semantic_index(db):
                    self._verify_keyword_snapshot(db, workspace)
                    return
        if reindex:
            self.reindex(workspace)

    def reindex(self, workspace: MemoryWorkspace, *, force: bool = False) -> int:
        """Refresh changed sources and return the number of eligible files.

        ``force=True`` reparses all sources for explicit index repair, while
        still reusing valid provider-scoped cached embeddings. Every refresh
        discovers and replacement-decodes the current sources, as
        upstream source hashing does. Only matching source hashes under a valid
        index identity reuse existing chunks. Generated document embeddings are
        persisted separately after response/source/generation validation, so a
        later index publication failure can retain that valid reusable batch.

        Chunk/FTS/path/source/meta changes publish in one immediate transaction.
        The private generation prevents two selective publications from mixing
        prepared revisions. A supplied origins fence is checked in that same
        transaction when it shares this database; its separate-database gap is
        unchanged and remains documented on IndexRevisionFence.
        Cooperating curated write/refresh pairs and refreshes share a reentrant
        process-local workspace guard; raw filesystem and external-process
        changes are still checked rather than retried implicitly.
        """
        with workspace_index_lock(workspace.root):
            if not self._allow_full_reindex(workspace, force=force):
                return 0
            with self._flush_lock:
                generation = self._flush_generation
            count = self._reindex_locked(workspace, force=force)
            self._acknowledge_flush(generation, workspace)
            return count

    def reindex_sources(self, workspace: MemoryWorkspace, *, sources: Collection[str],
                        paths: Collection[str] | None = None, force_sources: bool = False) -> int:
        """Refresh an explicit source domain without replacing unrelated rows.

        ``paths=None`` reconciles every path in the selected corpora. An empty
        path collection selects nothing. Missing/ineligible sources are removed
        only inside that domain; unselected memory and transcript rows remain.
        ``force_sources`` reparses the selection under the existing namespace.
        A cold, mismatched or invalidated index requires ordinary full reindex;
        this method never silently broadens a selected publication into one.
        Returns the actual number of eligible selected source files.
        Ordinary publisher cleanup of orphan rows is unchanged; the selection
        preserves unrelated published sources rather than certifying orphans.
        """
        selection = self._validated_source_selection(workspace, sources, paths, force_sources)
        with workspace_index_lock(workspace.root):
            return self._reindex_locked(workspace, force=False, selection=selection, force_sources=force_sources)

    def _validated_source_selection(self, workspace: MemoryWorkspace, sources: Collection[str],
                                    paths: Collection[str] | None, force_sources: bool) -> _IndexSourceSelection:
        """Check a selected publication request; nothing is read or published."""
        if isinstance(sources, (str, bytes)):
            raise ValueError("Selected sources must be a collection of memory/sessions names")
        selected_sources = frozenset(sources)
        if not selected_sources or not selected_sources <= {"memory", "sessions"}:
            raise ValueError("Selected sources must contain only memory/sessions names")
        if isinstance(paths, (str, bytes)):
            raise ValueError("Selected paths must be a collection of canonical relative paths")
        selected_paths = frozenset(paths) if paths is not None else None
        def valid_path(path: str) -> bool:
            if not isinstance(path, str) or not path or "\\" in path or "\0" in path:
                return False
            relative = PurePosixPath(path)
            if relative.is_absolute() or str(relative) != path:
                return False
            if ".." not in relative.parts:
                return True
            # Only an exact published name under a granted root can select a
            # sibling note. Do not follow links or require a deleted file to exist.
            candidate = Path(os.path.abspath(workspace.root / path))
            return (
                selected_sources == {"memory"}
                and matches_extra_index_path(workspace.root, self.config.index_extra_paths, candidate)
                and os.path.relpath(candidate, workspace.root).replace(os.sep, "/") == path
            )

        if selected_paths is not None and not all(valid_path(path) for path in selected_paths):
            raise ValueError("Selected paths must be canonical relative paths")
        if type(force_sources) is not bool:
            raise TypeError("force_sources must be a boolean")
        if (Path(self.config.workspace_dir).resolve() != workspace.root.resolve()
                or normalize_session_agent_id(self.config.agent_id) != normalize_session_agent_id(workspace.agent_id)):
            raise ValueError("The selected refresh configuration and workspace must have the same owner")
        return _IndexSourceSelection(selected_sources, selected_paths)

    def _reindex_locked(self, workspace: MemoryWorkspace, *, force: bool,
                        selection: _IndexSourceSelection | None = None, force_sources: bool = False) -> int:
        # Direct store clients can publish without a host binding. Keep the
        # reader for later metadata changes without mutating their workspace.
        if (self._recall_source_reader is None
                and (selection is None or "sessions" in selection.sources)
                and (workspace.index_sources is None or "sessions" in workspace.index_sources)):
            self._bind_recall_sources(workspace)
        fence = self.revision_fence
        expected_fence = fence.read() if fence is not None else None
        same_database = fence is not None and fence.same_database(self.path)
        owner = self._embedding_owner(self.embeddings)
        embedding_provider, provider, identities = owner.adapter, owner.provider, owner.identities
        document_prefix = (embedding_input_prefixes(self.config, provider["model"]).document
                           if provider is not None else "")
        provider_key = identities[0]["providerKey"]
        next_meta = self._build_index_meta(None, provider=provider, provider_key=provider_key)
        chunk_tokens, chunk_overlap = next_meta["chunkTokens"], next_meta["chunkOverlap"]
        workspace_root = str(workspace.root.resolve())
        # Forget commits its marker before it purges the old publication.
        # Close that gap for incremental catalog updates as well as rebuilds.
        publishes_catalog = (
            workspace.session_catalog is not None
            and (workspace.index_sources is None or "sessions" in workspace.index_sources)
            and (selection is None or "sessions" in selection.sources)
        )
        implicit_forget_fence = not same_database and (
            publishes_catalog or (fence is None and self._uses_row_mutation_revision())
        )
        with closing(self.connect()) as db:
            if self._automatic_keywords or self._uses_row_mutation_revision():
                db.execute("BEGIN")
            if self._automatic_keywords and self._has_semantic_index(db):
                self._verify_keyword_snapshot(db, workspace)
                raise MemoryIndexRequiresFullReindexError(
                    "Cannot refresh an existing vector index until its embedding provider is available."
                )
            mutation_generation = None
            if self._uses_row_mutation_revision():
                mutation_generation = self._row_mutation_revision(db=db)
            expected_forget_revision = self._existing_forget_revision(db) if implicit_forget_fence else None
            generation, previous_workspace, needs_rebuild = db.execute(
                f"SELECT revision, workspace, needs_rebuild FROM {INDEX_SYNC_TABLE} WHERE id = 1"
            ).fetchone()
            if self._automatic_keywords and previous_workspace is not None:
                agent = db.execute(
                    f"SELECT value FROM {MEMORY_INDEX_META_TABLE} WHERE key=?", (_INDEX_AGENT_KEY,)
                ).fetchone()
                if (previous_workspace != workspace_root or agent is None
                        or agent[0] != normalize_session_agent_id(self.config.agent_id)):
                    raise MemoryIndexRequiresFullReindexError("This index has a different or unknown owner.")
            check_source_schema(db)
            previous_source_rows = db.execute(
                f"SELECT source, path, hash, chunk_count, mtime, size FROM {INDEX_SOURCES_TABLE}"
            ).fetchall()
            previous_sources = {
                (source, path): (chunk_hash, chunk_count)
                for source, path, chunk_hash, chunk_count, _, _ in previous_source_rows
            }
            previous_source_metadata = {(source, path): (chunk_hash, mtime, size)
                                        for source, path, chunk_hash, _, mtime, size in previous_source_rows}
            archive_owners = {(source, path): session_id for source, path, session_id in db.execute(
                f"SELECT source, path, session_id FROM {INDEX_ARCHIVE_OWNERS_TABLE}"
            )}
            previous_counts = {
                (source, path): count for source, path, count in db.execute(
                    "SELECT source, path, COUNT(*) FROM chunks GROUP BY source, path"
                )
            }
            metadata_missing = missing_metadata_sources(db)
        meta = self.read_index_meta()
        rebuild = (
            force or bool(needs_rebuild) or previous_workspace != workspace_root
            or self.index_identity()["status"] != "valid"
        )
        if selection is not None and rebuild:
            raise MemoryIndexRequiresFullReindexError(
                "Selected source refresh requires a current full index for this workspace; call reindex(workspace)."
            )
        self._on_index_preparation_admitted()
        snapshots = (self._read_source_snapshots(workspace) if selection is None else
                     self._read_source_snapshots(workspace, selection=selection))
        def content_hash(key, value):
            return value.rsplit(":", 1)[-1] if key[0] == "sessions" and value.startswith("sqlite:") else value

        track_metadata = self._tracks_memory_file_metadata()
        changed = {
            key for key, entry in snapshots.items()
            if rebuild or force_sources or key in metadata_missing
            or key not in previous_sources
            or archive_owners.get(key) != entry.archive_session_id
            or previous_sources[key][1] != previous_counts.get(key, 0)
            or content_hash(key, previous_sources[key][0]) != content_hash(key, entry.hash)
            or ((track_metadata or entry.extra_index_source) and key[0] == "memory"
                and previous_source_metadata[key][1:] != (entry.mtime, entry.size))
        }
        previous_keys = set(previous_sources) | set(previous_counts)
        selected_previous = previous_keys if selection is None else {key for key in previous_keys if selection.includes(key)}
        removed = selected_previous - snapshots.keys()
        remaining_old = (snapshots.keys() - changed if selection is None else previous_keys - changed - removed)
        active_dimensions = (
            meta.get("vectorDims") if provider is not None and isinstance(meta, dict)
            and any(previous_counts.get(key, 0) for key in remaining_old) else None
        )
        declared_dimensions = owner.dimensions
        if active_dimensions is not None and (
            isinstance(active_dimensions, bool) or not isinstance(active_dimensions, int)
            or active_dimensions <= 0
            or (declared_dimensions is not None and active_dimensions != declared_dimensions)
        ):
            if selection is not None:
                raise MemoryIndexRequiresFullReindexError(
                    "Selected source refresh cannot repair an invalid vector namespace; call reindex(workspace)."
                )
            # A malformed legacy dimension cannot authorize mixing old vectors
            # with newly generated ones. Rebuild all sources instead.
            rebuild = True
            changed = set(snapshots)
            remaining_old = set()
            active_dimensions = None
        if declared_dimensions is not None:
            active_dimensions = declared_dimensions

        def assert_existing_forget_revision(db: sqlite3.Connection) -> None:
            if implicit_forget_fence and (rebuild or publishes_catalog):
                live = self._existing_forget_revision(db)
                if live != expected_forget_revision:
                    raise MemoryIndexRevisionConflictError(
                        "Memory index changed while reindex was building "
                        f"(expected revision {expected_forget_revision}, found {live}); "
                        "retry the full reindex."
                    )

        def assert_owner(db: sqlite3.Connection) -> None:
            assert_existing_forget_revision(db)
            if fence is not None:
                if same_database:
                    fence.assert_unchanged_in(db, expected_fence)
                else:
                    fence.assert_unchanged(expected_fence)
            def owner_changed():
                return (
                    self._index_provider() != provider or self._provider_identities() != identities
                    or self._build_index_meta(None, provider=provider, provider_key=provider_key) != next_meta
                    or str(workspace.root.resolve()) != workspace_root
                )

            if rebuild and mutation_generation is not None:
                current_mutation = self._row_mutation_revision(db=db)
                if current_mutation != mutation_generation:
                    if owner_changed():
                        raise MemoryIndexSourceChangedError(
                            "Memory index owner changed while refresh was being prepared; retry the index refresh."
                        )
                    raise MemoryIndexRevisionConflictError(
                        "Memory index changed while full reindex was building "
                        f"(expected revision {mutation_generation}, found {current_mutation}); "
                        "retry the full reindex."
                    )
            revision = db.execute(
                f"SELECT revision FROM {INDEX_SYNC_TABLE} WHERE id = 1"
            ).fetchone()[0]
            if revision != generation:
                raise MemoryIndexSourceChangedError(
                    "Memory index changed while refresh was being prepared; retry the index refresh."
                )
            if owner_changed():
                raise MemoryIndexSourceChangedError(
                    "Memory index owner changed while refresh was being prepared; retry the index refresh."
                )

        prepared_snapshots: dict[tuple[str, str], IndexSourceSnapshot] = {}

        def read_current_sources():
            return (self._read_source_snapshots(workspace) if selection is None else
                    self._read_source_snapshots(workspace, selection=selection))

        def assert_sources_current(candidate: IndexSourceSnapshot | None = None) -> None:
            # Prefer the established ledger diagnostic when forget changed the
            # revision, before another host projection could hide the cause.
            if fence is not None:
                fence.assert_unchanged(expected_fence)
            if implicit_forget_fence:
                with closing(self.connect()) as db:
                    assert_existing_forget_revision(db)
            current = read_current_sources()
            expected = snapshots if candidate is None else {(candidate.source, candidate.path): candidate}
            observed = current if candidate is None else {
                key: current[key] for key in expected if key in current
            }
            if ({key: entry.publication_identity for key, entry in observed.items()}
                    != {key: entry.publication_identity for key, entry in expected.items()}):
                raise MemoryIndexSourceChangedError(
                    "Memory source changed while refresh was being prepared; retry the index refresh."
                )
            if candidate is None and any(
                key not in current or current[key].publication_identity != entry.publication_identity
                for key, entry in prepared_snapshots.items()
            ):
                raise MemoryIndexSourceChangedError(
                    "Memory source changed while refresh was being prepared; retry the index refresh."
                )
            if candidate is None:
                # A save can preserve decoded content while changing the file's
                # time or byte count. Use the verified file for both the source
                # row and chunk provenance. Keep session projections intact.
                for key in changed:
                    if key[0] == "memory":
                        snapshots[key] = current[key]

        metadata_updates = {key for key in snapshots.keys() - changed if key[0] == "sessions"
                            and previous_source_metadata.get(key) !=
                            (snapshots[key].hash, snapshots[key].mtime, snapshots[key].size)}

        def refresh_source_metadata(db):
            if metadata_updates:
                check_source_schema(db)
            for key in metadata_updates:
                entry = snapshots[key]
                updated = db.execute(
                    f"UPDATE {INDEX_SOURCES_TABLE} SET hash=?,mtime=?,size=? "
                    "WHERE source=? AND path=? AND hash=?",
                    (entry.hash, entry.mtime, entry.size, key[0], key[1], previous_sources[key][0]),
                ).rowcount
                if updated != 1:
                    raise MemoryIndexSourceChangedError(
                        "Memory session source changed during metadata refresh; retry the index refresh."
                    )

        def assert_owner_and_refresh_metadata(db):
            assert_owner(db)
            refresh_source_metadata(db)

        if not rebuild and not changed and not removed:
            if metadata_updates:
                assert_sources_current()
            with self.connect() as db:
                if metadata_updates:
                    db.execute("BEGIN IMMEDIATE")
                assert_owner(db)
                if metadata_updates:
                    refresh_source_metadata(db)
                    db.execute(f"UPDATE {INDEX_SYNC_TABLE} SET revision=revision+1 WHERE id=1")
            return len(snapshots)

        prepared: dict[tuple[str, str], list[MemoryChunk]] = {}
        chunks: list[MemoryChunk] = []
        retained_ids: set[str] = set()
        embeddings: list[list[float]] = []
        chunk_refs: list[dict] = []
        if provider is not None:
            def document_text(item):
                return document_prefix + chunks[item["index"]].text

            def accept_generated(batch, generated, candidate):
                nonlocal active_dimensions
                try:
                    dimensions = validate_memory_embedding_batch(
                        generated, len(batch), dimensions=active_dimensions,
                    )
                except ValueError:
                    # A declared width identifies exactly which response is
                    # invalid. Only an inferred width can leave the space ambiguous.
                    if (declared_dimensions is None and active_dimensions is not None
                            and isinstance(generated, list)
                            and any(is_valid_memory_embedding(value)
                                    and len(value) != active_dimensions for value in generated)):
                        # Separate successful requests can disagree. Keep
                        # published rows but discard this ambiguous space.
                        with self.connect() as db:
                            db.execute("BEGIN IMMEDIATE")
                            assert_owner(db)
                            clear_memory_embedding_cache_identities(db, identities)
                            db.execute(
                                f"UPDATE {INDEX_SYNC_TABLE} SET needs_rebuild = 1, "
                                "revision = revision + 1 WHERE id = 1"
                            )
                    raise
                active_dimensions = dimensions
                # Only this response's source authorizes its cache entries.
                # An independent source can change before its own turn.
                assert_sources_current(candidate)
                with self.connect() as db:
                    db.execute("BEGIN IMMEDIATE")
                    assert_owner(db)
                    upsert_memory_embedding_cache(
                        db, enabled=self.embedding_cache_enabled, provider=provider, provider_key=provider_key,
                        max_entries=EMBEDDING_CACHE_MAX_ENTRIES, provider_identities=identities,
                        entries=[{"hash": chunk_refs[item["index"]]["hash"], "embedding": value}
                                 for item, value in zip(batch, generated, strict=True)],
                    )
                for item, value in zip(batch, generated, strict=True):
                    embeddings[item["index"]] = value

        for key, entry in snapshots.items():
            if key not in changed:
                continue
            if provider is not None:
                # Prepare one immutable read when this source's turn starts.
                # Keep the original snapshots for the global publication fence.
                candidate = read_current_sources().get(key)
                if candidate is None:
                    raise MemoryIndexSourceChangedError(
                        "Memory source changed while refresh was being prepared; retry the index refresh."
                    )
                entry = candidate
                prepared_snapshots[key] = candidate
            source_chunks = self._prepare_source_chunks(entry, chunk_tokens, chunk_overlap)
            if (entry.source == "memory"):
                source_chunks = attach_memory_headings(
                    source_chunks, entry.text, chunk_tokens, hidden_lines=entry.hidden_lines,
                )
            if provider is not None:
                source_chunks = enforce_embedding_max_input_tokens(
                    embedding_provider, source_chunks, document_prefix=document_prefix,
                )
            source_refs = [_chunk_publication_fields(chunk, entry, next_meta["model"]) for chunk in source_chunks]
            if (not rebuild and source_chunks
                    and entry.kind != "multimodal" and previous_counts.get(key)):
                # The ordinary index owner keeps content and embeddings under the canonical
                # row ID; provenance/recall still follow the newly prepared source.
                ids = {ref["id"] for ref in source_refs}
                with closing(self.connect()) as db:
                    eligible = _eligible_index_rows(db, key, next_meta["model"], semantic=provider is not None,
                                                    dimensions=active_dimensions or (meta or {}).get("vectorDims"))
                keep = ids & eligible.keys()
                if provider is not None and keep:
                    if active_dimensions is None:
                        active_dimensions = next(eligible[ref["id"]] for ref in source_refs if ref["id"] in keep)
                    keep = {chunk_id for chunk_id in keep if eligible[chunk_id] == active_dimensions}
                if keep or (eligible and entry.source == "sessions"):
                    # Duplicate canonical IDs represent one row in an incremental plan.
                    unique = {}
                    for ref, chunk in zip(source_refs, source_chunks, strict=True):
                        unique.setdefault(ref["id"], (ref, chunk))
                    source_refs = [ref for ref, _ in unique.values()]
                    source_chunks = [chunk for _, chunk in unique.values()]
                    retained_ids.update(keep)
            prepared[key] = source_chunks
            source_offset = len(chunks)
            chunks.extend(source_chunks)
            embeddings.extend([] for _ in source_chunks)
            chunk_refs.extend(source_refs)
            if provider is not None and embedding_provider is not None and source_chunks:
                # Fresh cache lookup at each source boundary permits reuse of
                # vectors admitted by an earlier source in this refresh.
                with self.connect() as db:
                    cached = load_memory_embedding_cache(
                        db, enabled=self.embedding_cache_enabled, provider_identities=identities,
                        hashes=[ref["hash"] for ref in source_refs if ref["id"] not in retained_ids],
                    )
                # Hits and generated vectors must inhabit one space, including
                # across provider aliases and an ordinary process restart.
                for chunk_hash, embedding in list(cached.items()):
                    valid = (is_valid_memory_embedding(embedding) if active_dimensions is None
                             else is_valid_memory_embedding(embedding, active_dimensions))
                    if not valid:
                        del cached[chunk_hash]
                    elif active_dimensions is None:
                        active_dimensions = len(embedding)
                collected = collect_memory_cached_embeddings(
                    [None if ref["id"] in retained_ids else ref for ref in source_refs], cached,
                )
                embeddings[source_offset:source_offset + len(source_chunks)] = collected["embeddings"]
                source_missing = [{**item, "index": source_offset + item["index"]}
                                  for item in collected["missing"]]
                batches = build_memory_embedding_batches(source_missing, document_text)
                for batch in batches:
                    run_memory_embedding_batch_retry_with_split(
                        batch,
                        lambda items: self._dispatch_embedding(
                            owner,
                            lambda: embedding_provider.embed_documents([document_text(item) for item in items]),
                        ),
                        max_inputs_per_request=getattr(embedding_provider, "max_inputs_per_request", None),
                        on_success=lambda items, values: accept_generated(items, values, entry),
                    )

        assert_sources_current()
        has_chunks = bool(chunks) or any(previous_counts.get(key, 0) for key in remaining_old)
        vector_dims = active_dimensions if provider is not None and has_chunks else None
        # Ordinary source sync keeps an already-admitted stored namespace,
        # including the canonical identity of a declared compatible alias.
        # A full rebuild selects the current provider's canonical namespace.
        published_meta = dict(meta) if not rebuild and isinstance(meta, dict) else dict(next_meta)
        if vector_dims is not None:
            published_meta["vectorDims"] = vector_dims
        updated_at = time.time_ns() // 1_000_000
        sources = []
        offset = 0
        for key, source_chunks in prepared.items():
            entry = snapshots[key]
            published_chunks = []
            recorded = (
                self.artifact_provenance.read(
                    workspace_dir=workspace.root, relative_path=entry.canonical_path,
                )
                if self.artifact_provenance is not None and entry.source == "memory"
                and entry.canonical_path is not None else None
            )
            classification = classify_memory_path(
                entry.canonical_path or "", entry.source,
                recorded_origin=recorded.origin_class if recorded is not None else None,
            )
            source_lines = entry.text.replace("\r\n", "\n").split("\n") if entry.source == "memory" else []
            metadata_by_span = {}
            line_provenance = entry.index_entry.line_provenance if entry.index_entry is not None else None
            for chunk in source_chunks:
                provenance = resolve_chunk_provenance(
                    source=entry.source, path_origin_class=classification["originClass"],
                    mtime_ms=entry.mtime, start_line=chunk.start_line, end_line=chunk.end_line,
                    line_provenance=line_provenance,
                )
                span = (chunk.entry_start_line or chunk.start_line, chunk.entry_end_line or chunk.end_line)
                if span not in metadata_by_span:
                    metadata_by_span[span] = extract_curated_entry_recall_metadata(
                        source_lines=source_lines[span[0] - 1:span[1]],
                        curated_root=classification["curatedRoot"],
                        project_scope_eligible=entry.source == "memory" and entry.path.upper() != "USER.MD",
                    )
                ref = chunk_refs[offset]
                published_chunks.append(PreparedChunk(
                    **ref, path=chunk.path, source=chunk.source, text=chunk.text,
                    embedding=tuple(embeddings[offset]), model=next_meta["model"],
                    updated_at=updated_at, retained=ref["id"] in retained_ids,
                    provenance=provenance, recall=metadata_by_span[span],
                ))
                offset += 1
            sources.append(PreparedSource(entry.path, entry.source, entry.hash,
                                          entry.mtime, entry.size, tuple(published_chunks),
                                          archive_session_id=entry.archive_session_id))
        self.publish_prepared_index(
            PreparedIndexRevision(tuple(sources), js_json_stringify(published_meta),
                                  workspace=workspace_root, replace_all=bool(rebuild),
                                  removed_sources=tuple(removed)),
            generation, owner_check=assert_owner_and_refresh_metadata, expected_fence_revision=expected_fence,
        )
        return len(snapshots)

    @staticmethod
    def _prepare_source_chunks(entry: IndexSourceSnapshot, tokens: int, overlap: int) -> list[MemoryChunk]:
        content = strip_memory_annotation_carriers(entry.text) if entry.source == "memory" else entry.text
        options = {"source": entry.source, "target_tokens": tokens, "overlap_tokens": overlap,
                   "per_entry": entry.source == "memory" and entry.path.replace("\\", "/")
                   in ("MEMORY.md", "USER.md")}
        if entry.hidden_lines:
            options["hidden_lines"] = entry.hidden_lines
        cutoff_index = -1
        if entry.source == "sessions" and entry.index_entry is not None:
            cutoff = entry.index_entry.reset_recall_cutoff
            cutoff_line = cutoff.get("cutoffLine") if cutoff.get("state") == "valid" else None
            if cutoff_line is not None:
                cutoff_index = next((index for index, line in enumerate(entry.index_entry.line_map)
                                     if line >= cutoff_line), -1)
        if cutoff_index <= 0:
            return [chunk for chunk in chunk_markdown(entry.path, content, **options)
                    if js_trim(chunk.text)]
        lines = content.split("\n")
        before = chunk_markdown(entry.path, "\n".join(lines[:cutoff_index]), **options)
        after = chunk_markdown(entry.path, "\n".join(lines[cutoff_index:]), **options)
        return [chunk for chunk in (
            *before, *(dataclasses.replace(chunk, start_line=chunk.start_line + cutoff_index,
                                          end_line=chunk.end_line + cutoff_index) for chunk in after),
        ) if js_trim(chunk.text)]

    def _read_source_snapshots(self, workspace: MemoryWorkspace, *,
                               selection: _IndexSourceSelection | None = None) -> dict[tuple[str, str], IndexSourceSnapshot]:
        if workspace.session_catalog is not None and workspace.origin_tombstones != self.origin_tombstones:
            # Direct reindex callers can share a workspace across stores.
            # Bind this discovery only, without changing the caller's filters.
            workspace = copy(workspace)
            workspace.origin_tombstones = self.origin_tombstones
        snapshots = {}
        options = {}
        if selection is not None:
            options.update(sources=selection.sources, paths=selection.paths)
        if self.config.index_extra_paths:
            if (Path(self.config.workspace_dir).resolve() != workspace.root
                    or normalize_session_agent_id(self.config.agent_id) != normalize_session_agent_id(workspace.agent_id)):
                raise ValueError("Extra index roots require their configured workspace and agent")
            options["index_extra_paths"] = self.config.index_extra_paths
        files = workspace.discover_indexable_files(**options)
        for file in files:
            entry = read_index_source(file)
            if entry is not None:
                if entry.source == "memory" and not entry.extra_index_source:
                    try:
                        canonical = file.abs_path.resolve(strict=True).relative_to(workspace.root).as_posix()
                    except (OSError, RuntimeError, ValueError):
                        canonical = None
                    entry = dataclasses.replace(entry, canonical_path=canonical)
                    if entry.path == "USER.md":
                        from memory_remains.curation import _hidden_profile_lines

                        hidden = _hidden_profile_lines(entry.text)
                        if hidden:
                            # Invalidate existing raw-profile rows on ordinary
                            # refresh. Keep the full digest for conflict checks,
                            # including edits made only to the hidden history.
                            entry = dataclasses.replace(
                                entry, hash=f"profile-v1:{entry.hash}", hidden_lines=hidden,
                            )
                key = (entry.source, entry.path)
                if key in snapshots:
                    raise ValueError("Duplicate memory index source")
                snapshots[key] = entry
        return snapshots

    def count_chunks(self) -> int:
        with self.connect() as db:
            row = db.execute("SELECT COUNT(*) FROM chunks").fetchone()
        return int(row[0])

    def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        min_score: float = 0.0,
        sources: set[str] | None = None,
        signal: CancellationSignal | None = None,
        active_project_keys: Sequence[str] | None = None,
        on_partial_results: Callable[[list[HybridResult] | None], None] | None = None,
        session_key: str | None = None,
        on_debug: Callable[[dict[str, Any]], None] | None = None,
        deadline_control: MemorySearchDeadlineControl | None = None,
    ) -> list[HybridResult]:
        """Search the index; ``signal`` aborts it at the next checkpoint.

        Incompatible indexes pause retrieval. A December format upgrade can
        still serve lexical rows with a matching corpus until rebuild finishes.
        Checkpoints mirror where OpenClaw's manager honours the tool's
        AbortSignal (``memory/manager.ts`` search, ``embedQueryWithRetry``):
        before and after the query embedding and between FTS probes; an abort
        also interrupts the open SQLite statement.

        Like ``manager-search-orchestration.ts`` one window of at least 200 candidates is
        ranked, then trimmed to ``max_results``: keyword hits (chunk text and file path, with
        exact-path tiers), vector hits, the hybrid merge with temporal decay and MMR, and the
        selection under ``min_score``.

        ``on_partial_results`` receives finalized memory-file keyword hits
        before query embedding; ``None`` invalidates an earlier snapshot.
        Session authority and managed-provider readiness belong to the host;
        their optional controls share the capable-backend call protocol.
        """
        if in_private_session() or (
            session_key and self.embeddings is not None
            and _is_private_session(self.config.agent_id, session_key, self.session_catalog, None)
        ):
            return []
        del on_debug, deadline_control
        normalized = js_trim(query)
        if not normalized:
            return []
        _checkpoint(signal)
        prepared_db = self._prepared_search_db()
        # Hold the same owner across index admission, partial callbacks and retries.
        query_owner = self._embedding_owner(self.embeddings) if self.flags.vector_search else None
        identity = self.index_identity(db=prepared_db)
        pending_format_upgrade = (self.flags.text_search and lexical_format_upgrade(identity))
        if identity["status"] != "valid" and not pending_format_upgrade:
            if prepared_db is not None:
                # No probes will use this generation. A partial-result callback
                # may synchronously repair the refused index in rollback mode.
                prepared_db.rollback()
            if on_partial_results is not None:
                on_partial_results(None)
            return []
        def publish_partial(results: list[HybridResult] | None) -> None:
            if on_partial_results is not None:
                # Match the requested manager window and keep a caller from
                # mutating metadata used by the later complete result.
                on_partial_results(None if results is None else [
                    dataclasses.replace(deepcopy(result), source_mtime=HYBRID_METADATA_MISSING)
                    for result in results[:max_results]
                ])

        window = (SEARCH_CANDIDATE_UNIVERSE if active_project_keys
                  else max(SEARCH_CANDIDATE_UNIVERSE, max_results))
        results = self._search_candidates(
            normalized,
            query_owner=query_owner,
            max_results=window,
            min_score=min_score,
            sources=sources,
            signal=signal,
            active_project_keys=active_project_keys,
            on_partial_results=publish_partial if on_partial_results is not None else None,
            pending_format_upgrade=pending_format_upgrade,
        )
        return [dataclasses.replace(result, source_mtime=HYBRID_METADATA_MISSING)
                for result in results[:max_results]]

    def search_memory_keywords(
        self, query: str, *, max_results: int = 5, min_score: float = 0.0,
        active_project_keys: Sequence[str] | None = None,
    ) -> list[HybridResult]:
        """Memory-file keyword hits without the query embedding.

        This explicit helper excludes sessions and refuses a stale index. Tool
        partials instead come from ``search``'s pre-embedding publisher; the
        deadline path must not start another FTS query after its budget expires.
        """
        normalized = js_trim(query)
        if (
            not normalized
            or not self.flags.text_search
        ):
            return []
        window = (SEARCH_CANDIDATE_UNIVERSE if active_project_keys
                  else max(SEARCH_CANDIDATE_UNIVERSE, max_results))
        candidates = min(200, max(1, window * HYBRID_CANDIDATE_MULTIPLIER))
        with self._search_connection(None) as db:
            if self.index_identity(db=db)["status"] != "valid":
                return []
            hits = self._search_keyword_with_fallback(
                db, normalized, candidates, self._search_source_filter(db, {"memory"}), None
            )
            hits = self.attach_recall_metadata(hits, db=db)
        return [dataclasses.replace(result, source_mtime=HYBRID_METADATA_MISSING)
                for result in self._finalize_keyword_only(
                    hits, min(window, max_results), min_score,
                    active_project_keys=active_project_keys,
                )[:max_results]]

    def read_recall_metadata(
        self, ids: Sequence[str], *, db: sqlite3.Connection | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Read current chunk-backed annotations; missing metadata never deletes a live hit."""
        if not ids:
            return {}
        if db is None:
            with self._search_connection(None) as connection:
                return self.read_recall_metadata(ids, db=connection)
        rows = db.execute(
            "SELECT c.id,r.importance,r.triggers,r.project_key,p.origin_class,p.session_kind,"
            "p.observed_at,p.supersedes_key FROM chunks c "
            f"LEFT JOIN {CHUNK_RECALL_TABLE} r ON r.chunk_id=c.id "
            f"LEFT JOIN {CHUNK_PROVENANCE_TABLE} p ON p.chunk_id=c.id "
            f"WHERE c.id IN ({','.join('?' for _ in ids)})", tuple(ids),
        )
        result: dict[str, dict[str, Any]] = {}
        for chunk_id, importance, triggers, project_key, origin, kind, observed, supersedes in rows:
            metadata = {"id": chunk_id, "importance": importance,
                        "triggers": triggers, "project_key": project_key}
            if (origin in {"owner", "agent", "untrusted", "system"}
                    and kind in {"interactive", "cron", "heartbeat", "subagent", "unknown"}
                    and isinstance(observed, (int, float)) and not isinstance(observed, bool)):
                provenance = {"originClass": origin, "sessionKind": kind, "observedAt": observed}
                if isinstance(supersedes, str) and js_trim(supersedes):
                    provenance["supersedesKey"] = supersedes
                metadata["provenance"] = provenance
            result[chunk_id] = metadata
        return result

    def attach_recall_metadata(
        self, candidates: Sequence[_RecallCandidate], *, db: sqlite3.Connection | None = None,
        include_memory_mtimes: bool = True, signal: CancellationSignal | None = None,
    ) -> list[_RecallCandidate]:
        """Enrich candidates in a supplied snapshot, or through a fresh reader."""
        if not candidates:
            return []
        if db is None:
            with self._search_connection(signal) as connection:
                return self.attach_recall_metadata(
                    candidates, db=connection, include_memory_mtimes=include_memory_mtimes,
                    signal=signal,
                )
        _checkpoint(signal)
        metadata = self.read_recall_metadata([candidate.id for candidate in candidates], db=db)
        live = [candidate for candidate in candidates if candidate.id in metadata]
        mtimes: dict[tuple[str, str], Any] = {}
        for source in ("memory", "sessions"):
            if source == "memory" and not include_memory_mtimes:
                continue
            paths = list(dict.fromkeys(candidate.path for candidate in live
                                       if candidate.source == source))
            if paths:
                mtimes.update(((source, path), mtime) for path, mtime in db.execute(
                    f"SELECT path,mtime FROM {INDEX_SOURCES_TABLE} WHERE source=? AND path IN "
                    f"({','.join('?' for _ in paths)})", (source, *paths),
                ))
        result = []
        for candidate in live:
            row = metadata[candidate.id]
            changes = {"source_mtime": mtimes.get((candidate.source, candidate.path),
                                                  HYBRID_METADATA_MISSING)}
            importance = row["importance"]
            if isinstance(importance, (int, float)) and not isinstance(importance, bool):
                changes["importance"] = importance
            for snake in ("triggers", "project_key"):
                value = row[snake]
                if isinstance(value, str) and js_trim(value):
                    changes[snake] = js_trim(value)
            if "provenance" in row:
                changes["provenance"] = row["provenance"]
            result.append(dataclasses.replace(candidate, **changes))
        _checkpoint(signal)
        return result

    @staticmethod
    def _source_mtimes(
        source: str, candidates: Sequence[Any],
    ) -> dict[str, float | None] | None:
        entries = [candidate for candidate in candidates if candidate.source == source]
        return ({candidate.path: (None if candidate.source_mtime is HYBRID_METADATA_MISSING
                                  else candidate.source_mtime) for candidate in entries}
                if entries else None)

    def search_vector_candidates(
        self,
        query_vec: Sequence[float],
        *,
        limit: int,
        candidate_ids: Sequence[str] | None = None,
        provider_model: str | None = None,
        provider_model_aliases: Sequence[str] | None = None,
        sources: set[str] | None = None,
        snippet_max_chars: int = SNIPPET_MAX_CHARS,
        signal: CancellationSignal | None = None,
        db: sqlite3.Connection | None = None,
    ) -> list[HybridVectorResult]:
        """Return bounded CPU vector candidates before hybrid ranking.

        This is the ``searchVector`` fallback / ``searchChunksByEmbedding`` owner:
        filter actual per-chunk models and sources, scan by signed SQLite rowid,
        keep finite top-K scores and hydrate contenders before yielding. Equal
        scores retain rowid order. The ordinary search calls this same path under
        its identity gate and generation-wide read transaction; it additionally
        skips all-zero query vectors before calling the candidate owner.

        Without ``db``, this method owns a read transaction. A supplied connection
        retains its caller's existing transaction and lifetime, allowing lower
        level callers to choose their own snapshot ownership.
        """
        if not query_vec or limit <= 0 or (candidate_ids is not None and not candidate_ids):
            return []
        _checkpoint(signal)
        if provider_model is None:
            identities = self._provider_identities()
            provider_model = identities[0]["model"]
            if provider_model_aliases is None:
                provider_model_aliases = [identity["model"] for identity in identities[1:]]
        aliases = provider_model_aliases or ()
        models = list(dict.fromkeys([provider_model, *(alias for alias in aliases if alias)]))

        dimensions = getattr(self.embeddings, "output_dimensions", None) if self.flags.vector_search else None
        if dimensions is not None and len(query_vec) != dimensions:
            return []

        def score_embedding(raw: str | bytes) -> float:
            vector = decode_memory_embedding(raw)
            if dimensions is not None and len(vector) != dimensions:
                return math.nan
            return cosine_similarity(query_vec, vector)

        try:
            if db is not None:
                return self._search_vector_candidates(
                    db, score_embedding, limit, models, self._search_source_filter(db, sources),
                    snippet_max_chars, signal, candidate_ids,
                )
            with self._search_connection(signal) as connection:
                return self._search_vector_candidates(
                    connection, score_embedding, limit, models, self._search_source_filter(connection, sources),
                    snippet_max_chars, signal, candidate_ids,
                )
        except sqlite3.OperationalError:
            # A signal may interrupt SQLite before the next bounded-scan checkpoint.
            _checkpoint(signal)
            raise

    @staticmethod
    def _search_vector_candidates(
        db: sqlite3.Connection,
        score_embedding: Callable[[str | bytes], float],
        limit: int,
        models: list[str],
        source_filter: _SourceFilter,
        snippet_max_chars: int,
        signal: CancellationSignal | None,
        candidate_ids: Sequence[str] | None = None,
    ) -> list[HybridVectorResult]:
        model_filter = (
            "d.model = ?" if len(models) == 1
            else f"d.model IN ({', '.join('?' for _ in models)})"
        )
        scan = (
            "SELECT c.rowid, c.embedding FROM chunks c "
            f"JOIN {CHUNK_DETAILS_TABLE} d ON d.chunk_id=c.id WHERE {model_filter}"
        )
        if candidate_ids is not None:
            scan += f" AND c.id IN ({', '.join('?' for _ in candidate_ids)})"
        tail = source_filter.and_sql + " ORDER BY c.rowid ASC LIMIT ?"
        bounded_snippet = (
            type(snippet_max_chars) is int and 0 < snippet_max_chars <= 2 ** 53 - 1
        )
        projection = (
            "COALESCE(substr(CAST(c.text AS BLOB), 1, ?), CAST(c.text AS BLOB))"
            if bounded_snippet else "c.text"
        )
        payload_sql = (
            "SELECT c.id, c.path, c.start_line, c.end_line, c.source, "
            f"{projection} FROM chunks c WHERE c.rowid = ?"
        )
        text_encoding = db.execute("PRAGMA encoding").fetchone()[0].lower()
        top: list[HybridVectorResult] = []
        last_rowid: int | None = None
        while True:
            statement = scan + (" AND c.rowid > ?" if last_rowid is not None else "") + tail
            parameters = (
                *models, *(candidate_ids or ()),
                *((last_rowid,) if last_rowid is not None else ()),
                *source_filter.params, VECTOR_FALLBACK_BATCH_SIZE,
            )
            batch_size = 0
            with _vector_batch_snapshot(db), closing(db.execute(statement, parameters)) as cursor:
                # Keep SQLite's statement snapshot open while hydrating scored
                # contenders. Closing it first could join an old vector score
                # to a payload replaced by another connection in this batch.
                for rowid, embedding in cursor:
                    batch_size += 1
                    last_rowid = rowid
                    score = score_embedding(embedding)
                    if not math.isfinite(score) or (
                        len(top) >= limit and score <= top[-1].vector_score
                    ):
                        continue
                    payload_parameters = (
                        *((snippet_max_chars * 4,) if bounded_snippet else ()), rowid,
                    )
                    payload = db.execute(payload_sql, payload_parameters).fetchone()
                    snippet = payload[5]
                    if isinstance(snippet, bytes):
                        snippet = snippet.decode(text_encoding, errors="replace")
                    result = HybridVectorResult(
                        id=payload[0], path=payload[1], start_line=payload[2], end_line=payload[3],
                        source=payload[4], snippet=truncate_utf16_safe(snippet, snippet_max_chars),
                        vector_score=score,
                    )
                    if len(top) < limit:
                        top.append(result)
                        if len(top) == limit:
                            top.sort(key=lambda item: -item.vector_score)
                    else:
                        top[-1] = result
                        top.sort(key=lambda item: -item.vector_score)
            if batch_size < VECTOR_FALLBACK_BATCH_SIZE:
                break
            # No SQLite iterator is held over the cooperative yield. Native uses
            # setImmediate; synchronous Python yields to its cancellation owner.
            time.sleep(0)
            _checkpoint(signal)
        top.sort(key=lambda item: -item.vector_score)
        return top

    def _search_candidates(
        self,
        query: str,
        *,
        query_owner: _EmbeddingOwner | None,
        max_results: int,
        min_score: float,
        sources: set[str] | None,
        signal: CancellationSignal | None,
        active_project_keys: Sequence[str] | None = None,
        on_partial_results: Callable[[list[HybridResult] | None], None] | None = None,
        pending_format_upgrade: bool = False,
    ) -> list[HybridResult]:
        candidates = min(200, max(1, max_results * HYBRID_CANDIDATE_MULTIPLIER))
        keyword: list[KeywordHit] = []
        if pending_format_upgrade:
            query_owner = None
        query_embedding: list[float] = []
        provider_identity = query_owner.identities if query_owner is not None else []
        query_dimensions = query_owner.dimensions if query_owner is not None else None

        prepared_keyword: list[KeywordHit] | None = None
        prepared_revision: int | None = None
        prepared_helpers: ActiveMemoryRecallSources | None = None
        if query_owner is not None and self.flags.text_search and on_partial_results is not None:
            # Publish actual FTS work before embedding can block. Release the
            # transaction while waiting so an uncooperative provider cannot
            # retain a read lock after the caller's deadline has elapsed.
            with self._search_connection(signal) as db:
                if self._embedding_owner_changed(query_owner) or self.index_identity(db=db)["status"] != "valid":
                    on_partial_results(None)
                    return []
                self._on_search_snapshot(db)
                prepared_revision = self.index_revision(db=db)
                source_filter = self._search_source_filter(db, sources)
                prepared_helpers = source_filter.recall_sources
                prepared_keyword = self._search_keyword_with_fallback(
                    db, query, candidates, source_filter, signal,
                )
                prepared_keyword = self.attach_recall_metadata(
                    prepared_keyword, db=db, signal=signal,
                )
                memory_hits = [hit for hit in prepared_keyword if hit.source == "memory"]
                partial = self._finalize_keyword_only(
                    memory_hits, max_results, min_score, active_project_keys=active_project_keys,
                ) if memory_hits else []
            _checkpoint(signal)
            if partial:
                on_partial_results(partial)
        if query_owner is not None:
            query_provider = query_owner.adapter
            if query_provider is None:
                return []
            try:
                query_prefix = embedding_input_prefixes(self.config, query_provider.model).query
                query_embedding = run_memory_embedding_retry_loop(
                    lambda: self._dispatch_embedding(
                        query_owner, lambda: query_provider.embed_query(query_prefix + query), signal=signal,
                    ),
                    profile="query", signal=signal,
                )
                _checkpoint(signal)
            except _EmbeddingOwnerChanged:
                if on_partial_results is not None:
                    on_partial_results(None)
                return []
            except BaseException:
                if on_partial_results is not None and not (signal is not None and signal.aborted):
                    on_partial_results(None)
                raise
            if (self._embedding_owner_changed(query_owner)
                    or (query_dimensions is not None and len(query_embedding) != query_dimensions)):
                if on_partial_results is not None:
                    on_partial_results(None)
                return []
        prepared_db = self._prepared_search_db()
        with (nullcontext(prepared_db) if prepared_db is not None else self._search_connection(signal)) as db:
            if query_owner is not None and self._embedding_owner_changed(query_owner):
                if on_partial_results is not None:
                    on_partial_results(None)
                return []
            identity = self.index_identity(db=db)
            if identity["status"] != "valid" and not (
                pending_format_upgrade and lexical_format_upgrade(identity)
                and db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='chunks_fts'").fetchone()
            ):
                if on_partial_results is not None:
                    on_partial_results(None)
                return []
            self._on_search_snapshot(db)
            # Ownership may change while the query provider runs, independently
            # of the index generation. Discard stale keyword candidates too.
            source_filter = self._search_source_filter(db, sources)
            same_generation = (prepared_revision is not None
                               and prepared_helpers == source_filter.recall_sources
                               and self.index_revision(db=db) == prepared_revision)
            if same_generation and source_filter.memory_admitted is not None:
                same_generation = all(
                    source_filter.memory_admitted(hit.path)
                    for hit in prepared_keyword or () if hit.source == "memory"
                )
            if (prepared_revision is not None and not same_generation
                    and on_partial_results is not None):
                on_partial_results(None)
            if db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is None:
                return []
            if self.flags.text_search:
                if same_generation and prepared_keyword is not None:
                    keyword = prepared_keyword
                else:
                    keyword = self._search_keyword_with_fallback(
                        db, query, candidates, source_filter, signal
                    )
                    # WAL permits live enrichment while retrieval stays pinned.
                    # In rollback mode a committing writer can block new readers
                    # while waiting for this one, so reuse its snapshot there.
                    metadata_db = None if db.execute("PRAGMA journal_mode").fetchone()[0] == "wal" else db
                    keyword = self.attach_recall_metadata(keyword, db=metadata_db, signal=signal)
            vector: list[HybridVectorResult] = []
            vector_candidates: list[HybridVectorResult] = []
            has_vector = bool(provider_identity) and any(value != 0 for value in query_embedding)
            if has_vector:
                models = list(dict.fromkeys(identity["model"] for identity in provider_identity))
                vector_candidates = self._search_vector_candidates(
                    db, sqlite_vec_scorer(query_embedding, strict_dimensions=query_dimensions is not None),
                    candidates, models, source_filter, SNIPPET_MAX_CHARS, signal,
                )
                vector = vector_candidates
                if keyword:
                    scored_ids = {hit.id for hit in vector_candidates}
                    missing_ids = [hit.id for hit in keyword if hit.id not in scored_ids]
                    if missing_ids:
                        vector = [*vector, *self.search_vector_candidates(
                            query_embedding, limit=len(missing_ids), candidate_ids=missing_ids,
                            sources=sources, signal=signal, db=db,
                        )]
                match_exact_path = prepare_exact_path_matcher(query)
                vector = [dataclasses.replace(item, exact_path_specificity=match_exact_path(item.path))
                          for item in vector]
                vector = self.attach_recall_metadata(vector, db=db, signal=signal)
        _checkpoint(signal)
        if provider_identity and not has_vector and is_valid_memory_embedding(query_embedding):
            # Query text and adapter identifiers can contain private values.
            logging.getLogger(__name__).warning(
                "Memory search query embedding is all zeros. Vector recall skipped. "
                "Check the embedding service and retry."
            )

        if query_owner is None:
            return self._finalize_keyword_only(
                keyword, max_results, min_score, active_project_keys=active_project_keys,
            )

        decay = TemporalDecayConfig(
            enabled=self.flags.temporal_decay,
            half_life_days=self.config.temporal_decay_half_life_days,
            extra_paths=self.config.index_extra_paths,
        )
        workspace_dir = str(Path(self.config.workspace_dir).resolve())
        session_mtimes = self._source_mtimes("sessions", [*keyword, *vector])
        memory_mtimes = self._source_mtimes("memory", [*keyword, *vector])
        if not self.flags.text_search:
            # Apply the relevance threshold before recency changes the displayed score.
            hits = [
                HybridResult(
                    path=item.path,
                    start_line=item.start_line,
                    end_line=item.end_line,
                    score=item.vector_score,
                    vector_score=item.vector_score,
                    text_score=0.0,
                    snippet=item.snippet,
                    source=item.source,
                    importance=item.importance,
                    triggers=item.triggers,
                    project_key=item.project_key,
                    provenance=item.provenance,
                    source_mtime=item.source_mtime,
                    _vector_id=item.id,
                    _retrieval_mode="vector",
                )
                for item in vector
            ]
            ranked = apply_project_ranking(
                apply_importance_multiplier(hits),
                list(active_project_keys) if active_project_keys is not None else None,
            )
            decayed = apply_temporal_decay_to_hybrid_results(
                [item for item in ranked if item.score >= min_score],
                temporal_decay=decay,
                workspace_dir=workspace_dir,
                session_source_mtimes=session_mtimes,
                memory_source_mtimes=memory_mtimes,
            )
            return sorted(
                decayed,
                key=lambda item: (
                    -item.score,
                    locale_sort_key(item.path),
                    item.start_line,
                    item.end_line,
                ),
            )[:max_results]

        merged = merge_hybrid_results(
            vector=vector,
            keyword=[
                HybridKeywordResult(
                    id=hit.id,
                    path=hit.path,
                    start_line=hit.start_line,
                    end_line=hit.end_line,
                    source=hit.source,
                    snippet=hit.snippet,
                    text_score=hit.text_score,
                    has_body_match=hit.has_body_match,
                    ranking_score=hit.score,
                    path_score=hit.path_score,
                    exact_path_specificity=hit.exact_path_specificity,
                    importance=hit.importance,
                    triggers=hit.triggers,
                    project_key=hit.project_key,
                    provenance=hit.provenance,
                )
                for hit in keyword
            ],
            vector_weight=self.config.vector_weight,
            text_weight=self.config.text_weight,
            workspace_dir=workspace_dir,
            temporal_decay=decay,
            mmr_enabled=self.flags.mmr,
            mmr_lambda=self.config.mmr_lambda,
            session_source_mtimes=session_mtimes,
            memory_source_mtimes=memory_mtimes,
            active_project_keys=list(active_project_keys) if active_project_keys is not None else None,
        )
        return select_hybrid_search_results(
            merged=merged, keyword=keyword, max_results=max_results, min_score=min_score,
            vector_candidates=vector_candidates)

    def _finalize_keyword_only(
        self, hits: list[KeywordHit], max_results: int, min_score: float, *,
        active_project_keys: Sequence[str] | None = None, now_ms: int | None = None,
    ) -> list[HybridResult]:
        """Apply the keyword relevance threshold before recency adjusts the ranking."""
        applies_decay = self.flags.temporal_decay
        inputs = hits
        if applies_decay:
            inputs = [
                dataclasses.replace(
                    hit,
                    score=score_exact_path_tie_for_temporal_decay(
                        hit.score if hit.has_body_match else 0.0
                    ),
                )
                if hit.exact_path_specificity > 0
                else hit
                for hit in hits
            ]
        projects = list(active_project_keys) if active_project_keys else None
        active = set(projects) if projects else None
        weighted = apply_project_ranking(apply_importance_multiplier(inputs), projects)

        def public_score(hit: KeywordHit) -> float:
            # Exact paths use their adjusted body score only to rank within a tier.
            if hit.exact_path_specificity > 0:
                return _project_score_multiplier(hit.project_key, active)
            return hit.score

        strict = [hit for hit in weighted if public_score(hit) >= min_score]
        eligible = strict or [hit for hit in weighted if hit.score >= 0]
        decayed = apply_temporal_decay_to_hybrid_results(
            eligible,
            temporal_decay=TemporalDecayConfig(
                enabled=applies_decay,
                half_life_days=self.config.temporal_decay_half_life_days,
                extra_paths=self.config.index_extra_paths,
            ),
            workspace_dir=str(Path(self.config.workspace_dir).resolve()),
            session_source_mtimes=self._source_mtimes("sessions", hits),
            memory_source_mtimes=self._source_mtimes("memory", hits),
            now_ms=now_ms,
        )
        ranked = sorted(
            decayed, key=lambda hit: keyword_hit_sort_key(hit, prefer_exact_body=not applies_decay)
        )
        return [
            HybridResult(
                path=hit.path,
                start_line=hit.start_line,
                end_line=hit.end_line,
                score=public_score(hit),
                vector_score=0.0,
                text_score=hit.text_score,
                snippet=hit.snippet,
                source=hit.source,
                importance=hit.importance,
                triggers=hit.triggers,
                project_key=hit.project_key,
                provenance=hit.provenance,
                source_mtime=hit.source_mtime,
                _retrieval_mode="keyword",
            )
            for hit in ranked[:max_results]
        ]

    def _search_keyword_with_fallback(
        self,
        db: sqlite3.Connection,
        query: str,
        limit: int,
        source_filter: _SourceFilter,
        signal: CancellationSignal | None,
    ) -> list[KeywordHit]:
        """Try both precise surfaces before widening a genuinely empty search."""
        if not self.flags.text_search or limit <= 0:
            return []

        def probe(surface: str, search: Callable[[], list[KeywordHit]]) -> list[KeywordHit] | None:
            _checkpoint(signal)
            try:
                return search()
            except sqlite3.OperationalError as error:
                _checkpoint(signal)
                if not _keyword_expression_error(error):
                    raise
                # The exception text may contain a user-supplied query.
                logging.getLogger(__name__).warning("Memory %s keyword query failed", surface)
                return None

        def body_search(match_any: bool = False) -> list[KeywordHit]:
            return self._query_body_hits(db, query, limit, source_filter, query, match_any=match_any, signal=signal)

        body = probe("body", body_search)
        paths = probe("path", lambda: self._query_path_hits(db, query, query, limit, source_filter, signal=signal))
        # A failed surface is distinct from a successful empty probe. A filename
        # hit preserves AND precision too. Only the body query can expand.
        if body == [] and paths == []:
            body = probe("body", lambda: body_search(match_any=True))
        _checkpoint(signal)
        return limit_keyword_search_hits(merge_keyword_search_hits([body or [], paths or []], query), limit)

    def _query_body_hits(
        self,
        db: sqlite3.Connection,
        query: str,
        limit: int,
        source_filter: _SourceFilter,
        ranking_query: str,
        *,
        match_any: bool = False,
        signal: CancellationSignal | None = None,
    ) -> list[KeywordHit]:
        if limit <= 0:
            return []
        fts_query = build_fallback_fts_query(query) if match_any else build_fts_query(query)
        if not fts_query:
            return []
        matchers = prepare_query_matchers(ranking_query)

        def load(predicate: str, params: Sequence[str], *, ranked: bool) -> list[KeywordHit]:
            # FTS5 delivers matches in rank order. CROSS JOIN keeps each chunk
            # lookup inside that loop even if ANALYZE saw only one chunk. Filter
            # before LIMIT so an orphan or withheld session never consumes a slot.
            rank = "chunks_fts.rank" if ranked else "NULL"
            sql = (
                f"SELECT c.id, c.path, c.start_line, c.end_line, c.source, c.text, {rank} AS rank "
                "FROM chunks_fts CROSS JOIN chunks c INDEXED BY sqlite_autoindex_chunks_1 "
                "ON c.id = chunks_fts.id "
                f"WHERE {predicate}" + source_filter.and_sql
                + (" ORDER BY rank" if ranked else "") + " LIMIT +?"
            )
            hits: list[KeywordHit] = []
            for row in _execute_chunk_lookup(db, sql, (*params, *source_filter.params, limit)):
                text_score = bm25_rank_to_score(float(row[6])) if row[6] is not None else 0.0
                hits.append(KeywordHit(
                    id=row[0], path=row[1], start_line=row[2], end_line=row[3], source=row[4],
                    snippet=truncate_utf16_safe(row[5], SNIPPET_MAX_CHARS),
                    score=score_fallback_keyword_result(
                        query_matchers=matchers, path=row[1], text=row[5], fts_score=text_score,
                    ),
                    text_score=text_score,
                ))
            return hits

        try:
            # Ignore persistent custom rank settings without changing the index.
            return load(
                "chunks_fts MATCH ? AND chunks_fts.rank MATCH 'bm25()'", [fts_query], ranked=True,
            )
        except sqlite3.OperationalError as error:
            _checkpoint(signal)
            if not _keyword_expression_error(error):
                raise
        logging.getLogger(__name__).warning("Memory body MATCH failed, retrying with literal terms")
        terms = keyword_query_terms(query, match_any=match_any)
        db.create_function("memory_normalized_contains", 2, prepare_literal_contains(terms), deterministic=True)
        joiner = " OR " if match_any else " AND "
        predicate = joiner.join("memory_normalized_contains(chunks_fts.text, ?) = 1" for _ in terms)
        return load(f"({predicate})", terms, ranked=False)

    def search_path_candidates(
        self,
        query: str,
        *,
        limit: int,
        exact_path_query: str | None = None,
        exact_path_limit: int | None = None,
        sources: set[str] | None = None,
        snippet_max_chars: int = SNIPPET_MAX_CHARS,
        db: sqlite3.Connection | None = None,
    ) -> list[KeywordHit]:
        """Return actual path candidates before body/hybrid merging.

        ``None`` leaves the exact-path budget implicit: ``limit`` bounds the
        entire result. An explicit budget reserves additional exact-path
        headroom. Ordinary search uses the same owner with an explicit budget
        of 200, inside its existing identity gate and generation transaction.
        A provided connection retains its caller's lifetime and transaction.
        """
        if limit <= 0:
            return []
        exact_query = query if exact_path_query is None else exact_path_query
        if db is not None:
            return self._query_path_hits(
                db, query, exact_query, limit, self._search_source_filter(db, sources),
                exact_path_limit=exact_path_limit, snippet_max_chars=snippet_max_chars,
            )
        with self._search_connection(None) as connection:
            return self._query_path_hits(
                connection, query, exact_query, limit, self._search_source_filter(connection, sources),
                exact_path_limit=exact_path_limit, snippet_max_chars=snippet_max_chars,
            )

    def _query_path_hits(
        self,
        db: sqlite3.Connection,
        query: str,
        exact_path_query: str,
        limit: int,
        source_filter: _SourceFilter,
        *,
        exact_path_limit: int | None = EXACT_PATH_CANDIDATE_LIMIT,
        snippet_max_chars: int = SNIPPET_MAX_CHARS,
        signal: CancellationSignal | None = None,
    ) -> list[KeywordHit]:
        """``searchPathKeyword`` with bounded, live paths and coherent first chunks."""
        if limit <= 0:
            return []
        exact_path_query = query
        match_exact_path = prepare_exact_path_matcher(exact_path_query)
        db.create_function(
            "memory_exact_path_specificity", 1,
            lambda value: match_exact_path(value) if isinstance(value, str) else 0,
            deterministic=True,
        )
        plans = _path_plans(query)
        contains = prepare_literal_contains([term for _, terms, _ in plans for term in terms])
        db.create_function("memory_normalized_contains", 2, contains, deterministic=True)
        explicit_headroom = exact_path_limit is not None
        exact_limit = max(0, math.floor(limit if exact_path_limit is None else exact_path_limit))
        patterns = build_exact_path_candidate_patterns(exact_path_query)
        match_query, initial_terms, _ = plans[0] if plans else (None, [], query)
        path_filter = source_filter.and_sql.replace("c.", "paths_fts.")
        bounded_snippet = type(snippet_max_chars) is int and 0 < snippet_max_chars <= 2**53 - 1
        projection = (
            "COALESCE(substr(CAST(c.text AS BLOB), 1, ?), CAST(c.text AS BLOB))"
            if bounded_snippet else "c.text"
        )
        snippet_params = [snippet_max_chars * 4] if bounded_snippet else []
        encoding = db.execute("PRAGMA encoding").fetchone()[0].lower()

        def snippet(value: str | bytes) -> str:
            if isinstance(value, bytes):
                value = value.decode(encoding, errors="replace")
            return truncate_utf16_safe(value, snippet_max_chars)

        def terms_clause(terms: list[str]) -> str:
            return "".join(" AND memory_normalized_contains(paths_fts.path, ?) = 1" for _ in terms)

        # Retain live logical sources before LIMIT. The first-chunk projection
        # belongs to the same SQLite statement snapshot as path admission.
        # Drive the join from retained paths so stale statistics cannot repeat
        # the first-chunk sort for every row in the chunks table.
        first_chunk_join = (
            " CROSS JOIN chunks c INDEXED BY sqlite_autoindex_chunks_1 "
            "ON c.id = (SELECT candidate.id FROM chunks candidate "
            "WHERE candidate.path = retained.path AND candidate.source = retained.source "
            "ORDER BY candidate.start_line, candidate.end_line, candidate.id LIMIT 1)"
        )
        live_clause = (
            " AND EXISTS (SELECT 1 FROM chunks live WHERE live.path = paths_fts.path "
            "AND live.source = paths_fts.source)"
        )

        def exact_rows(use_lexical: bool):
            if use_lexical:
                candidates = (
                    "candidates AS MATERIALIZED (SELECT paths_fts.path, paths_fts.source "
                    "FROM paths_fts WHERE "
                    + ("paths_fts MATCH ?" if match_query else "1=1")
                    + terms_clause(initial_terms) + path_filter + "), "
                    "pattern_candidates AS MATERIALIZED (SELECT path, source FROM candidates WHERE ("
                    + " OR ".join("path LIKE ? ESCAPE '\\'" for _ in patterns) + "))"
                )
                params = [*([match_query] if match_query else []), *initial_terms,
                          *source_filter.params, *patterns]
            else:
                candidates = (
                    "pattern_candidates AS MATERIALIZED (SELECT paths_fts.path, paths_fts.source "
                    "FROM paths_fts WHERE ("
                    + " OR ".join("paths_fts.path LIKE ? ESCAPE '\\'" for _ in patterns)
                    + ")" + path_filter + ")"
                )
                params = [*patterns, *source_filter.params]
            sql = (
                "WITH " + candidates + ", scored_paths AS MATERIALIZED ("
                "SELECT path, source, memory_exact_path_specificity(path) AS specificity "
                "FROM pattern_candidates), retained AS MATERIALIZED ("
                "SELECT path, source, specificity FROM scored_paths WHERE specificity > 0 "
                "AND EXISTS (SELECT 1 FROM chunks live WHERE live.path = scored_paths.path "
                "AND live.source = scored_paths.source) "
                "ORDER BY specificity DESC, path ASC, source ASC LIMIT ?) "
                "SELECT c.id, retained.path, retained.source, c.start_line, c.end_line, "
                + projection + ", retained.specificity FROM retained" + first_chunk_join
                + " ORDER BY retained.specificity DESC, retained.path ASC, retained.source ASC"
            )
            return _execute_chunk_lookup(db, sql, [*params, exact_limit, *snippet_params]).fetchall()

        by_id: dict[str, KeywordHit] = {}
        if patterns and exact_limit > 0:
            lexical = exact_path_query.isascii() and (match_query is not None or bool(initial_terms))
            try:
                rows = exact_rows(lexical)
            except sqlite3.OperationalError as error:
                _checkpoint(signal)
                if not lexical or not _keyword_expression_error(error):
                    raise
                rows = exact_rows(False)
            for identifier, path, source, first, last, text, specificity in rows:
                by_id[identifier] = KeywordHit(
                    id=identifier, path=path, start_line=first, end_line=last, source=source,
                    snippet=snippet(text), score=0.0, text_score=0.0, path_score=0.0,
                    exact_path_specificity=specificity, has_body_match=False,
                )
        if not any(match is not None or terms for match, terms, _ in plans):
            return list(by_id.values())

        def lexical_rows(match: str | None, terms: list[str], partition: str, result_limit: int):
            sql = (
                "WITH retained AS MATERIALIZED (SELECT paths_fts.path, paths_fts.source, "
                + ("bm25(paths_fts)" if match else "0") + " AS rank FROM paths_fts WHERE "
                + ("paths_fts MATCH ?" if match else "1=1") + terms_clause(terms)
                + path_filter + " AND memory_exact_path_specificity(paths_fts.path) "
                + (">" if partition == "exact" else "=") + " 0" + live_clause
                + " ORDER BY rank ASC, paths_fts.path ASC, paths_fts.source ASC LIMIT ?) "
                "SELECT c.id, retained.path, retained.source, c.start_line, c.end_line, "
                + projection + ", retained.rank FROM retained" + first_chunk_join
                + " ORDER BY retained.rank ASC, retained.path ASC, retained.source ASC"
            )
            params = [*([match] if match else []), *terms, *source_filter.params,
                      result_limit, *snippet_params]
            return _execute_chunk_lookup(db, sql, params).fetchall()

        def load_partitions(match: str | None, terms: list[str]):
            return [
                *(lexical_rows(match, terms, "exact", exact_limit) if exact_limit > 0 else []),
                *lexical_rows(match, terms, "non-exact", limit),
            ]

        lexical_by_id: dict[str, KeywordHit] = {}
        for match, terms, plan_query in plans:
            if match is None and not terms:
                continue
            used_match = match is not None
            try:
                rows = load_partitions(match, terms)
            except sqlite3.OperationalError as error:
                _checkpoint(signal)
                if match is None or not _keyword_expression_error(error):
                    raise
                fallback = list(dict.fromkeys([*_path_tokens(plan_query), *terms]))
                rows = load_partitions(None, fallback)
                used_match = False
            for identifier, path, source, first, last, text, rank in rows:
                path_score = bm25_rank_to_score(float(rank)) if used_match else 1.0
                existing = lexical_by_id.get(identifier)
                if existing is None:
                    lexical_by_id[identifier] = KeywordHit(
                        id=identifier, path=path, start_line=first, end_line=last, source=source,
                        snippet=snippet(text), score=path_score, text_score=0.0,
                        path_score=path_score, exact_path_specificity=match_exact_path(path),
                        has_body_match=False,
                    )
                else:
                    existing.path_score = max(existing.path_score, path_score)
                    existing.score = max(existing.score, path_score)
                    existing.exact_path_specificity = max(
                        existing.exact_path_specificity, match_exact_path(path)
                    )
        non_exact_count = 0
        for entry in sorted(lexical_by_id.values(), key=_path_hit_sort_key):
            if entry.exact_path_specificity > 0:
                exact = by_id.get(entry.id)
                if exact is not None:
                    exact.path_score = max(exact.path_score, entry.path_score)
                    exact.score = max(exact.score, entry.score)
                    exact.exact_path_specificity = max(
                        exact.exact_path_specificity, entry.exact_path_specificity
                    )
            elif non_exact_count < limit:
                by_id[entry.id] = entry
                non_exact_count += 1
        result_limit = exact_limit + limit if explicit_headroom else limit
        return sorted(by_id.values(), key=_path_hit_sort_key)[:result_limit]


def _path_hit_sort_key(hit: KeywordHit):
    # comparePathKeywordSearchResults
    return (
        -hit.exact_path_specificity,
        -hit.path_score if hit.exact_path_specificity == 0 else 0,
        locale_sort_key(hit.path),
        hit.start_line,
        locale_sort_key(hit.id),
    )


def _execute_chunk_lookup(
    db: sqlite3.Connection, sql: str, params: Sequence[Any],
) -> sqlite3.Cursor:
    """Prefer the SDK primary key, allowing an equivalent existing unique index."""
    try:
        return db.execute(sql, params)
    except sqlite3.OperationalError as error:
        # A table with an explicit unique id index can support the same reads
        # without SQLite's implicit primary-key index. Retry only this prepare
        # error. Never create an index or relax source filters during a read.
        if (getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_ERROR
                or str(error) != "no such index: sqlite_autoindex_chunks_1"):
            raise
        return db.execute(sql.replace(" INDEXED BY sqlite_autoindex_chunks_1", ""), params)


def _keyword_expression_error(error: sqlite3.OperationalError) -> bool:
    """Only query-local FTS or literal predicate failures permit a second probe."""
    if getattr(error, "sqlite_errorcode", sqlite3.SQLITE_ERROR) != sqlite3.SQLITE_ERROR:
        return False
    # SQLite reports the connection's configured limit. Require the native
    # code and full diagnostic before discarding a failed literal path probe.
    if re.fullmatch(r"Expression tree is too large \(maximum depth [0-9]+\)", str(error)):
        return getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_ERROR
    return str(error).lower().startswith((
        "fts5:", "fts5 match failed", "malformed match expression", "unterminated string",
        "unable to use function match", "unable to use function bm25",
        "no such function: memory_normalized_contains", "no such function: memory_exact_path_specificity",
    ))


def _path_tokens(value: str) -> list[str]:
    """Literal path terms: Unicode letters, marks and numbers, plus underscore."""
    tokens: list[str] = []
    current: list[str] = []
    for character in value:
        # ICU categories 1..11 cover letters, marks and numbers. A newer
        # letter must reach the literal predicate even on older Python builds.
        if character == "_" or 1 <= character_category(character) <= 11:
            current.append(character)
        elif current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def _path_plans(query: str) -> list[tuple[str | None, list[str], str]]:
    """``planPathKeywordSearch`` for the unicode61 tokenizer.

    The first plan is the FTS match of the query; for each canonical form a further plan
    matches the ASCII tokens and requires the non-ASCII ones as substrings (unicode61 matches
    whole tokens only).
    """
    first_match = build_fts_query(query)
    plans: list[tuple[str | None, list[str], str]] = [(first_match, [], query)]
    seen = {json.dumps([plans[0][0], []])}
    for form in dict.fromkeys((normalize_nfc(query), normalize_nfd(query))):
        tokens = [token for token in _path_tokens(form) if js_trim(token)]
        substring_terms = [token for token in tokens if not token.isascii()]
        if not substring_terms:
            continue
        # buildMatchQueryFromTerms counts each spelling once for BM25.
        # The Unicode substring predicates retain their original order and count.
        ascii_tokens = dict.fromkeys(token for token in tokens if token.isascii())
        match_query = (
            " AND ".join('"' + token.replace('"', "") + '"' for token in ascii_tokens)
            if ascii_tokens
            else None
        )
        key = json.dumps([match_query, substring_terms])
        if key not in seen:
            seen.add(key)
            plans.append((match_query, substring_terms, form))
    return plans


@contextmanager
def _vector_batch_snapshot(db: sqlite3.Connection) -> Iterator[None]:
    """Keep the last prefetched vector and its payload in one SQLite snapshot."""
    if db.in_transaction:
        yield
        return
    # CPython steps a cursor ahead before returning its current row. In a
    # caller-owned autocommit connection the final step could otherwise release
    # the batch snapshot before the last contender's payload is read. Native's
    # iterator retains that snapshot until its next call instead.
    db.execute("SAVEPOINT memory_vector_batch")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK TO memory_vector_batch")
        raise
    finally:
        db.execute("RELEASE memory_vector_batch")


def _checkpoint(signal: CancellationSignal | None) -> None:
    if signal is not None:
        signal.throw_if_aborted()


class _SourceFilter:
    def __init__(self, sources: set[str] | None):
        self.memory_admitted: Callable[[str], bool] | None = None
        self.recall_sources: ActiveMemoryRecallSources | None = None
        if not sources:
            self.sql = ""
            self.and_sql = ""
            self.params: tuple[str, ...] = ()
            return
        placeholders = ", ".join("?" for _ in sources)
        self.sql = f" WHERE source IN ({placeholders})"
        self.and_sql = f" AND c.source IN ({placeholders})"
        self.params = tuple(sorted(sources))


def _source_filter_clause(sources: set[str] | None) -> _SourceFilter:
    return _SourceFilter(sources)
