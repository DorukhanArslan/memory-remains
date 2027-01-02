"""Subject-scoped full text and vector candidates on the existing application sidecar."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from memory_remains.index.fts import bm25_rank_to_score, build_fallback_fts_query
from memory_remains.workspace import check_writable_memory_file

from .records import MemoryRecord, search_terms

_DATABASE = ".application/records.sqlite3"
_FROM = " FROM records r CROSS JOIN record_text t ON t.rowid = r.seq "


def _row(row, score=0.0):
    ref, text, session, data, sources = row[:5]
    return MemoryRecord(ref, text, session, json.loads(data), score, source_ids=json.loads(sources))


class SQLiteRecords:
    def __init__(self, subject_root: Path):
        self._root = Path(subject_root).absolute()

    @staticmethod
    def _modern(db):
        return any(row[1] == "sources" for row in db.execute("PRAGMA table_info(records)"))

    def _fields(self, db):
        sources = "r.sources" if self._modern(db) else "'[]'"
        return "SELECT r.reference_id, t.text, r.session_id, r.metadata, " + sources

    @contextmanager
    def _open(
        self, *, write: bool = False, create: bool = False
    ) -> Iterator[sqlite3.Connection | None]:
        path = self._root / _DATABASE
        if self._root.is_symlink():
            raise ValueError("subject root must not be a symlink")
        check_writable_memory_file(self._root, _DATABASE)
        for suffix in ("-journal", "-wal", "-shm"):
            try:
                check_writable_memory_file(self._root, _DATABASE + suffix)
            except FileNotFoundError:
                # A concurrent commit can remove the journal between stat calls.
                continue
        if create:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.exists():
            yield None
            return

        mode = "rwc" if create else "rw" if write else "ro"
        with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS records(
                        seq INTEGER PRIMARY KEY, reference_id TEXT NOT NULL UNIQUE,
                        session_id TEXT NOT NULL, metadata TEXT NOT NULL
                    )"""
                )
                db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS record_text USING fts5(text)")
            elif db.execute("PRAGMA schema_version").fetchone()[0] == 0:
                # The first writer may have created the file but not committed
                # the schema and initial record yet.
                yield None
                return
            if create:
                if not self._modern(db):
                    db.execute("ALTER TABLE records ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
                db.execute("""CREATE TABLE IF NOT EXISTS record_vectors(
                        reference_id TEXT PRIMARY KEY, owner TEXT NOT NULL, embedding BLOB NOT NULL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS record_sources(
                        parent TEXT NOT NULL, child TEXT NOT NULL, PRIMARY KEY(parent, child))""")
                db.execute("CREATE INDEX IF NOT EXISTS record_children ON record_sources(child)")
                db.execute("""CREATE TABLE IF NOT EXISTS forgotten(
                        reference_id TEXT PRIMARY KEY, root TEXT NOT NULL, sources TEXT NOT NULL)""")
                # A 0.4.0 writer deletes and reinserts the record without touching our
                # vector table or setting sources. Keep these invariants in SQLite.
                db.execute("""CREATE TRIGGER IF NOT EXISTS records_invalidate_vector
                    AFTER DELETE ON records BEGIN
                    DELETE FROM record_vectors WHERE reference_id=OLD.reference_id;
                    END""")
                db.execute("""CREATE TRIGGER IF NOT EXISTS records_guard_legacy_insert
                    BEFORE INSERT ON records WHEN
                        EXISTS (SELECT 1 FROM forgotten WHERE reference_id=NEW.reference_id)
                        OR (NEW.sources='[]' AND
                            EXISTS (SELECT 1 FROM record_sources WHERE child=NEW.reference_id))
                    BEGIN SELECT RAISE(ABORT, 'forgotten reference or missing source links'); END""")
            yield db

    @staticmethod
    def _filter(allowed):
        if allowed is None:
            return "", ()
        return " AND r.reference_id IN (SELECT value FROM json_each(?))", (
            json.dumps(list(allowed)),
        )

    def get(self, reference_id):
        with self._open() as db:
            if db is None:
                return None
            row = db.execute(
                self._fields(db) + _FROM + " WHERE r.reference_id = ?", (reference_id,)
            ).fetchone()
            return _row(row) if row else None

    def recent(self, limit):
        with self._open() as db:
            if db is None:
                return []
            return [
                _row(r)
                for r in db.execute(
                    self._fields(db) + _FROM + " ORDER BY r.seq DESC LIMIT ?", (limit,)
                )
            ]

    def keyword(self, query, limit, allowed, prefix=False):
        terms = search_terms(query)
        match = build_fallback_fts_query(" ".join(terms))
        if prefix:
            match = " OR ".join(
                '"' + t[:5].replace('"', '""') + ('"*' if len(t) >= 5 else '"') for t in terms
            )
        if not match:
            return []
        where, args = self._filter(allowed)
        with self._open() as db:
            if db is None:
                return []
            rows = db.execute(
                self._fields(db)
                + """, t.rank
                FROM record_text t JOIN records r ON t.rowid = r.seq WHERE record_text MATCH ?"""
                + where
                + " ORDER BY t.rank, r.seq DESC LIMIT ?",
                (match, *args, limit),
            )
            return [_row(r, bm25_rank_to_score(r[5])) for r in rows]

    @staticmethod
    def _forget_set(db, refs):
        return {
            r[0]
            for r in db.execute(
                "SELECT reference_id FROM forgotten WHERE reference_id IN (SELECT value FROM json_each(?))",
                (json.dumps(refs),),
            )
        }

    def forgotten(self, ids):
        with self._open() as db:
            return self._forget_set(db, ids) if db and self._modern(db) else set()

    @staticmethod
    def _delete(db, ref):
        row = db.execute(
            "DELETE FROM records WHERE reference_id=? RETURNING seq", (ref,)
        ).fetchone()
        if not row:
            return False
        db.execute("DELETE FROM record_text WHERE rowid=?", row)
        # Ordinary eviction keeps parent edges for already published derivatives.
        return True

    def write(self, records, deletes, insert_only):
        if not records and not (self._root / _DATABASE).exists():
            # Missing removal still validates the subject and sidecar path.
            with self._open():
                return 0, 0
        with self._open(write=True, create=True) as db:
            assert db is not None
            refs = [ref for r in records for ref in (r.reference_id, *r.source_ids)]
            if self._forget_set(db, refs):
                raise ValueError("cannot restore a forgotten reference")
            deleted = sum(self._delete(db, ref) for ref in deletes)
            changed = 0
            compact = bool(deleted)
            query = self._fields(db) + _FROM + " WHERE r.reference_id=?"
            for record in records:
                ref = record.reference_id
                prior = db.execute(query, (ref,)).fetchone()
                previous = {
                    r[0]
                    for r in db.execute("SELECT parent FROM record_sources WHERE child=?", (ref,))
                }
                anchored = (
                    previous
                    or prior
                    or (
                        record.source_ids
                        and db.execute(
                            "SELECT 1 FROM record_sources WHERE parent=? LIMIT 1", (ref,)
                        ).fetchone()
                    )
                )
                if anchored and previous != set(record.source_ids):
                    raise ValueError("record lineage is immutable, use a new reference")
                if prior:
                    if insert_only:
                        raise ValueError("record already exists")
                    if _row(prior, record.score) == record:
                        continue
                    # Preserve vectors for changes to metadata or recency only.
                    saved = None
                    if prior[1] == record.text:
                        saved = db.execute(
                            "SELECT owner,embedding FROM record_vectors WHERE reference_id=?",
                            (ref,),
                        ).fetchone()
                    self._delete(db, ref)
                    if saved:
                        db.execute("INSERT INTO record_vectors VALUES (?,?,?)", (ref, *saved))
                    compact = True
                cursor = db.execute(
                    "INSERT INTO records(reference_id,session_id,metadata,sources) VALUES (?,?,?,?)",
                    (ref, record.session_id, record._metadata_json, json.dumps(record.source_ids)),
                )
                db.execute(
                    "INSERT INTO record_text(rowid,text) VALUES (?,?)",
                    (cursor.lastrowid, record.text),
                )
                db.executemany(
                    "INSERT OR IGNORE INTO record_sources VALUES (?,?)",
                    [(source, ref) for source in record.source_ids],
                )
                changed += 1
            if compact:
                db.execute("INSERT INTO record_text(record_text) VALUES('optimize')")
            return changed, deleted

    def rebuild(self) -> None:
        with self._open(write=True) as db:
            if db is not None:
                db.execute("INSERT INTO record_text(record_text) VALUES ('rebuild')")

    def pending(self, key, allowed, width=None):
        where, args = self._filter(allowed)
        with self._open() as db:
            if db is None:
                return []
            condition = ""
            if self._modern(db):
                condition = """ AND NOT EXISTS (SELECT 1 FROM record_vectors v
                    WHERE v.reference_id=r.reference_id AND owner=? AND (? IS NULL OR length(embedding)=?))"""
                args = (*args, key, width, width * 8 if width else None)
            return [
                _row(r)
                for r in db.execute(
                    self._fields(db) + _FROM + " WHERE 1" + where + condition + " ORDER BY r.seq",
                    args,
                )
            ]

    def save_vectors(self, key, rows):
        from memory_remains.index.embedding_cache import encode_memory_embedding

        with self._open(write=True, create=True) as db:
            assert db is not None
            db.executemany(
                """INSERT OR REPLACE INTO record_vectors
                SELECT reference_id,?,? FROM records r JOIN record_text t ON r.seq=t.rowid
                WHERE r.reference_id=? AND t.text=?""",
                [(key, encode_memory_embedding(v), r.reference_id, r.text) for r, v in rows],
            )

    def vector(self, vector, key, limit, allowed):
        from memory_remains.index.vector import cosine_similarity
        from memory_remains.index.embedding_cache import decode_memory_embedding

        where, args = self._filter(allowed)
        with self._open() as db:
            if db is None or not self._modern(db):
                return []
            db.create_function(
                "similarity", 1, lambda raw: cosine_similarity(vector, decode_memory_embedding(raw))
            )
            rows = db.execute(
                self._fields(db)
                + ", similarity(v.embedding) AS score "
                + _FROM
                + """ JOIN record_vectors v ON r.reference_id=v.reference_id
                WHERE v.owner=? AND length(v.embedding)=? """
                + where
                + " ORDER BY score DESC,r.seq DESC LIMIT ?",
                (key, len(vector) * 8, *args, limit),
            )
            return [_row(r, r[5]) for r in rows]

    def cascade(self, reference_id: str, dry_run: bool) -> dict[str, tuple[str, ...]]:
        return self.cascade_many([reference_id], dry_run)[0]

    def cascade_many(
        self, roots: list[str], dry_run: bool
    ) -> tuple[dict[str, tuple[str, ...]], set[str]]:
        with self.retirement(roots, dry_run) as plan:
            return plan

    @contextmanager
    def retirement(
        self, roots: list[str], dry_run: bool = False
    ) -> Iterator[tuple[dict[str, tuple[str, ...]], set[str]]]:
        """Keep retirement in the writer transaction until the host accepts publication."""
        with self._open(write=not dry_run, create=not dry_run) as db:
            if db is None or not self._modern(db):
                yield dict.fromkeys(roots, ()), set()
                return
            rows = db.execute(
                """WITH RECURSIVE affected(id,root) AS (
                    SELECT value, value FROM json_each(?) UNION
                    SELECT child,root FROM record_sources JOIN affected ON parent=id)
                SELECT id, min(root), reference_id IS NOT NULL,
                    coalesce(sources, (SELECT json_group_array(parent) FROM record_sources WHERE child=id))
                FROM affected LEFT JOIN records ON reference_id=id GROUP BY id ORDER BY id""",
                (json.dumps(roots),),
            ).fetchall()
            links = {ref: tuple(json.loads(sources)) for ref, _, _, sources in rows}
            present = {ref for ref, _, exists, _ in rows if exists}
            if not dry_run:
                db.executemany(
                    "INSERT OR IGNORE INTO forgotten VALUES (?,?,?)",
                    [(ref, root, sources) for ref, root, _, sources in rows],
                )
                for ref in present:
                    self._delete(db, ref)
                db.executemany(
                    "DELETE FROM record_sources WHERE child=?", [(ref,) for ref in links]
                )
                if present:
                    db.execute("INSERT INTO record_text(record_text) VALUES('optimize')")
            yield links, present
