# Native PostgreSQL memory

Use `NativePostgresStorage` for short-lived application workers that share a PostgreSQL database. It keeps the text index, reference IDs, source links, embeddings, deletion fences and core note chunks in SQL. The default local backend and the [0.4.0 snapshot adapter](application_postgres.md) remain available.

| Choice | Persistent index | Per-request behavior |
| --- | --- | --- |
| `workspace_dir=...` | Local SQLite | Reuse the subject directory on a durable host |
| `storage=PostgresStorage(...)` | Snapshot of the application sidecar | Restore the subject files and run local search |
| `storage=NativePostgresStorage(...)` | PostgreSQL full text and optional pgvector | Read scoped candidates and the requested profile, fetch core files as needed |

## Install once

From this checkout run `python -m pip install -e '.[postgres]'`. The extra provides synchronous psycopg 3. SQLite users need neither a PostgreSQL client nor a server. The verified configuration is PostgreSQL 16.2, UTF-8, psycopg 3 and pgvector 0.6.2 on arm64 macOS. Other server and extension versions were not qualified in this run.

1. Use a dedicated database or trusted schema. The deployment role needs schema creation or ownership, permission to create and alter its tables, sequences and indexes, and access to the extension schema. Avoid granting untrusted users creation rights anywhere on the search path.
2. For semantic or hybrid search, ask the database administrator to install pgvector on the server and run `CREATE EXTENSION IF NOT EXISTS vector;` in the target database. Skip this step for keyword search. The SDK never installs extensions itself.
3. Configure a trusted search path with the application schema first and the extension schema visible. Run `initialize()` during deployment and again on upgrades, including after adding pgvector to a keyword-only deployment. It serializes installation, applies the outstanding schema revisions in one transaction and rejects unknown future revisions.
4. Give the request role schema `USAGE`, `SELECT` on `native_memory_schema`, `SELECT, INSERT, UPDATE, DELETE` on `native_memory_subjects`, `native_memory_records`, `native_memory_files`, `native_memory_evictions` and `native_memory_forgotten`, and `USAGE` on `native_memory_records_seq_seq`. It also needs access to the vector type, operators and functions for vector search. Keep schema changes and snapshot migration with the deployment role.

Schema revision 3 retains IDs and source links when a host evicts an intermediate record. This lets a later cascade reach published notes and profile values without retaining evicted text or vectors.

After configuring the connection search path, the deployment and request paths can use the same storage class.

```python
import os
import psycopg

from memory_remains.application import ApplicationMemory, NativePostgresStorage

with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
    storage = NativePostgresStorage(connection, tenant_id="team")
    storage.initialize()  # Deployment only.

with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
    storage = NativePostgresStorage(connection, tenant_id="team")
    with ApplicationMemory.open(storage=storage, subject_id="alex") as app:
        app.remember("My project is Snowdrop.", reference_id="turn-1", session_id="first")
        messages = app.recall("Which project?", session_id="second").messages
```

For a complete offline chatbot, use a **disposable** database with permission to create a schema. Set `MEMORY_REMAINS_TEST_POSTGRES_DSN` and run `python -m examples.native_postgres_chatbot`. The [example](../examples/native_postgres_chatbot.py) creates a random schema, reopens a connection for each turn, uses the same message ID for two subjects, checks a private session and drops its schema. It needs no model key or extension.

## Indexing and authorization

Pass an ordinary SDK embedding provider and `search_mode="hybrid"` or `"semantic"` to `ApplicationMemory.open`. Keyword mode is the default. A vector request without pgvector raises `PostgresCapabilityError`. To opt into a PostgreSQL keyword fallback for unavailable embeddings, use `embedding_fallback="keyword"`. Database failures propagate. The native adapter never switches to SQLite search.

Use `app.records.sync(records, deletes=..., allowed_ids=..., resolver=...)` to populate the index in advance. Repeated syncs preserve unmodified rows and their vectors. A changed body clears its old embedding in the same SQL upsert. Updating session or metadata alone retains the vector. Provider identity changes cause eligible rows to be re-embedded. Use `app.records.sync(rebuild=True)` to rebuild the scoped text index and refresh eligible vectors. Rebuilding the text index reads the subject's bodies in batches of 256 to reapply Unicode normalization. A first semantic read may also fetch and embed pending records. Subsequent queries fetch only missing or stale vectors' source text and bounded SQL candidates. Large batches and a cold index can still require substantial worker memory. Supply a narrow `allowed_ids` scope when possible, especially if a resolver persistently denies much of the archive.

