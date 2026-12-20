"""Replay the pinned, stable and main SQLite keyword snippet boundary against Python."""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains.config import MemoryConfig
from memory_remains.index.sqlite_store import SQLiteMemoryStore, _SourceFilter

from .frozen import PYTHON, REVISIONS, verify_product

CASES = [
    ("short", "repair log", ["repair"]),
    ("later-line", "x" * 710 + "\nrepair log", ["repair"]),
    ("same-line", "x" * 805 + " repair log", ["repair"]),
    ("tied-coverage", "repair " + "x" * 700 + "\nrepair log", ["repair"]),
    ("split-pair", "x" * 699 + "\U0001f680\nrepair log", ["repair"]),
    ("canonical", "x" * 711 + "\ncaf\u00e9 repair log", ["cafe", "repair"]),
]


def python_projection(text: str, tokens: list[str], root: Path) -> str:
    """Production query against a minimal in-memory SQLite FTS5 schema."""
    store = SQLiteMemoryStore(MemoryConfig(root), embeddings=None)
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(
            """CREATE TABLE chunks(id, path, start_line, end_line, source, text);
            CREATE VIRTUAL TABLE chunks_fts USING fts5(id UNINDEXED, text, tokenize='unicode61');"""
        )
        db.execute(
            "INSERT INTO chunks VALUES('1', 'memory/log.md', 1, ?, 'memory', ?)",
            (text.count("\n") + 1, text),
        )
        db.execute("INSERT INTO chunks_fts VALUES('1', ?)", (text,))
        query = " ".join(tokens)
        (hit,) = store._query_body_hits(db, query, 1, _SourceFilter(None), query)
        return hit.snippet


def replay(roots: list[str]) -> dict:
    if len(roots) != len(REVISIONS):
        raise SystemExit("Usage: python -m audit.evolution.snippets PINNED STABLE HEAD")
    verify_product()
    rows = [
        {"case": name, "text": text, "tokens": tokens, "lineCount": text.count("\n") + 1}
        for name, text, tokens in CASES
    ]
    for (label, sha), root in zip(REVISIONS.items(), roots, strict=True):
        observed = subprocess.check_output(
            ["node", Path(__file__).with_suffix(".cjs"), root, sha, label],
            input=json.dumps(rows),
            text=True,
            timeout=45,
        )
        for case, item in zip(rows, json.loads(observed), strict=True):
            case[label] = item
    with TemporaryDirectory() as work:
        for case in rows:
            python = python_projection(case["text"], case["tokens"], Path(work))
            case["python"] = {"snippet": python}
            case["matches_python_visible_snippet"] = {
                label: case[label].get("displaySnippet", case[label]["snippet"]) == python
                for label in REVISIONS
            }
    return {"openclaw": REVISIONS, "python": PYTHON, "cases": rows}


if __name__ == "__main__":
    print(json.dumps(replay(sys.argv[1:]), indent=2))
