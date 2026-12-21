"""Admission of the SDK's private SQLite source table."""

import re
import sqlite3

from memory_remains.index.identity import INDEX_SOURCES_TABLE


_COLUMNS = {
    "source": "TEXT",
    "path": "TEXT",
    "hash": "TEXT",
    "mtime": "REAL",
    "size": "INTEGER",
    "chunk_count": "INTEGER",
}


def check_source_schema(db: sqlite3.Connection, *, allow_missing: bool = False) -> bool:
    """Require SDK source identities and fields. Return False for permitted absence."""
    definitions = db.execute(
        "SELECT CASE WHEN type='table' THEN sql END FROM main.sqlite_schema "
        "WHERE type IN ('table','view') AND name=? COLLATE NOCASE "
        "UNION ALL SELECT NULL FROM temp.sqlite_schema "
        "WHERE type IN ('table','view') AND name=? COLLATE NOCASE",
        (INDEX_SOURCES_TABLE, INDEX_SOURCES_TABLE),
    ).fetchall()
    # Older indexes may predate this private table. Writes require the main
    # table even if a temporary or attached database has its own copy.
    if not definitions and allow_missing:
        return False
    sql = definitions[0][0] if len(definitions) == 1 else None
    if sql and not re.search(r"\bCOLLATE\b", sql, re.IGNORECASE):
        # table_info hides generated columns. The order of physical fields
        # and of the two binary primary key parts is immaterial.
        rows = db.execute(f"PRAGMA main.table_xinfo({INDEX_SOURCES_TABLE})").fetchall()
        columns = {
            name.lower(): kind.upper()
            for _, name, kind, required, _, _, hidden in rows
            if required and not hidden and name.isascii()
        }
        key = {row[1].lower() for row in rows if row[5]}
        if len(rows) == len(_COLUMNS) and columns == _COLUMNS and key == {"source", "path"}:
            return True
    raise RuntimeError(
        f"Unsupported SQLite source table {INDEX_SOURCES_TABLE}. Preserve this database "
        "and select a separate SDK index path before indexing or forgetting."
    )
