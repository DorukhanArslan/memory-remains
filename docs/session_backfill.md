# Backfill trusted session history

If another host already imported these sessions into Markdown, [check workspace visibility](workspace_migration.md) first. A file can remain searchable after a session is forgotten.

Use `memory_remains.consolidation.run_session_backfill` to preview a slice of history, write a grounded REM diary or import an interval for one agent. Use `execute_session_backfill_batch` when the host schedules each batch separately. Existing installations keep their scheduler and retention settings. Upgrading performs no migration and starts no import.

Session ingestion and backfill now check each message for pasted transcript turns before joining lines or wrapping long text. A message containing a separate line such as `> User: quoted text` is skipped as a whole, including in diary previews and grounded recall. Ordinary inline mentions remain eligible. This filter leaves the original transcript and ordinary session search unchanged. It does not remove older imports.

## Prepare the live session corpus

For live ingestion, `ingest_session_transcript_signals()` appends to `memory/.dreams/session-corpus/YYYY-MM-DD.txt`. `Memory.from_workspace()` resolves the workspace path when it creates the default configuration. If you supply your own `MemoryConfig`, set `workspace_dir` to the physical path of the intended workspace.

The writer refuses symbolic links anywhere along the supplied destination path, including the workspace and its ancestors. An existing corpus file must be a regular file with one link. The writer preserves its permissions and requests modes `0700` for new directories and `0600` for new files.

The append requires descriptor-relative `open`, `stat` and `mkdir`, directory opens with `O_DIRECTORY`, and link checks with `O_NOFOLLOW` and `follow_symlinks=False`. We verified this path on Linux x86-64 with Python 3.12.14. The SDK stops the append if the host lacks these operations.

If a link is refused, preserve the original and have the workspace owner provide an independent file at the intended path. If a write was interrupted, check the last rows before retrying. An append can leave partial output.

## Connect the host catalog

Use the workspace's existing `MemoryConfig` and `MemoryEntryOriginLedger` so the operation can honor Forget. Supply a trusted host provider. Only the host can authenticate session ownership and the sender of each turn. Keep this API out of model-facing tools.

* `sessions(agent_id)` returns `SessionHistorySource(entry, private, deleted, metadata)` rows. Each `SessionCorpusEntry` must identify the agent, session ID, session key, interactive kind, active or retained status and canonical file or SQLite source. Supply explicit visibility facts and the metadata needed by the optional `SessionAdmissionPolicy`.
* `read(entry)` returns `SessionHistoryTranscript(events, mtime_ms, size)` with authenticated event records in original order. File entries require a direct absolute path ending in the canonical `agents/<agent>/sessions/<session-id>.jsonl` path. The SDK reads only through this callback. It does not open host path strings or confer trust on arbitrary exported JSONL.
* Keep callbacks read-only and provide a stable snapshot throughout the operation. The SDK can enumerate the catalog repeatedly, including under the workspace lock. Update the catalog revision in `entry.updated_at_ms` when a transcript changes. Resolve reset boundaries in the host before returning a snapshot. An unresolved reset stops publication.
* Private, deleted, forgotten, incognito, generated, foreign and noninteractive sessions are excluded before transcript reads. Only owner messages and replies in trusted turns qualify. The normal SDK redaction runs before any optional `redact_text` callback.

## Preview and apply

For a host that supplies `list_authorized_sessions` and `read_authorized_snapshot`, start with a preview.

```python
from memory_remains.consolidation import (
    SessionBackfillProvider,
    SessionBackfillInterrupted,
    execute_session_backfill_batch,
    rollback_session_backfill_batch,
    run_session_backfill,
)

request = dict(
    config=config,
    ledger=ledger,
    provider=SessionBackfillProvider(list_authorized_sessions, read_authorized_snapshot),
    now_ms=now_ms,
    timezone="UTC",
    from_day="2026-01-01",
    to_day="2026-01-31",
    limit_days=7,
)
preview = execute_session_backfill_batch(**request)
print(preview.days, preview.candidate_count, preview.has_more)
```

Dates are inclusive calendar days in the selected timezone. The optional positive integer day limit defaults to 92 **per batch**. Each batch selects at most 240 messages, with a per-source allowance of 12 to 80 depending on the number of sources. The host should bound the source catalog and transcript sizes. Ordering by observation time requires scanning each supplied snapshot, even for a small output batch.

A preview returns day counts without excerpts or session identifiers and writes no workspace state. It reserves no future work. Applying scans the current sources again and checks shared state before writing.