The host authenticates tenant, subject, session and allowed IDs. Use distinct subject IDs for distinct users within a tenant. Every key and read includes tenant and subject, and the records and core-note corpora are separate. A trusted database role can still read other rows with arbitrary SQL. Add deployment-level controls if callers can execute SQL directly. A privilege revocation should also update the next request's authorization inputs. Use `app.forget(reference_id=..., cascade=True)` to remove tracked data and prevent replay. Retain opaque reference IDs for the deletion fence. Manage external transcripts, older snapshots, logs and backups separately.

### Core files

`app.subject.memory.curator()` writes core documents. The adapter runs the SDK Markdown chunker and stores searchable chunks with their original paths and line spans. `app.subject.memory.search(query, corpus="memory")` uses native SQL. The existing search tool handles presentation and citations. Native indexing covers `MEMORY.md`, active `USER.md` directives and dated daily notes. Application records stay independent unless explicitly published. Profile content remains available for keyword search without sending it to the embedding provider. Use `include_notes=True` when a semantic or hybrid application recall should also search core notes. Scope-restricted requests also require explicit approval of independent sources.

Ordinary SQL recall creates no Markdown adapter files and builds no local search database. A private temporary directory exists for the core file APIs. Profile reads use SQL directly. Explicit file reads and curated edits materialize the requested files. Dreaming and cascading core cleanup require the subject's durable core files and can transfer those files in full. Use a separate maintenance worker for those operations on large archives. The native adapter does not ingest a host session catalog, custom paths, or arbitrary local directory changes. Use the application records API for host transcripts. Core citations and hybrid ranking are shared, while exact-path boosts, extra index roots and project or time-based adjustments from the full SQLite manager remain outside this adapter.

## Transactions, pools and conflicts

- Check out one synchronous psycopg 3 connection per active request. Pass the checked-out connection, leave the block before returning it, and create a fresh storage instance on the next checkout. For psycopg pool support install `psycopg-pool` separately and use `with pool.connection() as connection:`. Initialize the schema outside the request path. A transaction-local search path is useful with pooled connections.
- The host owns connection lifetime. An idle connection starts a transaction for the workspace. An existing transaction gets a savepoint, so an outer rollback also undoes the workspace. Exceptions escaping the block roll back all its SQL changes, including writes made by the host using the same connection. Let operation failures escape this block when the whole request must be atomic. External calls cannot be rolled back.
- Each write claims a transaction-scoped advisory lock and checks the subject revision. Concurrent or stale writers raise `PostgresConflictError` at read committed, including first writers. Reads use the connection's isolation level. Higher isolation levels may raise PostgreSQL serialization errors. Reload with a new workspace and retry idempotent requests. Apply the same rule to lazy embedding writes. Keep slow response generation outside the transaction and set connection or role timeouts appropriate to the deployment.
- Keep credentials, stored vectors, source text, identifiers and backups private. SQL-side predicates isolate SDK requests. There is no automatic database role provisioning or row-level security policy.

## Migrate a 0.4.0 snapshot

Run the migration on the same trusted schema as the old `PostgresStorage` tables. Take a backup and pause application writes for the cutover. The deployment role needs read access to both old tables and row-lock privileges on the snapshot subject. Use the same tenant and subject IDs as the original host.

```python
with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
    storage = NativePostgresStorage(connection, tenant_id="team")
    storage.initialize()
    preview = storage.migrate_snapshot("alex")  # Defaults to dry_run=True.
    print(preview.records, preview.files, preview.chunks)
    report = storage.migrate_snapshot("alex", dry_run=False)
    rollback_token = report.migration_id
```

The preview locks the snapshot revision for the transaction, checks the SQLite sidecar and counts candidate records, durable files, chunks and deletion fences. It performs no native writes. Import requires an empty native subject. It reads the trusted sidecar once, imports records in order with their IDs and metadata, copies durable file bytes and timestamps, and regenerates the core text index. It preserves active source links and forgotten identifiers from newer compatible snapshots. It verifies stored rows, ordering, chunks, files and deletion fences before returning the token. No SQLite search blob is stored in the native tables. Vector caches are rebuilt on authorized sync or first use.

