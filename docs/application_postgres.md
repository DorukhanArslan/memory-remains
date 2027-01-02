# Persist a subject workspace in PostgreSQL

For direct SQL retrieval, use [native PostgreSQL](native_postgres.md). That guide includes schema requirements and a reversible snapshot import. The instructions below cover the existing file adapter.

Use `PostgresStorage` when the application has a PostgreSQL connection and each request starts with an empty local filesystem. The adapter restores one authorized subject into a temporary directory. On a successful exit, it saves changed files and removes deleted files in the same transaction as any host writes made inside the block.

Install the SDK and optional driver with `python -m pip install 'memory-remains[postgres]==0.5.0'`. Use a synchronous psycopg 3 connection and a trusted schema on its search path. During deployment, run `initialize()` to create `application_memory_subjects` and `application_memory_files`. The adapter leaves the connection open.

```python
import os

import psycopg

from memory_remains.application import ApplicationMemory, PostgresStorage

# The host supplies both IDs after checking access.
tenant_id, subject_id = "team-1", "user-42"

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    storage = PostgresStorage(conn, tenant_id=tenant_id)
    storage.initialize()  # Run once during setup.

    with ApplicationMemory.open(storage=storage, subject_id=subject_id) as app:
        app.preferences.set("detail", "brief")
        app.remember("The garden is in Oslo.", reference_id="turn-7", session_id="first")
        # Host writes using conn here participate in the same transaction.

    with ApplicationMemory.open(storage=storage, subject_id=subject_id) as app:
        context = app.recall("Where is the garden?", session_id="second")
        assert context.selected_ids == ("turn-7",)
        assert app.preferences.get("detail") == "brief"
```

## Transaction boundaries

- `initialize()` and `workspace()` use `connection.transaction()`. With an idle connection each starts its own transaction. With an existing transaction each creates a savepoint. The caller controls the outer commit or rollback, including when an earlier statement implicitly started the transaction.
- Exceptions leaving the block roll back the transaction or savepoint. Close all subject handles before the workspace exits so pending Dreaming and application writes finish before the snapshot. The temporary directory is cleaned up on normal and exceptional exits.
- Use one connection per concurrent request. The transaction remains open for the block's duration. Keep long model calls outside the block where possible.
- At PostgreSQL's default read-committed isolation, two writers starting at the same revision cannot both publish. The loser gets `PostgresConflictError`, including on concurrent first writes. Higher isolation levels can raise database serialization errors. Read-only use leaves the revision unchanged. Reload and reapply only operations that are safe to repeat. A database rollback cannot undo external actions.

## Data and operational limits

The host supplies trusted, case-sensitive tenant and subject IDs of 1–255 ASCII letters, digits, underscores, hyphens or dots. A name made entirely of dots is invalid. Use the default `subjects/<subject_id>` directory layout. Restrict database and temporary-directory access to trusted code. Treat the database, replicas and backups as sensitive data.

| Saved with original modification time | Left out |
| --- | --- |
| `MEMORY.md`, `USER.md`, `PROACTIVE_PREFERENCES.md`, one `DREAMS.md` or `dreams.md` diary | Host transcripts, session catalogs, custom Markdown paths, logs and unrelated files |
| Dated daily notes and dated Light, REM and Deep reports | Locks, temporary files, external scheduler state |
| Short-term recall, phase signals, daily ingestion and consolidation preimages in `memory/.dreams/` | Separately configured provenance, origin and deletion ledgers |
| `.application/records.sqlite3` including its record text index | The core SQLite search index and its embedding cache |

Each request reads the saved files into memory. A change to the application database uploads that entire file. The core search index is rebuilt locally, so an embedding provider can incur repeated work. Measure request latency, transferred bytes and embedding costs for your subjects. This adapter provides no PostgreSQL-side search. For custom layouts or separate ledgers, arrange their persistence and removal with the host before relying on cross-request recovery or deletion.

## Test against a disposable database

Set `MEMORY_REMAINS_TEST_POSTGRES_DSN` to a test database where the role can create schemas. Run `python -m pytest -q tests/integration/test_application_postgres.py` with the extra installed. Each database test creates and drops a unique schema. Without the variable, the offline tests run and the database cases skip.
