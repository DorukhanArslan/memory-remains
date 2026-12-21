"""Prepared index rows shared by ordinary refresh and atomic publication.

Preparation owns source inspection, chunking, embedding and trust decisions.
Publication preserves those explicit facts, including provenance and recall
metadata, as one SQLite revision. It does not invent those decisions.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from itertools import islice
import json
import re
import sqlite3

from memory_remains.bootstrap._js import js_utf8_encode
from memory_remains.index.identity import INDEX_ARCHIVE_OWNERS_TABLE, INDEX_SOURCES_TABLE, MEMORY_INDEX_META_KEY
from memory_remains.index.source_schema import check_source_schema


CHUNK_DETAILS_TABLE = "memory_index_chunk_details"
CHUNK_PROVENANCE_TABLE = "memory_index_chunk_provenance"
CHUNK_RECALL_TABLE = "memory_index_chunk_recall_metadata"


def _fts_name(name: str) -> str:
    # SQLite retains the original quoting of table and column identifiers.
    return rf"""(?:{name}|"{name}"|'{name}'|\[{name}\]|`{name}`)"""


def _fts_definition(name: str, columns: str) -> re.Pattern[str]:
    return re.compile(
        rf"CREATE\s+VIRTUAL\s+TABLE\s+{_fts_name(name)}\s+USING\s+{_fts_name('fts5')}\s*\(\s*{columns}\s*\)",
        re.IGNORECASE | re.ASCII,
    )


_FTS_TABLES = {
    "chunks_fts": _fts_definition("chunks_fts", rf"{_fts_name('id')}\s+UNINDEXED\s*,\s*{_fts_name('text')}"),
    "paths_fts": _fts_definition("paths_fts", rf"{_fts_name('path')}\s*,\s*{_fts_name('source')}\s+UNINDEXED"),
}


def check_fts_ownership(db: sqlite3.Connection, *, initializing: bool = False) -> None:
    """Allow creation of missing tables only while initializing the main database.

    CREATE IF NOT EXISTS accepts an ordinary table or view under the same
    name. A later DELETE would then change someone else's data. Check the
    writer's actual schema too, including temporary names shadowing main.
    """
    missing = set(_FTS_TABLES)
    for name, sql in db.execute(
        "SELECT name, sql FROM main.sqlite_schema WHERE type IN ('table','view') "
        "AND name COLLATE NOCASE IN ('chunks_fts','paths_fts') "
        "UNION ALL SELECT name, NULL FROM temp.sqlite_schema WHERE type IN ('table','view') "
        "AND name COLLATE NOCASE IN ('chunks_fts','paths_fts')"
    ):
        missing.discard(name.lower())
        if not sql or not _FTS_TABLES[name.lower()].fullmatch(sql):
            raise RuntimeError(
                f"Unsupported SQLite full-text index {name}. Preserve this database and "
                "select a separate SDK index path before indexing or forgetting."
            )
    # An unqualified SQLite name can resolve to an attached database if the
    # SDK table disappeared. Never authorize that fallback during a write.
    if missing and not initializing:
        raise RuntimeError(
            f"Unsupported SQLite full-text index. Missing main table {min(missing)}. "
            "Reopen the SDK store before indexing or forgetting."
        )


@dataclass(frozen=True)
class ChunkProvenance:
    origin_class: str = "untrusted"
    session_kind: str = "unknown"
    observed_at: int = 0
    supersedes_key: str | None = None


@dataclass(frozen=True)
class ChunkRecallMetadata:
    importance: int | None = None
    # The native owner stores TEXT. Parsing configured trigger expressions is
    # preparation/ranking work, so publication retains the supplied bytes.
    triggers: str | None = None
    project_key: str | None = None


@dataclass(frozen=True)
class PreparedChunk:
    id: str
    path: str
    source: str
    start_line: int
    end_line: int
    text: str
    embedding: tuple[float, ...]
    hash: str
    model: str
    updated_at: int
    provenance: ChunkProvenance = field(default_factory=ChunkProvenance)
    recall: ChunkRecallMetadata = field(default_factory=ChunkRecallMetadata)
    retained: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "embedding", tuple(self.embedding))


@dataclass(frozen=True)
class PreparedSource:
    path: str
    source: str
    hash: str
    mtime: float
    size: int
    chunks: tuple[PreparedChunk, ...] = ()
    archive_session_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "chunks", tuple(self.chunks))


@dataclass(frozen=True)
class PreparedIndexRevision:
    sources: tuple[PreparedSource, ...]
    metadata_json: str
    workspace: str | None = None
    replace_all: bool = True
    removed_sources: tuple[tuple[str, str], ...] = ()
    metadata_key: str = MEMORY_INDEX_META_KEY

    def __post_init__(self) -> None:
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "removed_sources", tuple(tuple(key) for key in self.removed_sources))


def ensure_publication_schema(db: sqlite3.Connection) -> None:
    """Add metadata owners without changing the existing seven-column chunks.

    Legacy rows have no trustworthy observation timestamp or origin. Backfill
    that absence explicitly and invalidate their source fingerprints so normal
    refresh replaces them through the prepared publication path.
    """
    # Keep the identity with its published source, including through restart,
    # partial replacement and deletion. Older source rows need no migration.
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {INDEX_ARCHIVE_OWNERS_TABLE} ("
        "source TEXT NOT NULL CHECK (source='sessions'), path TEXT NOT NULL, session_id TEXT NOT NULL, "
        "PRIMARY KEY (source, path), "
        f"FOREIGN KEY (source, path) REFERENCES {INDEX_SOURCES_TABLE}(source, path) ON DELETE CASCADE) STRICT"
    )
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {CHUNK_DETAILS_TABLE} ("
        "chunk_id TEXT PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE, "
        "hash TEXT NOT NULL, model TEXT NOT NULL, updated_at INTEGER NOT NULL) STRICT"
    )
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {CHUNK_PROVENANCE_TABLE} ("
        "chunk_id TEXT PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE, "
        "origin_class TEXT NOT NULL CHECK (origin_class IN ('owner','agent','untrusted','system')), "
        "session_kind TEXT NOT NULL CHECK (session_kind IN "
        "('interactive','cron','heartbeat','subagent','unknown')), "
        "observed_at INTEGER NOT NULL, supersedes_key TEXT) STRICT"
    )
    db.execute(
        f"CREATE TABLE IF NOT EXISTS {CHUNK_RECALL_TABLE} ("
        "chunk_id TEXT PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE, "
        "importance INTEGER CHECK (importance IS NULL OR importance BETWEEN 1 AND 10), "
        "triggers TEXT, project_key TEXT) STRICT"
    )
    missing = db.execute(
        "SELECT c.id, c.path, c.source, c.text FROM chunks c "
        f"LEFT JOIN {CHUNK_DETAILS_TABLE} d ON d.chunk_id=c.id "
        f"LEFT JOIN {CHUNK_PROVENANCE_TABLE} p ON p.chunk_id=c.id "
        f"LEFT JOIN {CHUNK_RECALL_TABLE} r ON r.chunk_id=c.id "
        "WHERE d.chunk_id IS NULL OR p.chunk_id IS NULL OR r.chunk_id IS NULL"
    ).fetchall()
    for chunk_id, path, source, text in missing:
        db.execute(f"UPDATE {INDEX_SOURCES_TABLE} SET hash='' WHERE source=? AND path=?", (source, path))
        db.execute(
            f"INSERT OR IGNORE INTO {CHUNK_DETAILS_TABLE} VALUES (?, ?, ?, ?)",
            (chunk_id, hashlib.sha256(js_utf8_encode(text)).hexdigest(), "legacy-unknown", 0),
        )
        db.execute(
            f"INSERT OR IGNORE INTO {CHUNK_PROVENANCE_TABLE} VALUES (?, 'untrusted', 'unknown', 0, NULL)",
            (chunk_id,),
        )
        db.execute(f"INSERT OR IGNORE INTO {CHUNK_RECALL_TABLE} VALUES (?, NULL, NULL, NULL)", (chunk_id,))


def _check_chunk_owners(db: sqlite3.Connection, prepared: PreparedIndexRevision) -> None:
    # The chunk upsert keeps the original source and path. Check both the incoming
    # revision and the published rows before any replacement can erase that evidence.
    owners: dict[str, tuple[str, str]] = {}
    for entry in prepared.sources:
        owner = (entry.source, entry.path)
        for chunk in entry.chunks:
            if (chunk.source, chunk.path) != owner:
                raise ValueError("Prepared chunk does not belong to its source")
            if not isinstance(chunk.id, str):
                raise ValueError("Prepared chunk ID must be text")
            if owners.setdefault(chunk.id, owner) != owner:
                raise ValueError("Prepared chunk ID belongs to multiple sources")

    ids = iter(owners)
    limit = min(500, db.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
    while batch := tuple(islice(ids, limit)):
        placeholders = ",".join("?" for _ in batch)
        for key, source, path in db.execute(
            f"SELECT id, source, path FROM chunks WHERE id IN ({placeholders})", batch,
        ):
            if owners[key] != (source, path):
                raise ValueError("Prepared chunk ID belongs to a different published source")


def missing_metadata_sources(db: sqlite3.Connection) -> set[tuple[str, str]]:
    return set(db.execute(
        "SELECT DISTINCT c.source, c.path FROM chunks c "
        f"LEFT JOIN {CHUNK_DETAILS_TABLE} d ON d.chunk_id=c.id "
        f"LEFT JOIN {CHUNK_PROVENANCE_TABLE} p ON p.chunk_id=c.id "
        f"LEFT JOIN {CHUNK_RECALL_TABLE} r ON r.chunk_id=c.id "
        "WHERE d.chunk_id IS NULL OR p.chunk_id IS NULL OR r.chunk_id IS NULL"
    ))


def _check_chunk_writes(
    db: sqlite3.Connection,
    prepared: PreparedIndexRevision,
    retained: dict[tuple[str, str], set[str]],
) -> None:
    # All SDK layouts have seven writable columns. Like SQLite's positional
    # INSERT, table_info excludes virtual and stored generated fields.
    width = len(db.execute("PRAGMA table_info(chunks)").fetchall())
    if width <= 7:
        return
    if any(not chunk.retained for entry in prepared.sources for chunk in entry.chunks):
        # Named inserts would silently replace unknown fields with defaults.
        raise sqlite3.OperationalError(f"table chunks has {width} columns but 7 values were supplied")

    # An empty replacement can discard those fields without any INSERT. Allow
    # metadata-only refreshes that leave every existing chunk in place.
    if prepared.replace_all:
        deletes = db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is not None
    else:
        deletes = any(
            chunk_id not in retained.get(key, ())
            for key in retained.keys() | set(prepared.removed_sources)
            for (chunk_id,) in db.execute("SELECT id FROM chunks WHERE source=? AND path=?", key)
        )
    if deletes:
        raise sqlite3.OperationalError(
            "Cannot remove chunks with additional writable columns. Preserve this database "
            "and select a separate SDK index path before indexing."
        )


def write_prepared_index(db: sqlite3.Connection, prepared: PreparedIndexRevision) -> None:
    """Write one complete/selected revision inside the caller's transaction."""
    check_fts_ownership(db)
    keys = [(entry.source, entry.path) for entry in prepared.sources]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate prepared memory source")
    _check_chunk_owners(db, prepared)
    retained = {(entry.source, entry.path): {chunk.id for chunk in entry.chunks if chunk.retained}
                for entry in prepared.sources}
    if prepared.replace_all and any(retained.values()):
        raise ValueError("Full index replacement cannot retain rows from the previous index")
    check_source_schema(db)
    _check_chunk_writes(db, prepared, retained)
    if prepared.replace_all:
        db.execute("DELETE FROM chunks")
        db.execute("DELETE FROM chunks_fts")
        db.execute("DELETE FROM paths_fts")
        db.execute(f"DELETE FROM {INDEX_SOURCES_TABLE}")
        # Foreign keys remove owned rows. Clear pre-existing orphans too, as
        # full native publication replaces every derived metadata table.
        for table in (CHUNK_DETAILS_TABLE, CHUNK_PROVENANCE_TABLE, CHUNK_RECALL_TABLE):
            db.execute(f"DELETE FROM {table}")
    else:
        db.execute("DELETE FROM chunks_fts WHERE id NOT IN (SELECT id FROM chunks)")
        for table in (CHUNK_DETAILS_TABLE, CHUNK_PROVENANCE_TABLE, CHUNK_RECALL_TABLE):
            db.execute(f"DELETE FROM {table} WHERE chunk_id NOT IN (SELECT id FROM chunks)")
        for source, path in set(keys) | set(prepared.removed_sources):
            keep_ids = retained.get((source, path))
            if keep_ids:
                current = {row[0] for row in db.execute(
                    "SELECT id FROM chunks WHERE source=? AND path=?", (source, path))}
                if not keep_ids.issubset(current):
                    raise ValueError("A retained memory chunk no longer exists in its source")
                stale = [(chunk_id,) for chunk_id in current - keep_ids]
                db.executemany("DELETE FROM chunks_fts WHERE id=?", stale)
                db.executemany("DELETE FROM chunks WHERE id=?", stale)
            else:
                db.execute(
                    "DELETE FROM chunks_fts WHERE id IN "
                    "(SELECT id FROM chunks WHERE source=? AND path=?)", (source, path),
                )
                db.execute("DELETE FROM chunks WHERE source=? AND path=?", (source, path))
            db.execute("DELETE FROM paths_fts WHERE source=? AND path=?", (source, path))
            db.execute(f"DELETE FROM {INDEX_SOURCES_TABLE} WHERE source=? AND path=?", (source, path))
    for entry in prepared.sources:
        # Empty sources are still eligible file/path search inputs upstream.
        db.execute("INSERT INTO paths_fts(path, source) VALUES (?, ?)", (entry.path, entry.source))
        for chunk in entry.chunks:
            if not chunk.retained:
                # Equal fragments on one long source line share the native
                # canonical ID. Its chunk writer updates the existing row and
                # metadata; keep one corresponding FTS row here as its triggers do.
                existing = db.execute("SELECT 1 FROM chunks WHERE id = ?", (chunk.id,)).fetchone()
                db.execute(
                    "INSERT INTO chunks (id, path, start_line, end_line, source, text, embedding) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET text=excluded.text, embedding=excluded.embedding",
                    (chunk.id, chunk.path, chunk.start_line, chunk.end_line, chunk.source,
                     chunk.text, json.dumps(list(chunk.embedding), allow_nan=False)),
                )
                if existing is not None:
                    db.execute("DELETE FROM chunks_fts WHERE id = ?", (chunk.id,))
                db.execute("INSERT INTO chunks_fts(id, text) VALUES (?, ?)", (chunk.id, chunk.text))
                db.execute(f"INSERT INTO {CHUNK_DETAILS_TABLE} VALUES (?, ?, ?, ?) "
                           "ON CONFLICT(chunk_id) DO UPDATE SET "
                           "hash=excluded.hash, model=excluded.model, updated_at=excluded.updated_at",
                           (chunk.id, chunk.hash, chunk.model, chunk.updated_at))
            p, r = chunk.provenance, chunk.recall
            if chunk.retained:
                current_metadata = db.execute(
                    "SELECT origin_class, session_kind, observed_at, supersedes_key, importance, triggers, project_key "
                    f"FROM {CHUNK_PROVENANCE_TABLE} JOIN {CHUNK_RECALL_TABLE} USING (chunk_id) WHERE chunk_id=?",
                    (chunk.id,),
                ).fetchone()
                if current_metadata == (p.origin_class, p.session_kind, p.observed_at, p.supersedes_key,
                                        r.importance, r.triggers, r.project_key):
                    continue
            db.execute(f"INSERT INTO {CHUNK_PROVENANCE_TABLE} VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT(chunk_id) DO UPDATE SET origin_class=excluded.origin_class, "
                       "session_kind=excluded.session_kind, observed_at=excluded.observed_at, "
                       "supersedes_key=excluded.supersedes_key",
                       (chunk.id, p.origin_class, p.session_kind, p.observed_at, p.supersedes_key))
            db.execute(f"INSERT INTO {CHUNK_RECALL_TABLE} VALUES (?, ?, ?, ?) "
                       "ON CONFLICT(chunk_id) DO UPDATE SET importance=excluded.importance, "
                       "triggers=excluded.triggers, project_key=excluded.project_key",
                       (chunk.id, r.importance, r.triggers, r.project_key))
        chunk_count = db.execute("SELECT COUNT(*) FROM chunks WHERE source=? AND path=?",
                                 (entry.source, entry.path)).fetchone()[0]
        db.execute(f"INSERT INTO {INDEX_SOURCES_TABLE} (source, path, hash, mtime, size, chunk_count) "
                   "VALUES (?, ?, ?, ?, ?, ?)",
                   (entry.source, entry.path, entry.hash, entry.mtime, entry.size, chunk_count))
        if entry.archive_session_id is not None:
            db.execute(f"INSERT INTO {INDEX_ARCHIVE_OWNERS_TABLE} (source, path, session_id) VALUES (?, ?, ?)",
                       (entry.source, entry.path, entry.archive_session_id))
    db.execute(
        "INSERT INTO memory_index_meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (prepared.metadata_key, prepared.metadata_json),
    )