```python
result = execute_session_backfill_batch(**request, apply=True)
if result.batch_id:
    save_batch_id(result.batch_id)  # Host-owned operation log
```

Use `has_more` to decide whether to request another batch. Repeating an import after the range is exhausted writes nothing. A committed batch stores marker-linked diary blocks, dated corpus lines, grounded claims, their session origins and the ingestion cursor. A shared claim may represent several source sessions. The SDK refuses to evict other history, merge into an existing daily claim or silently reset legacy state.

## Import the full interval

To continue automatically, pass `apply=True` to `run_session_backfill`. Each round rechecks the catalog and snapshot against the latest committed checkpoint. The date bounds stay fixed so a partially imported day can continue in the next batch. A skipped earlier day may keep the line cursor in place while the set of processed messages grows.

```python
try:
    run = run_session_backfill(
        **request,
        apply=True,
        max_batches=100,
        on_batch=lambda batch: save_batch_id(batch.batch_id),
    )
except SessionBackfillInterrupted as error:
    print(error.completed.batch_ids, error.batch_id)
    raise
print(run.days, run.batch_count, run.staged_entries, run.written_diary_entries)
```

`run.batches` preserves execution order. `run.days` sums candidate counts for each date. `run.batch_ids` includes only committed publications. The optional `on_batch` callback runs after each commit with both locks released.

The safety ceiling defaults to 10,000 batches and can be lowered. If more work remains at the ceiling, progress stalls, the callback fails or a later batch fails, `SessionBackfillInterrupted.completed` retains the earlier results. A pending publication has a separate `batch_id` for recovery. Resolve it before retrying. Retry with the same date interval to resume from the checkpoint. To undo the run, reverse the completed IDs after recovering any pending publication. A failed callback leaves its batch committed.

## Write a grounded REM diary

`run_session_backfill(**request, rem=True)` processes one bounded batch even when `has_more` is true. It writes a deterministic summary of admitted, redacted turns to the dream diary. It calls no model. The ledger retains the source sessions for each item, including references beyond the displayed citations. A new diary insertion has a rollback receipt. An identical repeat writes nothing.

The diary uses the pinned OpenClaw scoring rules with three citation safeguards for selective Forget. A single source keeps its exact spelling, including underscores and the `#L` line separator. Combined summaries cite virtual transcript rows without embedding competing session paths. Aggregate reflections cite the rows that triggered the inference, including contributors outside the top three summary rows. The virtual `memory/YYYY-MM-DD.md` references describe the selected batch and create no daily Markdown file.

REM leaves the corpus, recall claims, ingestion cursor and processed message hashes untouched. A later apply can still import those messages. Both entry points reject combining `rem=True` and `apply=True`. Omit both flags for a read-only, single-batch preview.

## Reuse a day after Forget

A selective Forget keeps surviving corpus citations aligned. A repeat import skips forgotten sessions and can append new records for that day. If no text remains, Forget removes the corpus file. An independent claim may still cite that date when its owner differs or cannot be established. In that case, reusing the absent or empty file could assign the old citation to a new session. The batch importer raises `SessionBackfillConflict` and live session ingestion raises `MemoryWriteConflictError`. Review that claim and its origin with the host before reusing the date. Forget does not grant permission to erase another owner's claim.

## Recover a batch

To undo a completed import, pass its recorded ID to `rollback_session_backfill_batch(config=config, ledger=ledger, batch_id=result.batch_id)`. Undo dependent batches newest first. Repeating a completed rollback returns `False`. The same interval can then be imported again.

A write can be interrupted after some files have changed. Keep the workspace and ledger together. The next batch attempt raises `SessionBackfillConflict` with a `batch_id` when an interrupted receipt is present. After the workspace lease is released or expires, use that ID for explicit rollback. An interrupted rollback can be repeated. Its pending receipt also records digests of host edits that will survive removal of the imported text. The receipt directory under `memory/.dreams/session-backfill/` contains ownership digests, ranges and cursor metadata. It contains no transcript backup.

Rollback checks all targets before changing any. The SDK checks retained promotion markers in live Markdown, the surviving diary and consolidation backups before releasing lineage. Shared JSON numbers that cannot round-trip without precision loss stop the operation before publication. If someone edited the owned text, added a dependent citation or phase signal, promoted a claim or changed the affected cursor, preserve the files and reconcile the conflict before retrying. Keep custom indexes consistent with the host's source policy. Default workspace discovery excludes the root dream diary and the internal text and JSON stores. Indexed promotion markers prevent removal of their lineage.

