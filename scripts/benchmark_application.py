"""Offline record benchmark. Use only a disposable local PostgreSQL Unix socket."""

import argparse
import json
import os
from pathlib import Path
import resource
import select
import socket
import statistics
import tempfile
import threading
import time
from uuid import uuid4

from memory_remains.project_name import ENV_PREFIX
from memory_remains.application import ApplicationMemory, MemoryRecord, NativePostgresStorage
from memory_remains.embeddings import FakeEmbeddingProvider


class Provider(FakeEmbeddingProvider):
    documents = 0
    requests = 0
    queries = 0

    def embed_documents(self, texts):
        self.requests += 1
        self.documents += len(texts)
        return super().embed_documents(texts)

    def embed_query(self, text):
        self.queries += 1
        return super().embed_query(text)


def measure(callback):
    before = time.perf_counter_ns()
    result = callback()
    return round((time.perf_counter_ns() - before) / 1e6, 3), result


def stats(samples):
    values = sorted(samples)
    return {
        k: values[round(len(values) * q) - 1]
        for k, q in (("p95", 0.95), ("p99", 0.99))
        if len(values) >= 1 / (1 - q)
    } | {"p50": statistics.median(values), "n": len(values)}


def proxy(folder, params):
    """Count actual PostgreSQL protocol bytes forwarded over an isolated local socket."""
    name = ".s.PGSQL." + params.get("port", "5432")
    host = params["host"]
    if not host.startswith("/"):
        raise ValueError("Use an explicitly disposable Unix socket")
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(folder / name))
    server.listen()
    totals = [0, 0]

    def forward():
        client, _ = server.accept()
        with server, client, socket.socket(socket.AF_UNIX) as upstream:
            upstream.connect(os.path.join(host, name))
            pair = (client, upstream)
            while True:
                for incoming in select.select(pair, [], [])[0]:
                    data = incoming.recv(65536)
                    if not data:
                        return
                    side = pair.index(incoming)
                    totals[side] += len(data)
                    pair[1 - side].sendall(data)

    threading.Thread(target=forward, daemon=True).start()
    params["host"] = str(folder)
    return totals


def run(folder, count, kind, repeats):
    connection = None
    provider = Provider(16)
    options = dict(subject_id="reader", search_mode="hybrid", embedding_provider=provider)
    report = {"backend": kind, "records": count}
    if kind == "postgres":
        import psycopg

        params = psycopg.conninfo.conninfo_to_dict(os.environ[ENV_PREFIX + "TEST_POSTGRES_DSN"])
        totals = proxy(folder, params)
        connection = psycopg.connect(**params, autocommit=True)
        schema = "bench_" + uuid4().hex
        connection.execute(f"CREATE SCHEMA {schema}")
        connection.execute(f"SET search_path={schema},public")
        storage = NativePostgresStorage(connection, tenant_id="test")
        storage.initialize()
        options["storage"] = storage
    else:
        options["workspace_dir"] = folder

    def point():
        return (
            provider.documents,
            provider.requests,
            provider.queries,
            *(totals if connection else []),
        )

    def record(i, revision=0):
        return MemoryRecord(str(i), f"Archive project item{i} revision{revision}", "first")

    items = [record(i) for i in range(count)]

    def run_step(label, callback, n=1):
        start = point()
        values = []
        for _ in range(n):
            elapsed, result = measure(callback)
            values.append(elapsed)
        counts = [(b - a) / n for a, b in zip(start, point())]
        report[label] = {"ms": stats(values) if n > 1 else elapsed, "per_operation": counts}
        return result

    def read():
        result = app.recall(
            f"project item{count // 2}",
            session_id="next",
            min_score=0.60,
            strict_min_score=True,
            include_preferences=False,
            include_notes=False,
        )
        assert result.selected_ids

    try:
        with ApplicationMemory.open(**options) as app:
            assert run_step("index", lambda: app.records.sync(items)).embedded == count
            assert run_step("retry", lambda: app.records.sync(items)).embedded == 0
            run_step("first", read)
            run_step("repeat", read, repeats)
            assert run_step("edit", lambda: app.records.sync([record(0, 1)])).embedded == 1
            assert run_step("delete", lambda: app.records.sync(deletes=["1"])).deleted == 1
            changes = [record(i, 2) for i in range(2, 2 + count // 10)]
            assert run_step("bulk", lambda: app.records.sync(changes)).embedded == len(changes)
            assert run_step("rebuild", lambda: app.records.sync(rebuild=True)).embedded == count - 1

        def worker():
            nonlocal app
            with ApplicationMemory.open(**options) as app:
                read()

        prior = provider.documents
        run_step("reopen", worker, 20)
        assert prior == provider.documents
        if connection:
            report["bytes"] = connection.execute(
                "SELECT pg_total_relation_size('native_memory_records')"
            ).fetchone()[0]
        else:
            report["bytes"] = (
                (folder / "subjects/reader/.application/records.sqlite3").stat().st_size
            )
        report["maxrss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return report
    finally:
        if connection:
            connection.execute(f"DROP SCHEMA {schema} CASCADE")
            connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("backend", choices=["sqlite", "postgres"])
    parser.add_argument("count", type=int)
    parser.add_argument("--repeats", type=int, default=100)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        print(json.dumps(run(Path(tmp), args.count, args.backend, args.repeats), indent=2))
