"""Capture plans for actual native SQL and compare isolated OpenClaw calibration functions."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
from psycopg import sql

from memory_remains.project_name import ENV_PREFIX
from memory_remains.application import MemoryRecord, NativePostgresStorage, RecordStore
from memory_remains.embeddings import FakeEmbeddingProvider


class Capture(psycopg.Cursor):
    """Record the statement and bound parameters, without reconstructing search SQL."""

    last = None

    def execute(self, query, params=None, **kwargs):
        Capture.last = (query, params)
        return super().execute(query, params, **kwargs)


def measure(db, call):
    results = call()
    query, params = Capture.last
    output = db.execute("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) " + query, params).fetchone()[0][0]
    root = output["Plan"]
    assert len(results) == root["Actual Rows"]

    def nodes(node):
        yield node
        for child in node.get("Plans", []):
            yield from nodes(child)

    return {
        "returned": len(results),
        "execution_ms": output["Execution Time"],
        "shared_hits": root["Shared Hit Blocks"],
        "shared_reads": root["Shared Read Blocks"],
        "nodes": [
            {
                k: node[k]
                for k in ("Node Type", "Index Name", "Actual Rows", "Rows Removed by Filter")
                if k in node
            }
            for node in nodes(root)
        ],
    }


def calibration(repo):
    # Evaluate only this TypeScript function. The tagged SQL template receives a
    # numeric SQL column, as the upstream Kysely query builder would provide.
    source = (repo / "extensions/memory-core/src/memory/manager-search-postgres.ts").read_text()
    start = source.index("function calibrateTextRank(")
    function = source[start : source.index("\n}", start) + 2]
    shim = """
        function sql(strings: TemplateStringsArray, ...values: unknown[]) {
            return String.raw(strings, ...values);
        }
        type RawBuilder<T> = string;
    """
    data = subprocess.check_output(
        ["node", "--experimental-strip-types", "--input-type=module-typescript", "-"],
        input=shim + function + '\nconsole.log(calibrateTextRank("rank"));',
        text=True,
    ).strip()
    if not re.fullmatch(r"rank / \(rank \+ [0-9.]+\)", data):
        raise ValueError("Unexpected upstream calibration expression")
    return data


def run(db, count, upstream, folder):
    storage = NativePostgresStorage(db, tenant_id="north")
    storage.initialize()
    docs = [MemoryRecord(str(i), f"Archive project item{i} revision", "s") for i in range(count)]
    local = RecordStore(folder)
    local.insert_many(docs)
    provider = FakeEmbeddingProvider(16)
    owner = "synthetic"
    with storage.workspace("alex"):
        backend = storage.backend("alex")
        backend.write(docs, [], True)
        vecs = provider.embed_documents([row.text for row in docs])
        backend.save_vectors(owner, list(zip(docs, vecs, strict=True)))
    db.execute("VACUUM ANALYZE native_memory_records")
    plans = {}
    calibration_scores = {}
    with storage.workspace("alex"):
        backend = storage.backend("alex")
        identifier = f"item{count // 2}"
        plans["selective"] = measure(db, lambda: backend.keyword(identifier, 20, None))
        plans["broad"] = measure(db, lambda: backend.keyword("archive", 20, None))
        plans["recent"] = measure(db, lambda: backend.recent(20))
        plans["cosine"] = measure(db, lambda: backend.vector(vecs[0], owner, 20, None))
        plans["restricted_cosine"] = measure(
            db, lambda: backend.vector(vecs[0], owner, 20, {"0", "1"})
        )
        for query in (
            "archive",
            identifier,
            "archive " + identifier,
            identifier + " absent unknown",
        ):
            pg = backend.keyword(query, 1, None)[0]
            sqlite = local.search(query, limit=1)[0]
            raw = db.execute(
                """SELECT ts_rank(lexical,to_tsquery('simple',%s),0)
                             FROM native_memory_records WHERE tenant_id='north'
                             AND subject_id='alex' AND corpus='records' AND reference_id=%s""",
                (query.replace(" ", " | "), pg.reference_id),
            ).fetchone()[0]
            result = {"ts_rank": raw, "native": pg.score, "sqlite": sqlite.score}
            for revision, expr in upstream.items():
                returned = db.execute(
                    "SELECT " + expr + " FROM (SELECT %s::float8 AS rank) r",
                    (raw,),
                ).fetchone()[0]
                assert abs(returned - pg.score) < 1e-8
                result[revision] = returned
            calibration_scores[query] = result
    sizes = dict(
        db.execute("""SELECT indexrelname,pg_relation_size(indexrelid)
                          FROM pg_stat_user_indexes WHERE schemaname=current_schema()
                          AND relname='native_memory_records' ORDER BY 1""")
    )
    return {
        "version": db.info.server_version,
        "pgvector": db.execute(
            "SELECT extversion FROM pg_extension WHERE extname='vector'"
        ).fetchone()[0],
        "records": count,
        "dimensions": 16,
        "index_bytes": sizes,
        "plans": plans,
        "calibration": calibration_scores,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=int, default=10000)
    parser.add_argument("--upstream", type=Path, action="append", default=[])
    args = parser.parse_args()
    upstream = {path.name: calibration(path) for path in args.upstream}
    dsn = os.environ[ENV_PREFIX + "TEST_POSTGRES_DSN"]
    with psycopg.connect(dsn, autocommit=True, cursor_factory=Capture) as db:
        schema = sql.Identifier("mr_plans_" + uuid4().hex)
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            db.execute(sql.SQL("SET search_path TO {},public").format(schema))
            with TemporaryDirectory() as folder:
                print(json.dumps(run(db, args.records, upstream, Path(folder)), indent=2))
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


if __name__ == "__main__":
    main()