## Recover a missing historical receipt

Use `recover_legacy_session_backfill_batch` only for a completed, SDK-compatible historical apply with a missing receipt. First check the host log for a usable batch ID. If a publication is pending, resolve that interruption before recovering any other batch. A missing receipt alone cannot establish which messages, cursor offsets or diary bytes the import owned.

The host must authenticate the original transcript snapshots, authorized catalog, import time, date window, timezone, admission policy and redaction rules. Supply the raw file bytes from **immediately before that single batch**. The baseline covers the ingestion checkpoint, dream diary, short-term recall store and every affected dated corpus file. A value of `None` asserts that the file was absent. An empty file is `b""`. If a file's history is unknown, stop and reconcile it with the owner. Keep these private inputs out of logs and model-facing tools.

For example, suppose the host's backup shows an existing diary and checkpoint, no recall store and no corpus file for the only selected date. Here `original_request` has the same fields as `request` above, with the original `now_ms`, an authenticated historical provider and that batch's selection options.

```python
from memory_remains.consolidation import (
    SessionBackfillBaseline,
    recover_legacy_session_backfill_batch,
)

baseline = SessionBackfillBaseline(
    agent_id=config.agent_id,
    checkpoint=checkpoint_before,
    diary=diary_before,
    recall=None,
    corpus={"2026-01-01": None},
)
batch_id = recover_legacy_session_backfill_batch(**original_request, baseline=baseline)
save_batch_id(batch_id)
```

Recovery replays the selection in memory, verifies its insertions, claims, session origins and checkpoint against the current workspace, and publishes only the rollback receipt. The receipt contains no transcript or file backup. Repeating recovery against unchanged inputs returns the same ID. An existing ordinary receipt takes precedence. An ambiguous owner, changed evidence, indexed marker, forgotten session or dependent batch stops recovery.

To undo the verified import, call `rollback_session_backfill_batch(config=config, ledger=ledger, batch_id=batch_id)`. Roll back dependent batches newest first. Recovery can preserve later live hashes following an exact historical prefix. A later backfill receipt in the same scope must be handled first. The SDK also checks a cursor held in place by an earlier excluded day. It never clears a whole agent or archive namespace. After rollback, preview the interval before applying it again.

General diary cleanup, independent evidence pruning, cross-agent imports and arbitrary archives remain outside this recovery operation.

## Maintain historical diary blocks and grounded evidence

For a workspace you administer, use `maintain_session_backfill` to preview a cleanup independently of any batch receipt. The scope is the **whole workspace**, including historical REM and session imports. To undo one batch, use its receipt instead. Resolve an interrupted batch first. The SDK refuses maintenance that would remove a receipted claim or change the verified bytes at a receipted diary offset.

```python
from memory_remains.consolidation import maintain_session_backfill

request = dict(config=config, diary_mode="remove", prune_grounded=True)
preview = maintain_session_backfill(**request)
print(preview.diary_removed, preview.grounded_removed, preview.signals_removed)

# After reviewing the scope and counts, pass the exact preview with the same request.
maintain_session_backfill(**request, apply=preview)
```

Omit `diary_mode` to leave the diary alone. Choose one of the following operations for the managed section of the selected `DREAMS.md` or `dreams.md`.

| Mode | Effect |
| --- | --- |
| `remove` | Strip recognized historical blocks. An absent diary stays absent. |
| `replace` | Remove recognized historical blocks and write the supplied entries in order. |
| `preserve` | Keep existing blocks and append only new date and body fingerprints. |
| `dedupe` | Keep the first copy of a repeated historical fingerprint with the same lineage, or an exact duplicate of a dated narrative. |

For `replace` and `preserve`, pass plain host-owned entries such as `entries=[{"isoDay": "2026-04-05", "sourcePath": "memory/2026-04-05.md", "bodyLines": ["Reviewed the garden plan."]}]`. The source path is optional. Reserve the entire marked block for generated text through the next separator or section end. Keep handwritten notes in separate blocks. Import session content through the authorized batch API so that origin and deletion checks still apply. A malformed section, invalid UTF-8 or a session line that no longer matches its promotion marker stops the edit.

Grounded pruning is off by default. With `prune_grounded=True`, a candidate needs a positive grounded count, explicit zero daily and recall counts, and no contrary live evidence such as an interactive query hash. A successful prune also removes associated phase signals and orphaned ranking signals. With no qualifying claims both stores remain untouched. This operation leaves the origins ledger, receipts, transcript corpus and ingestion cursors intact. It does not make old transcripts eligible for replay. Hosts with custom indexes should refresh affected artifacts.

