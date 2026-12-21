"""Compare CPU vector candidates with snapshot, tracing and cancellation fixtures."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack, closing
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sqlite3
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.cancellation import CancellationSignal, OperationAbortedError
from memory_remains.index.publication import CHUNK_DETAILS_TABLE
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.index.vector import cosine_similarity

from .archive import DEC, definitions

CANCEL = "fixture vector scan cancelled"


def vector(items):
    return [float(value["special"]) if isinstance(value, dict) else value for value in items]


def observe(data: dict, root: Path):
    if data["kind"] == "cosine":
        score = cosine_similarity(vector(data["a"]), vector(data["b"]))
        if math.isfinite(score):
            return score
        return {"number": "NaN" if math.isnan(score) else "Infinity" if score > 0 else "-Infinity"}
    if data["backend"] != "scan":
        raise ValueError("Unsupported vector backend")
    root.mkdir()
    location = root / "index.sqlite"
    encoding = data.get("encoding", "UTF-8")
    if encoding not in {"UTF-8", "UTF-16le", "UTF-16be"}:
        raise ValueError("Unsupported vector encoding")
    if encoding != "UTF-8":
        with closing(sqlite3.connect(location)) as initial:
            initial.execute(f"PRAGMA encoding='{encoding}'")
            initial.execute("CREATE TABLE anchor (id INTEGER)")
    config = MemoryConfig(
        workspace_dir=root, store_path=location, flags=FeatureFlags(vector_search=False)
    )
    store = SQLiteMemoryStore(config, None)
    with ExitStack() as resources:
        db = resources.enter_context(closing(store.connect()))
        table = "chunks"

        def seed(owner, rows):
            for row in rows:
                raw = (
                    bytes.fromhex(row["embeddingBytesHex"])
                    if "embeddingBytesHex" in row
                    else json.dumps(vector(row["embedding"]), allow_nan=False)
                )
                owner.execute(
                    f"INSERT OR REPLACE INTO {table} (rowid,id,path,source,start_line,end_line,text,embedding) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        int(row["rowid"]),
                        row["id"],
                        row["path"],
                        row["source"],
                        row["startLine"],
                        row["endLine"],
                        row["text"],
                        raw,
                    ),
                )
                owner.execute(
                    f"INSERT OR REPLACE INTO {CHUNK_DETAILS_TABLE} (chunk_id,hash,model,updated_at) VALUES (?,?,?,1)",
                    (row["id"], hashlib.sha256(row["text"].encode()).hexdigest(), row["model"]),
                )
            owner.commit()

        seed(db, data["rows"])
        tracked = any(
            data.get(key)
            for key in (
                "observe",
                "externalDuringScan",
                "mutateAfterBatch",
                "abortAfterBatch",
                "preAborted",
            )
        )
        changed = False
        scanned = []
        writer = None
        if data.get("externalDuringScan"):
            db.execute("PRAGMA journal_mode=WAL")
            writer = resources.enter_context(closing(sqlite3.connect(location)))
            writer.execute("PRAGMA foreign_keys=ON")

        def tap(rowid, blob):
            nonlocal changed
            scanned.append(str(rowid))
            if writer is not None and not changed:
                seed(writer, data["externalDuringScan"]["replaceRows"])
                changed = True
            return blob

        if tracked:
            table = "fixture"
            db.execute("ALTER TABLE chunks RENAME TO fixture")
            db.create_function("tap", 2, tap)
            db.execute(
                "CREATE VIEW chunks AS SELECT rowid AS rowid,id,path,source,start_line,end_line,text,tap(rowid,embedding) AS embedding FROM fixture"
            )
            db.commit()

        class Signal(CancellationSignal):
            def throw_if_aborted(self):
                nonlocal changed
                if len(scanned) >= 256 and not changed:
                    if data.get("mutateAfterBatch"):
                        seed(db, data["mutateAfterBatch"]["replaceRows"])
                        changed = True
                    if data.get("abortAfterBatch"):
                        self.abort(CANCEL)
                        changed = True
                super().throw_if_aborted()

        signal = Signal()
        if data.get("preAborted"):
            signal.abort(CANCEL)
        try:
            rows = store.search_vector_candidates(
                vector(data["queryVec"]),
                limit=data["limit"],
                provider_model=data["providerModel"],
                provider_model_aliases=data.get("providerModelAliases"),
                sources=set(data["sources"]) if "sources" in data else None,
                snippet_max_chars=data["snippetMaxChars"],
                signal=signal,
                db=db,
            )
            result = {
                "rows": [
                    {
                        "id": r.id,
                        "path": r.path,
                        "source": r.source,
                        "startLine": r.start_line,
                        "endLine": r.end_line,
                        "snippet": r.snippet,
                        "score": r.vector_score,
                    }
                    for r in rows
                ]
            }
        except OperationAbortedError as exc:
            result = {"rows": None, "aborted": str(exc)}
        if tracked:
            result.update({"scanned": scanned, "changed": changed})
        if writer is not None:
            result["external"] = [
                {"id": row[0], "text": row[1]}
                for row in writer.execute("SELECT id,text FROM fixture ORDER BY rowid")
            ]
        return result


def replay(reference: Path, node: Path) -> dict:
    target = _validate_reference(reference, node, PIN)
    if target["tree"] != PIN["tree"] or target["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    identity = check_sdk()
    rows = [r for r in definitions() if r["operation"] == "vector-scoring"]
    script = Path(__file__).with_suffix(".mjs")
    observations = {}
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(
            [node, "--import=tsx", script],
            cwd=reference,
            env={"PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC", "HOME": home},
            input=json.dumps(rows),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
        )
        native = json.loads(result.stdout)
        if set(native["observations"]) != {r["id"] for r in rows} or len(rows) != 40:
            raise ValueError("Incomplete vector observations")
        for index, row in enumerate(rows):
            key = row["id"]
            upstream = native["observations"][key]
            sdk = observe(row["input"], Path(home) / str(index))
            observations[key] = {
                "historicalPoints": row["covers"],
                "inputSha256": hashlib.sha256(
                    json.dumps(row["input"], sort_keys=True).encode()
                ).hexdigest(),
                "openclaw": upstream,
                "sdk": sdk,
                "status": "matched" if _same_json(upstream, sdk) else "mismatched",
            }
    if check_sdk() != identity or _validate_reference(reference, node, PIN) != target:
        raise ValueError("Source changed during vector measurement")
    return {
        "sdk": identity,
        "target": target,
        "archive": DEC,
        "python": platform.python_version(),
        "sqlite": {"openclaw": native["sqlite"], "sdk": sqlite3.sqlite_version},
        "driverSha256": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (Path(__file__), script, script.with_name("archive.py"))
        },
        "totals": dict(Counter(x["status"] for x in observations.values())),
        "observations": observations,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    report = replay(args.reference.resolve(), args.node.resolve())
    args.output.write_text(
        json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + "\n",
        "ascii",
    )
    print(json.dumps(report["totals"]))
    return int(bool(report["totals"].get("mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
