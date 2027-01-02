# Changelog

## 0.5.0

### Added

- [Active Memory](docs/active_memory.md) follows the OpenClaw v2026.12.4 plugin. Enable it on the session runner for trusted note triggers and optional helper recall before prompt construction. The main model can search and read permitted sources independently.
- [Application memory](docs/application_memory.md) supports session-scoped access, authorized archive snapshots, batch updates and incremental embedding of records. Keyword search remains the default. Semantic and hybrid modes accept a host-supplied provider, including a local batch encoder.
- [Native PostgreSQL storage](docs/native_postgres.md) keeps a tenant-scoped search index in SQL. It supports full-text retrieval and optional pgvector search. The existing file snapshot adapter remains available.
- [Preference revisions](docs/preference_lifecycle.md) can cite approved source records. Review and patch individual settings, preview cascading deletion with `forget_many(..., dry_run=True)` and retire linked claims. The host remains responsible for its transcript and untracked copies.
- Staged subject updates support rollback on a failed host update. Per-turn counters expose recall and promotion counts without retaining event text.

### Privacy and reliability

- [Private sessions](docs/private_sessions.md) block memory work before summary generation, indexing and deferred callbacks. Authorized archive retrieval rechecks access before embedding and before returning selected records.
- An encoder refusal or malformed response stops authorized retrieval even when keyword fallback is enabled. Search providers that wrap the batch adapter preserve its refusal signals.
- A non-cascading deletion preview reports the same IDs as removal even if the source session became private. Private sessions cannot run either operation.
- The test suite now exercises real partial writes, permission failures, fixed path vectors and SQLite expression limits across platforms.

### Upgrading from 0.4.0

