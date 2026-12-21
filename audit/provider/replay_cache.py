"""Check vector ownership and recovery across fresh SDK processes using local fixtures."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
import platform
import sqlite3
import struct
import subprocess
import sys
import tempfile
from unittest.mock import patch

import httpx

from memory_remains import Memory, MemoryConfig, OpenAICompatibleEmbeddingProvider
from memory_remains.index.sqlite_store import SQLiteMemoryStore

ROOT = Path(__file__).resolve().parents[2]
NOTE = "- amber compass\n- cobalt sail\n"
QUERY = "signal"
TARGET = "- amber compass"
VECTORS = {TARGET: [1, 0], "- cobalt sail": [0, 1], QUERY: [1, 0]}
MODEL = "text-embedding-3-small"
ENDPOINT = "https://embeddings.invalid/v1"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def provider_reply(mode, calls):
    def post(url, *, headers, json, timeout):
        require(url == ENDPOINT + "/embeddings" and json["model"] == MODEL, "Unexpected endpoint")
        texts = json["input"]
        is_query = texts == [QUERY]
        if not is_query:
            require(
                [text.strip() for text in texts] == NOTE.splitlines(), "Unexpected document batch"
            )
        rows = [
            {"index": index, "embedding": VECTORS[text.strip()]}
            for index, text in reversed(list(enumerate(texts)))
        ]
        if not is_query:
            if mode == "duplicate":
                # Preserve both vectors and their wire order. Change one index only.
                rows[0]["index"] = 0
            elif mode == "short":
                rows.pop()
        calls.append({"kind": "query" if is_query else "documents", "request": json, "data": rows})
        return httpx.Response(200, request=httpx.Request("POST", url), json={"data": rows})

    return post


def read_rows(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        chunks = [
            {"text": text, "hash": key, "vector": json.loads(vector)}
            for text, key, vector in db.execute(
                "SELECT c.text, d.hash, c.embedding FROM chunks c "
                "LEFT JOIN memory_index_chunk_details d ON d.chunk_id=c.id ORDER BY c.start_line"
            )
        ]
        cache = [
            {
                "hash": key,
                "dimensions": dims,
                "vector": list(struct.unpack("<2d", raw)),
                "rawHex": raw.hex(),
            }
            for key, dims, raw in db.execute(
                "SELECT hash, dims, embedding FROM memory_embedding_cache ORDER BY hash"
            )
        ]
    return chunks, cache


def stage(root, database, reply, action):
    """Run one SDK lifetime. Only the HTTP response boundary is synthetic."""
    config = MemoryConfig(root, store_path=root / ".memory-remains" / database)
    provider = OpenAICompatibleEmbeddingProvider(
        api_key="fixture", model=MODEL, base_url=ENDPOINT, output_dimensions=2
    )
    calls = []
    outcome = {"database": database, "reply": reply, "action": action, "calls": calls}
    with patch("httpx.post", provider_reply(reply, calls)):
        try:
            handle = Memory.from_workspace(
                root,
                config=config,
                embedding_provider=provider,
                initialize=False,
                reindex=action == "open",
            )
        except ValueError as error:
            require(action == "open" and reply != "valid" and calls, "Unexpected provider failure")
            outcome["rejection"] = {"type": type(error).__name__, "message": str(error)}
        else:
            with handle:
                if action == "force":
                    handle.store.reindex(handle.workspace, force=True)
                if action == "bypass":
                    uncached = SQLiteMemoryStore(config, provider, embedding_cache_enabled=False)
                    uncached.reindex(handle.workspace, force=True)
                outcome["identity"] = handle.store.index_identity()
                result = handle.search(QUERY, max_results=1)
                require(
                    not result.get("unavailable") and len(result.get("results", [])) == 1,
                    "No unique first result",
                )
                hit = result["results"][0]
                outcome["first"] = {
                    k: hit[k]
                    for k in (
                        "path",
                        "startLine",
                        "endLine",
                        "snippet",
                        "score",
                        "vectorScore",
                        "textScore",
                    )
                }
    require((root / "MEMORY.md").read_text(encoding="utf-8") == NOTE, "Original note changed")
    chunks, cache = read_rows(config.resolved_store_path())
    outcome.update(chunks=chunks, cache=cache)
    cache_by_hash = {row["hash"]: row["vector"] for row in cache}
    outcome["documentRequests"] = sum(c["kind"] == "documents" for c in calls)
    outcome["wrongChunkVectors"] = [
        row["text"].strip() for row in chunks if row["vector"] != VECTORS[row["text"].strip()]
    ]
    outcome["wrongCacheVectors"] = [
        row["text"].strip()
        for row in chunks
        if row["hash"] in cache_by_hash
        and cache_by_hash[row["hash"]] != VECTORS[row["text"].strip()]
    ]
    return outcome


def run(root):
    source = root / "MEMORY.md"
    source.write_text(NOTE, encoding="utf-8")
    os.utime(source, (1794182400, 1794182400))
    timeline = [
        ("validControl", "control.sqlite", "valid", "open"),
        ("shortControl", "short.sqlite", "short", "open"),
        ("duplicate", "sample.sqlite", "duplicate", "open"),
        ("healthyRestart", "sample.sqlite", "valid", "open"),
        ("forced", "sample.sqlite", "valid", "force"),
        ("bypass", "sample.sqlite", "valid", "bypass"),
        ("afterBypass", "sample.sqlite", "valid", "open"),
        ("forcedAgain", "sample.sqlite", "valid", "force"),
        ("freshIndex", "fresh.sqlite", "valid", "open"),
        ("freshRestart", "fresh.sqlite", "valid", "open"),
        ("freshForced", "fresh.sqlite", "valid", "force"),
    ]
    rows = {}
    for label, database, reply, action in timeline:
        # A fresh interpreter prevents any in-memory cache from crossing steps.
        with ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        ) as worker:
            rows[label] = worker.submit(stage, root, database, reply, action).result(timeout=60)
    return rows


def check(rows):
    valid, short, duplicate = (rows[name] for name in ("validControl", "shortControl", "duplicate"))
    require(
        len(valid["chunks"]) == len(valid["cache"]) == 2
        and valid["documentRequests"] == 1
        and not valid["wrongChunkVectors"]
        and not valid["wrongCacheVectors"]
        and valid["first"]["startLine"] == 1
        and valid["first"]["textScore"] == 0
        and valid["first"]["vectorScore"] == 1,
        "Valid reversed-index control failed",
    )
    require(
        short.get("rejection") and not short["chunks"] and not short["cache"],
        "Short-response control failed",
    )
    require(
        duplicate["calls"][0]["request"] == valid["calls"][0]["request"]
        and [row["index"] for row in duplicate["calls"][0]["data"]] == [0, 0],
        "Duplicate fixture did not reach the provider",
    )
    return {
        "duplicateAccepted": "rejection" not in duplicate,
        "duplicatePublished": bool(duplicate["chunks"]),
        "duplicateCached": bool(duplicate["cache"]),
        "wrongChunkAssociations": [name for name, row in rows.items() if row["wrongChunkVectors"]],
        "wrongCacheAssociations": [name for name, row in rows.items() if row["wrongCacheVectors"]],
        "wrongFirstResult": [
            name
            for name, row in rows.items()
            if "first" in row and row["first"]["startLine"] != valid["first"]["startLine"]
        ],
    }


def main():
    try:
        require(not git("status", "--porcelain", "--", "memory_remains"), "SDK has local changes")
        commit = git("rev-parse", "HEAD")
        with tempfile.TemporaryDirectory() as folder:
            rows = run(Path(folder).resolve())
        signals = check(rows)
        require(git("rev-parse", "HEAD") == commit, "Commit changed during replay")
        print(
            json.dumps(
                {
                    "sdkCommit": commit,
                    "sdkTree": git("rev-parse", "HEAD:memory_remains"),
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "note": NOTE,
                    "query": QUERY,
                    "expectedVectors": VECTORS,
                    "stages": rows,
                    "reviewSignals": signals,
                },
                indent=2,
                allow_nan=False,
            )
        )
        return int(any(signals.values()))
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        sqlite3.Error,
        subprocess.SubprocessError,
    ) as error:
        print(f"Provider replay failed. {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