Before enabling writes, check representative keyword reads. Keep the returned UUID secure. To discard an unchanged import, use the same tenant and `storage.rollback_migration("alex", rollback_token)` within a transaction, then reopen the original snapshot adapter. Rollback refuses mismatched tokens and changed source or target revisions. Even a lazy vector write advances the target revision. Once writes resume, reconcile later changes and deletions before switching back. The original snapshot remains available until the host retires it under its data retention policy.

## PostgreSQL ranking and measured plans

The pinned OpenClaw [memory manager](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-postgres.ts) already had `searchPostgresMemoryKeyword`, `calibrateTextRank` and `searchPostgresMemoryVector`. [Publication](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-publication-postgres.ts) and [staged reindexing](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-postgres-reindex.ts) used revision checks. Its [path expressions](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/packages/memory-host-sdk/src/host/memory-path-postgres.ts) support file-name ranking. The previous [main comparison](https://github.com/openclaw/openclaw/blob/a4ebea809efcf45f90271b2f81104c665d8d1482/extensions/memory-core/src/memory/manager-search-postgres.ts) and the [initial main check](https://github.com/openclaw/openclaw/blob/6ef1e0488eaefbdeed1bdefb5e54bc558b3531b3/extensions/memory-core/src/memory/manager-search-postgres.ts) retain the calibration. The [latest checked manager](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory/manager-search-postgres.ts) was byte-identical to the initial main check. SQL-backed search was outside the original Python port. The scoped external-record API and snapshot migration are SDK additions.

This adapter uses `to_tsvector('simple', ...)`, GIN, literal search terms, optional prefix matching and unnormalized `ts_rank`. Python applies Unicode case folding and combining-mark removal symmetrically for indexing and lookup. This avoids requiring `unaccent`. The optional upstream trigram tokenizer and `pg_trgm` are not used. The shared ranker receives `r / (r + 0.0027)` for the retained lexical candidates. Upstream fitted this coefficient to 28,100 earlier body scores. Those training samples were unavailable here.

In the [measured fixture](native_postgres_plans.json), each of 10,000 documents contained a shared term and one unique identifier. A single occurrence of either term gave a raw frequency rank of 0.060793. Calibration raised its text score to 0.957475, allowing an exact rare keyword to contribute about 0.287 of the default 0.3 text weight. With uncalibrated rank it would contribute only 0.018. We retained the shared calibration for that reason. The ubiquitous keyword got the same score, whereas SQLite BM25 gave 0.000001 for the common term and 0.898009 for the rare one. Strict thresholds cannot correct this absence of inverse document frequency. Measure your own negative queries and use scope, focused matching or a vector floor where appropriate.

The benchmark ran the isolated `calibrateTextRank` function from each of those four TypeScript revisions using Node 25.2.1 with a small SQL template adapter. PostgreSQL evaluated the resulting expressions. All four agreed with Python within 1e-8 on four inputs. This comparison covers one scoring function. It does not exercise an OpenClaw deployment or its complete search pipeline.

| SQL operation | Plan for one subject | Returned | Execution ms |
| --- | --- | ---: | ---: |
| Unique identifier | GIN bitmap index scan | 1 | 0.024 |
| Shared keyword | Sequential scan, 10,000 matches | 20 | 9.194 |
| Most recent | B-tree on scope and sequence | 20 | 0.022 |
| Exact cosine | Sequential scan, 10,000 vectors | 20 | 4.355 |
| Cosine restricted to two IDs | Composite primary key | 2 | 0.017 |

These are individual warm `EXPLAIN (ANALYZE, BUFFERS)` executions after `VACUUM ANALYZE`, with 16-dimensional deterministic vectors on a disposable local database. The GIN text index occupied 2,891,776 bytes. The SQL plan excludes provider work, network transfer, opening a subject and prompt assembly. Exact cosine uses pgvector's `<=>` operator. It avoids approximate index under-retrieval after authorization filters, at the cost of linear work for broad vector searches. There is no HNSW or IVFFlat index. Profile larger workloads before deployment.

To reproduce, use a disposable database with `vector` in `public` and set `MEMORY_REMAINS_TEST_POSTGRES_DSN`. The optional upstream arguments point at trusted source trees named for their commit prefixes.

```sh
python -m pytest -q tests/integration/test_native_postgres.py tests/integration/test_record_forget.py
python -m examples.native_postgres_chatbot
PYTHONPATH=. python scripts/benchmark_native_postgres.py --records 10000 \
  --upstream /path/to/ba32dcf --upstream /path/to/a4ebea8 --upstream /path/to/6ef1e04 --upstream /path/to/4f2593a
```