Back up the full subject workspace and stop old writers. The first modern write extends the local record schema. Earlier preferences and records do not gain source links automatically. Review historical summaries and independent note or preference access before enabling the new paths. Use the [upgrade checklist](docs/application_memory.md#upgrade-from-040) and [PostgreSQL migration guide](docs/native_postgres.md#migrate-a-040-snapshot) for rollout and rollback.

## 0.4.0

- [Application memory](docs/application_memory.md) adds an opt-in Python API for storing approved records with external IDs, preparing authorized context within a token budget, measuring retrieval and selection, and reviewing extracted preferences. Existing core entry points, Markdown chunking, search ranking and Dreaming rules are unchanged.
- The optional [PostgreSQL adapter](docs/application_postgres.md) restores and publishes subject files under a tenant-scoped revision check. Install the `postgres` extra for this integration.

## 0.3.0

Save and recall a preference in a few lines of Python. The [four starter examples](docs/integrations/README.md) cover local scripts, OpenAI-compatible chat, LangGraph and FastAPI. Each has an offline path.

### Upgrading from 0.2.0

- Import the SDK as `memory_remains`. The original `memory_core` import still works.
- New workspaces use `.memory-remains`. Existing workspaces keep using `.memory-core` without moving files.
- Use `MEMORY_REMAINS_NOTEBOOK_DIR` for the console. The original `MEMORY_CORE_NOTEBOOK_DIR` setting remains a fallback.
- When you [change a preference](docs/usage.md#change-a-preference), automatic workspace prompts and refreshed search results omit superseded directives. The root `USER.md` keeps the history and observation dates.

### Scheduling and consolidation

- Scheduled Dreaming sweeps can [read live SQLite transcripts](docs/session_backfill.md#supply-live-transcripts-to-a-scheduled-sweep) without a JSONL export. Bind the host’s `MemorySessionCatalog` to each authorized `SessionCorpusEntry` with `transcript_source="sqlite"`. The catalog checks ownership, deletion status and eligibility before reading events. [#243](https://github.com/DorukhanArslan/memory-remains/pull/243)
- [`maintain_session_backfill()`](docs/session_backfill.md#maintain-historical-diary-blocks-and-grounded-evidence) previews changes across the workspace. Use `diary_mode="dedupe"` to remove duplicate historical diary blocks or `prune_grounded=True` to prune eligible claims with no live evidence. Pass the reviewed plan as `apply=preview`. The SDK rechecks it under the workspace lock and protects live evidence and artifacts covered by batch receipts. [#246](https://github.com/DorukhanArslan/memory-remains/pull/246)
- Schedule session checks with `HostKit.heartbeat_scheduler()`. By default, checks wait for the agent to be idle. Set `active_hours` to limit when they run.
- Keep pending checks across restarts and record each result in the session job history. Scheduled checks can deliver the same alert again. Return `NO_REPLY` to stay silent.
- Set `dreaming=True` on `SubjectMemory.open()`, `Memory.from_workspace()` or `HostKit.open()` to run Light, REM and Deep in the background. A context manager or `close()` finishes queued work at shutdown.
- Hosts that supply a model for managed Dreaming can set the diary request timeout with `ManagedDreamingOptions(narrative_timeout_seconds=180)`. The default stays at 60 seconds.
- Canceled consolidation preserves source sessions if another publisher adopts them or the ledger changes. WAL ledgers with multiple hard links refuse reservations. Origin and forgotten-session filters accept selections larger than SQLite's parameter limit. See [consolidation and ledger ownership](docs/usage.md).
- Archiving a dreaming source now removes its short-term recall entries and phase signals when no live source remains. If cleanup fails, the archive stays available and the repair report includes a warning.
- Dreaming and Forget stop before using a damaged workspace trust record. Other workspaces stay available. Observed writes preserve corrupted records for repair, and a canceled write leaves later ownership intact. See [host memory trust](docs/host_kit.md).
- Live Dreaming imports skip transcripts with conflicting agent ownership. A session forgotten during a scan stays out of the session corpus and recall records. New imports distinguish sessions that share an export filename, so forgetting one keeps the other intact.
- Dreaming recognizes user and assistant turns behind a byte order mark in daily notes. New claim keys and promoted text follow OpenClaw’s whitespace rules. Unicode separators within a line no longer shift the cited line numbers.
- Dreaming checks the full filename before recording a short-term recall. A dated directory or a session transcript with a backup extension no longer qualifies. Light and REM preserve the first matching entry’s peak score and query history when grouping duplicates.

### Session privacy, deletion and recovery

- [Private sessions](docs/private_sessions.md) stay out of durable host runners. Incognito searches skip recall recording and observer events with either Dreaming option.
- Forget previews and completed reports expose workspace paths and original byte ranges in `report.byte_ranges`. Use `report.to_json(include_byte_ranges=True)` to include them in JSON. The default JSON format stays unchanged.
- Repeating a completed Forget leaves the index revisions, rebuild flag and retained embedding cache unchanged. After an interruption, a retry keeps clean search results published when the workspace reopened. Indented examples following nested lists and HTML blocks stay intact in notes and backups.
- Forgotten sessions stay out of search when the SDK reopens or rebuilds an index from a host catalog. The index records the session that owns each archive so a concurrent refresh or restart preserves the right rows. Forget accepts retries with a different capitalization of the same agent name. The original transcripts stay in the catalog. If your origins ledger uses a separate database, pass its `revision_fence` whenever you open the reader.
- After an interrupted session archive, a new session can reuse the same file path without inheriting the old recall counts or dreaming signals. Repair preserves the new session and unrelated notes.
- Forget now preserves adjacent notes in Markdown files and their stored backups. An empty session label ends the preceding section. After a plain session label, indent list items that belong to that session. A top-level item starts a separate entry.
- Forget now preserves neighboring items in nested numbered lists, in both Markdown notes and stored backups. This covers lists numbered with `1.` or `1)`.
- Forget preserves malformed UTF-8 bytes in surviving notes and session corpus rows. It also detects edits that would look identical after decoding with replacement characters.
- Forget keeps shared quotations attributed to another session by a heading, a `Session ID:` label or a parent list item. A bracketed citation such as `[other:target]` also protects the other agent's copy when both agents use the same session ID.
- Forget preserves lines that cite an unselected session, including references like `main:other`, even if they quote the selected session verbatim. This applies to notes, stored backups and the session corpus. A heading indented by up to three spaces ends a plain session block. Markdown code examples also stay intact.
- Forget preserves unrelated JSON bytes in backups, including escaped text and precise numbers. Forget and backup rotation now reject duplicate object keys and raise `MemoryWriteConflictError` when another writer changes a backup after it was read.

### Indexing and search

- Use [`MemoryConfig.index_extra_paths`](docs/optional_search.md#keep-discovery-reading-and-indexing-separate) to index and watch additional Markdown files or directories filtered by glob patterns. Only include text the agent may search and your embedding provider may receive. Full-file access through `memory_get` stays separate. Rebuild the index after changing roots or patterns. [#247](https://github.com/DorukhanArslan/memory-remains/pull/247)
- Keyword search now follows OpenClaw's Unicode rules for word and filename matches. Searching for `iris` no longer gives `ıris.md` or `İris.md` an extra filename boost.
- Search indexing checks for files removed or replaced during reads. Saving the same text during indexing now preserves the final file size and observation time. [Refresh notes during an edit](docs/usage.md#refresh-notes-during-an-edit)
- Opening a retired OpenClaw SQLite index now stops before the SDK adds tables or rebuilds its chunks. The error identifies the migration version. Earlier seven-column Python SDK indexes remain supported.
- The SDK preserves incompatible SQLite source tables and reports the mismatch before indexing or forgetting. Reordered source and chunk columns now receive the right values. Refresh refuses to discard extra writable chunk fields.
- A watched keyword index finishes settled renames and deletions queued behind an active publication during shutdown. [Watcher lifecycle](docs/host_kit.md#close-a-watched-index)

## 0.2.0

Install `memory-remains` and import `memory_core`. Existing workspaces keep their `.memory-core` state directory.

- Save Markdown notes and search a SQLite index by keyword, vector or hybrid score. Results include source lines. Deleting a note during refresh keeps it out of the rebuilt index.
- Reopen session history, recover an interrupted turn and replay compaction checkpoints. A tool call in replay cannot run the tool again.
- Flush daily notes before compaction. Retry a failed or interrupted write without adding the same line twice.
- Schedule ordinary heartbeat jobs, record their outcomes and manage event-conditioned reminders. People who share an agent can list and cancel its reminders. By default, a reminder fires only for its creator.
- Filter project memory by caller and source. Keep registered tool secrets masked across provider requests and reopened history.
- Connect a Python host loop, LangGraph or a streaming application. Python 3.11 and 3.12 are covered by package CI.

[Usage guides](docs/README.md) · [OpenClaw v2026.12.4 comparison](docs/openclaw-2026-12-4.md)