def read_published_rows(db: sqlite3.Connection, revision: int) -> dict:
    """Read all published state, retaining separate metadata/orphan evidence."""
    def records(sql: str, names: tuple[str, ...]) -> list[dict]:
        return [dict(zip(names, row, strict=True)) for row in db.execute(sql)]

    provenance = records(
        f"SELECT chunk_id,origin_class,session_kind,observed_at,supersedes_key FROM {CHUNK_PROVENANCE_TABLE} ORDER BY chunk_id",
        ("chunkId", "originClass", "sessionKind", "observedAt", "supersedesKey"),
    )
    recall = records(
        f"SELECT chunk_id,importance,triggers,project_key FROM {CHUNK_RECALL_TABLE} ORDER BY chunk_id",
        ("chunkId", "importance", "triggers", "projectKey"),
    )
    details = records(
        f"SELECT chunk_id,hash,model,updated_at FROM {CHUNK_DETAILS_TABLE} ORDER BY chunk_id",
        ("chunkId", "hash", "model", "updatedAt"),
    )
    by_provenance = {row["chunkId"]: row for row in provenance}
    by_recall = {row["chunkId"]: row for row in recall}
    by_details = {row["chunkId"]: row for row in details}
    chunks = records("SELECT id,path,source,start_line,end_line,text,embedding FROM chunks ORDER BY id",
                     ("id", "path", "source", "startLine", "endLine", "text", "embedding"))
    for chunk in chunks:
        chunk["embedding"] = json.loads(chunk["embedding"])
        for collection in (by_details,):
            chunk.update({key: value for key, value in collection.get(chunk["id"], {}).items() if key != "chunkId"})
        chunk["provenance"] = {key: value for key, value in by_provenance.get(chunk["id"], {}).items() if key != "chunkId"}
        chunk["recall"] = {key: value for key, value in by_recall.get(chunk["id"], {}).items() if key != "chunkId"}
    return {
        "revision": revision,
        "sources": records(f"SELECT path,source,hash,mtime,size FROM {INDEX_SOURCES_TABLE} ORDER BY source,path",
                           ("path", "source", "hash", "mtime", "size")),
        "chunks": chunks,
        "fts": records("SELECT f.id,f.text,c.path,c.source,c.start_line,c.end_line,d.model FROM chunks_fts f "
                       "LEFT JOIN chunks c ON c.id=f.id "
                       f"LEFT JOIN {CHUNK_DETAILS_TABLE} d ON d.chunk_id=f.id ORDER BY f.id,f.text",
                       ("id", "text", "path", "source", "startLine", "endLine", "model")),
        "paths": records("SELECT path,source FROM paths_fts ORDER BY source,path", ("path", "source")),
        "provenance": provenance, "recall": recall, "details": details,
        "meta": records("SELECT key,value FROM memory_index_meta ORDER BY key", ("key", "value")),
    }