Preview does not write. Applying rechecks the selected bytes under the workspace lock and serializes checked file publications. Each file is atomic. A storage failure may commit a prefix of the changes. Phase signals are published before recall so that a failed recall write leaves the claims available for retry. After a failure or concurrent edit, inspect a fresh preview before applying any remaining work.

## Supply live transcripts to a scheduled sweep

For live ingestion, pass a trusted `corpus_entries(agent_id)` provider through `DreamingIngestion`. Enumerate the caller's authorized active sessions. Return only interactive sessions eligible for this workspace. The host remains responsible for private sessions, deleted files, sender identity and a stable export while the sweep runs.

For a live SQLite session, bind the host's existing `MemorySessionCatalog` to each authorized row. The session key can serve as the logical filename. No JSONL export is needed.

```python
from memory_remains.consolidation import SessionCorpusEntry


def live_entry(catalog, key, session_id):
    return SessionCorpusEntry(
        agent_id=catalog.agent_id, session_id=session_id, session_key=key,
        session_file=key, transcript_source="sqlite", catalog=catalog,
        store_path=str(catalog.store_path),
    )
```

The catalog checks current ownership, deletion markers and admission metadata before reading events. A complete checkpoint can skip projection when the catalog revision, activity time and byte count match. Partial scans validate the content prefix on the next sweep. The checkpoint stores an opaque revision and uses the activity time for undated messages. A missing active window drops its cursor. If the database is unavailable or changes during projection, retry the sweep with the same listing. Publication briefly reserves each contributing catalog's SQLite writer slot to order the corpus append against deletions and rotations.

Without a bound catalog, live ingestion still reads a materialized JSONL file, including when `transcript_source="sqlite"` selects a SQLite session's logical scope. Publish a current file with a changed modification time or size when the source changes. The SDK never opens a database from `store_path` alone. [Historical backfill](#connect-the-host-catalog) has a separate provider for authenticated snapshots.

Canonical `agents/<agent>/sessions/<session-id>.jsonl` files and ordinary SQLite sessions keep their existing checkpoints. Opaque exports and SQLite IDs ending in `.jsonl` can share a logical path with another session. Their checkpoints now distinguish the agent, source type, session ID and logical path. On upgrade, the first sweep rechecks those exports. Existing per-session message hashes suppress repeats within their retention window. No absolute export path is added to the checkpoint.

New corpus lines cite the owner and session ID from the authorized listing. The SDK bounds the message snippet separately so a long ID remains complete. The export filename does not establish ownership. A SQLite session named `work.jsonl` is cited as `work.jsonl.jsonl` so Forget can distinguish it from the file for session `work`. Supply a nonempty ID without whitespace or the citation delimiters `[`, `]`, `#`, `;`, `:`, `/` and `)`. The live importer skips ambiguous IDs before reading the transcript. A host session key belongs in `session_key`.

A local key or an opaque export filename is allowed. If the entry names another agent, an explicit `agent:<id>:` prefix conflicts, or a canonical `agents/<id>/sessions` directory identifies another owner, the SDK skips the entry. A conflicting listing cannot prove that a previously known checkpoint is obsolete. The SDK treats differences in owner capitalization or surrounding whitespace as aliases only when the host maps both spellings to the same origins database. This includes the owner in a session key, the export and store directories, and their resolved destinations. The SDK uses a trimmed, lowercase citation owner only if the ledger confirms that mapping. Otherwise use the exact owner spelling. If no safe agent ID can represent the owner, the live importer skips it. Session IDs remain case-sensitive.

Pass the workspace's `MemoryEntryOriginLedger` as `origins` to `ingest_session_transcript_signals`. Dreaming can also use a matching store's revision fence when no explicit ledger is supplied. Without a ledger, live ingestion returns no batches, leaves the corpus and checkpoints unchanged and can be retried after binding. This applies to JSONL exports and bound SQLite catalogs.

Live ingestion rechecks deletion markers after the host callbacks and under the ledger's publication lock before appending to the session corpus. It omits affected messages by agent and session ID and keeps eligible neighbors, including distinct host exports that share a filename. These checks apply to new ingestion. They do not rewrite old imports. See [deletion and session-derived recall](private_sessions.md#deletion-and-session-derived-recall).
