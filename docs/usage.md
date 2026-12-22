# Use memory

Give each authenticated user a separate workspace. All sessions that use the same directory share its Markdown files.

The default search index for a new workspace is `.memory-remains/main.sqlite`. If the workspace already has a `.memory-core` directory, the SDK continues to use it in place. Keep the entire directory when you move a workspace. It also contains reminder state and deletion records. If both directory names exist, the SDK stops to avoid combining unrelated state. Back up both directories and identify the correct one before reopening the workspace.

## Choose where to write

Open the workspace with `memory = Memory.from_workspace(root)`. Your app or model chooses where each part of a message belongs. One turn can write to all three files. Call these methods on `memory.curator()` or let the model use the tools your policy permits.

| What the user says | File | Method |
| --- | --- | --- |
| "Keep replies short." | `USER.md` | `upsert_user_directive()` |
| "I keep mornings free for focused work." | `MEMORY.md` | `add_memory_entry()` |
| "Finished the first draft." | `memory/YYYY-MM-DD.md` | `append_daily_note()` |

To change a directive the curator recorded, pass the old text in `supersede`. To correct or delete a fact in `MEMORY.md`, call `replace_memory_entry()` or `remove_memory_entry()` with the old entry. The [two-user example](../examples/portable_memory.py) checks both operations across restarts.

The curator updates the index after each of these writes. If the result has an `after_write_error`, the file has already changed. Fix the error and run `memory.store.reindex(memory.workspace)` without repeating the write. Also refresh the index after a manual edit. Opening the workspace does this by default.

With `EXTENDED_WORKSPACE_LAYOUT` from `memory_remains.bootstrap.layout`, you can also call `memory.curator(layout=EXTENDED_WORKSPACE_LAYOUT).set_proactive_preferences(text)`. This replaces `PROACTIVE_PREFERENCES.md` without adding it to search.

## Write three kinds of notes

Start in an empty directory. This example writes a preference, a long-term fact and a daily note. The last two calls append entries each time you run them.

```python
from memory_remains import Memory

root = "agent-memory"
memory = Memory.from_workspace(root)
notes = memory.curator()

# USER.md — a standing instruction
notes.upsert_user_directive("Keep replies short.")

# MEMORY.md — a routine
notes.add_memory_entry("Schedule", "I keep mornings free for focused work.")

# memory/YYYY-MM-DD.md — today's event
notes.append_daily_note("Finished the first draft.")

memory.close()
reopened = Memory.from_workspace(root)
result = reopened.search("mornings")
print(result["results"][0]["snippet"])
```

Search for `"draft"` or `"replies"` to find the other notes. Continue with [Read a citation](#read-a-citation).

## Refresh notes during an edit

When a refresh reads a local file, it checks that the path still identifies the same file and that the read covered one version. If the file disappears during discovery, the refresh drops its old search rows. A replacement during the read or a different note detected during preparation raises `MemoryIndexSourceChangedError`. The last published index remains available. Wait for the editor to finish and run `memory.store.reindex(memory.workspace)` again.

File reads retry temporary `EAGAIN`, `EWOULDBLOCK` and `EDEADLK` errors twice, after 25 and 50 milliseconds. If an editor saves the same decoded text during preparation, the index uses the modification time and byte count from the final check. The original bytes stay on disk. A later edit needs another refresh.

## Preserve first-run instructions

Pass the same host templates each time you call `initialize_agent_workspace`. When a profile, note or skill indicates that setup is complete, the SDK can remove a `BOOTSTRAP.md` that still matches the resolved template byte for byte. An omitted template defaults to empty. A customized, unreadable or linked checklist keeps setup pending. A selected checklist or its unreadable-file notice still counts toward the prompt budget. After completing the instructions, remove the checklist and run initialization again.

Earlier versions could remove a customized checklist as soon as a profile or memory appeared. The SDK cannot reconstruct a file that was already removed. Restore it from a trusted copy if necessary. Serialize workspace setup with editors and other writers. The SDK rechecks the file after recording completion and moves it to a private staging directory before cleanup. If another version appears, recovery never overwrites it. If the moved file cannot be put back, the conflict reports a path under `.bootstrap-cleanup-*`. Compare both versions and restore the desired checklist before retrying setup. Serialize edits through already-open file handles as well.

The SDK coordinates setup writers and legacy imports for the same physical workspace. On POSIX the setup lock uses the workspace state directory. A new host can therefore check recovery while a curator holds the workspace root lock. A waiting initializer checks the recorded milestones again before publishing. If a callback attempts recursive setup, wait for the outer operation to return and try again. Read-only setup queries do not take the writer lock.

Legacy import first checks every source. It then moves each file to its reserved `.doctor-importing` name with exclusive rename and archives the claimed file as `.migrated.<sha256>.<uuid>`. A new file at the original name survives. A failed rollback reports both paths. Preserve both versions and reconcile the outstanding claim before retrying. Migration requires a filesystem supporting exclusive rename and the SDK currently uses native Linux and macOS primitives for that operation.

## Diagnose missing bootstrap instructions

`load_workspace_bootstrap_files()` omits absent optional files such as `USER.md` and `MEMORY.md`. If the workspace denies directory listing, the loader still tries a guarded read of each requested name. Check `unreadable_reason` for a denied or refused file. A missing required file has `missing=True`.

If the file itself is a symbolic link, the SDK refuses to read its target and keeps `missing=False`. When selected for Project Context, the `[UNREADABLE: symlink path component not allowed]` diagnostic counts toward the prompt budget. [OpenClaw at the reference revision](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/workspace-file-read.ts#L285-L297) marks this entry missing and renders a `[MISSING]` placeholder.

A transient filesystem error (`EAGAIN`, `EWOULDBLOCK` or `EINTR`) allows up to three attempts, 50 ms apart. Each retry checks the path again and reads from the beginning with a fresh descriptor. Permission denials, links at the final path, hard links and oversized files stop the read immediately.

The loader checks the workspace directory’s device and inode before listing files and again before returning context. If the directory changes during a load, the entire selection receives unreadable diagnostics. Start a new load after selecting the intended workspace. Replacing a regular file within the same directory remains supported.

## Read a citation

Continue [the three-note example](#write-three-kinds-of-notes). A search hit gives you a snippet and an inclusive line range. Read the original Markdown before you quote it.

```python
for hit in result["results"]:
    start = hit["startLine"]
    source = reopened.get(
        hit["path"], from_line=start, lines=hit["endLine"] - start + 1
    )
    if source["status"] == "ok":
        print(hit["citation"], source["text"])
```

Keyword ranking uses Unicode simple case folding for word and path matches. A search for `iris` gives `IRIS-project.md` a filename boost. The same search gives `ıris.md` and `İris.md` no such boost. Their contents can still match. Exact filename priority uses the lowercased name, and SQLite selects candidates using its own tokenizer.

For vector search, see [hybrid search](feature_flags.md#hybrid-search).

## Handle competing edits

The curator uses an advisory workspace lock while editing `MEMORY.md`, `USER.md` or `PROACTIVE_PREFERENCES.md`. On systems with `fcntl`, an overlapping edit can receive `CurationConflictError` immediately. Other systems use the SDK workspace lock and may create its guard file under the workspace. Read the current file before retrying a conflict. A replacement with identical bytes also invalidates an edit. External writers must coordinate with the SDK because they can still change a file between the final check and the rename.

A successful result with `after_write_error` means the file was saved. Retry the failed follow-up action separately. If an exception reports `publication` as `uncertain` or `committed`, inspect the file before attempting another edit.

## Change a preference

```python
curator = memory.curator()
curator.upsert_user_directive("Prefer brief summaries.")
update = curator.upsert_user_directive(
    "Prefer detailed summaries.", supersede="Prefer brief summaries."
)
```

By default the curator keeps both entries and their dates in the root `USER.md`. The old entry is marked superseded. Automatic workspace prompts and refreshed search indexes omit superseded bullets and their status comments. They also omit status comments above current directives. Citations keep the original line numbers. Explicit reads through `memory.get("USER.md")` still include the stored history.

The SDK recognizes a dated status comment above a top-level `- ` bullet. Plain bullets, examples in code blocks and unrelated text remain visible. Repeating an existing plain bullet leaves the file unchanged. In the default `history` mode, edit plain bullets directly.

### Store only the current preference

Select `current` when the host can discard the previous wording of a preference. Pass the policy on each call to `memory.curator` or use `HostKit(memory, curation_policy=policy)` for model tools. Tool arguments cannot select this policy.

```python
from memory_remains.curation import CurationPolicy

policy = CurationPolicy.for_layout(user_directive_mode="current")
curator = memory.curator(policy=policy)
curator.upsert_user_directive("Use metric units.")
curator.upsert_user_directive("Use SI units.", supersede="Use metric units.")
```

The example leaves one plain `- Use SI units.` bullet. An explicit replacement updates a unique, single-line plain or active bullet in place and removes its associated active marker. It writes no date, archive or daily note. An existing file is never migrated in bulk. Previously superseded entries remain stored and filtered as before. If you switch back to `history`, the discarded wording cannot be recovered from this operation.

Edit duplicates, indented or multiline entries, session citations and session-owned sections directly. The curator refuses ambiguous replacements.

For a project-specific preference, include the same project keys in the replacement. The curator refuses edits that would change project visibility, match a malformed project annotation or move a project comment onto another entry. These annotations control inclusion in workspace prompts. The host remains responsible for authorizing direct searches and file reads.

The full stored file counts toward the curator's 4,000 UTF-16 unit limit. The prompt budget applies to the current view. Opening with `reindex=False` can keep results from an older version. After a manual edit or a failed refresh, run `memory.store.reindex(memory.workspace)` before relying on the index.

## Preview a session deletion

Use the session's authorized workspace and origins ledger. This example assumes a single agent whose ledger shares the search database.

```python
from memory_remains.consolidation import MemoryEntryOriginLedger, forget_memory_entries

preview = forget_memory_entries(
    config=memory.config,
    origins=MemoryEntryOriginLedger(lambda _: memory.config.resolved_store_path()),
    agent_id="main",
    session_ids=["session-42"],
    store=memory.store,
    dry_run=True,
)
edits = preview.byte_ranges
```

To include transcript evidence, pass a trusted `corpus_entries(agent_id)` callback. For a selected session, `preview.curated_writes` lists observed writes to memory files. A reported path alone does not authorize deleting the file. The callback can supply registered reset or deleted JSONL archives ending in `.zst` as file-backed `SessionCorpusEntry` rows with `artifact_kind="archive-artifact"`. Forget reads complete UTF-8 archives in place. Unreadable archives supply no observations, so an empty list cannot establish that the session made no writes.

Each edit gives a workspace-relative `relativePath` and a zero-based interval `[startByte, endByte)` in the original document. Adjacent selected rows form one interval. For notes and session corpus files, count the original bytes, including line endings and invalid UTF-8. For a backup, `backupIndex` is the zero-based position returned by `read_memory_preimages()`. Measure the decoded `content` as UTF-8, replacing any lone surrogate with U+FFFD.

The backup reader lists only JSON objects. An object without a text `content` field still occupies a position. Forget changes only the selected text and its content hash, preserving unrelated bytes including escapes, numbers and spacing. Backup rotation retains unrecognized rows alongside the eight most recent recognized snapshots.

Duplicate object keys make a backup ambiguous and raise `MemoryWriteConflictError` even in a preview. Repair the duplicate keys before retrying. Forget skips unreadable backups, and the backup writer refuses to replace them. If another writer changes the backup after it was read, Forget or the writer raises `MemoryWriteConflictError`. Earlier cleanup steps may already have completed. Review a fresh preview before retrying.

`replacementBytes` counts bytes inserted to keep adjacent Markdown code intact or preserve a later corpus citation. Forget removes selected text and preserves line breaks through the last fixed citation in surviving claims, reports and backups. A live daily claim can move with its line when its content key, owner and unique source text agree. If that range includes a removed final line without a newline, an empty line keeps a later append outside the range. Zero means deletion only. `removeFile: true` means the entire corpus file will be removed. Consult `preview.artifacts` for index and other store changes, and check `preview.refusals` before proceeding.

Use `preview.to_json(include_byte_ranges=True)` for a `byteRanges` array. The default JSON stays compatible with OpenClaw. The ranges omit excerpts, but paths may be sensitive. Keep the report private. A dry run leaves the workspace unchanged. Applying the request plans again, so repeat the preview if the workspace changes before approval.

### Select retained sessions

When deleting by key, pass the host's authorized live rows in `instances` and retained rows in `archives`. For example, `SessionArchive("session-42", "agent:main:project", 1000)` lets `session_ids=["agent:main:project"]` select the retained session. For a local key without an agent prefix, supply its logical owner explicitly as `SessionArchive("session-42", "project", 1000, agent_id="main")`. Older three-argument rows with local keys still support direct ID lookup. An explicit owner must agree with any agent prefix.

Review `preview.session_resolutions` before applying. A reused key selects all matching IDs in that agent's inventory, including a live session and older archives. A string that is both an ID and a key can select both. A live match takes precedence for the same ID. The `since` filter excludes older rows. If a selected live or retained row has a nonfinite creation time, a dated request raises `ValueError` before writing anything. An unknown selector still creates a tombstone for its literal value in the requested agent's ledger.

## Consolidate notes

Set `dreaming=True` when opening memory. The option is off by default and requires the current checkout. This example uses a demo account ID. In a chatbot, take the ID from your authenticated session.

```python
from memory_remains.live import LiveTurnContext, SubjectMemory

with SubjectMemory.open(
    workspace_dir="chat-data", subject_id="customer-42", dreaming=True,
) as user:
    user.memory.curator().append_daily_note("I prefer afternoon appointments.")
    turn = user.prepare_live_turn(
        LiveTurnContext(user.subject_id, "chat-2", "When do I prefer appointments?")
    )
    print(turn.memory_context)
```

Reuse the handle across turns. An eligible hit on a dated note, a new curated daily note or a saved session summary starts a 30-second batch. The SDK records the hit once, including during streaming. Further activity on that handle joins the batch without restarting the timer. A shared background thread runs the phases in order.

1. **Light** groups recent evidence from daily notes and recalls.
2. **REM** looks for recurring themes and potential lasting facts.
3. **Deep** promotes qualifying entries to `MEMORY.md` and updates the index. One successful search may fall below the score, frequency or diversity thresholds.

Reports with evidence appear under the user's `memory/dreaming/` directory. Pass `on_event=callback` to observe `memory.dream.completed` events and their `phase` and `outcome`. The callback can run on a background thread. Other events may contain user queries.

The same option works with `Memory.from_workspace()`, `HostKit.open()` and `HostSessionRunner.open()`. Use `close()` on the memory handle or kit at shutdown (`runner.kit.close()` for a runner). Exiting a `with` block also finishes pending work immediately. The queue lives in the process. A forced exit can drop a pending batch. Stored notes remain available for the next cycle.

Dreaming uses saved evidence without calling a chat model. Your app still decides which messages to save and supplies a model if it calls `record_session_summary()`. To control the schedule yourself, leave automatic dreaming off and use [`memory_remains.consolidation`](../memory_remains/consolidation/__init__.py). The existing `HostKit` option `dreaming_enabled=True` only records tool recalls.

If your host imports an OpenClaw configuration, see [Dreaming settings for a scheduled host](dreaming_plugin_settings.md) for plugin selection and opt-out behavior.

### Where can a promotion write?

Deep dreaming writes to the workspace's top-level `MEMORY.md`. Use a regular UTF-8 file with one link. A first promotion creates the file with owner-only permissions. If the SDK reports a symlink, hard link or invalid file, preserve the original and ask the workspace owner to install an independent UTF-8 copy before retrying. The SDK leaves link targets in place.

If the note changes during model planning, a deep sweep can discard the rewrite and append a deterministic section to the current note. Standalone consolidation rejects a stale plan. Only the deterministic append can retry in place when the directory blocks atomic replacement. It checks the existing handle and original bytes before writing. In-place writes can still be interrupted by a crash. Coordinate other writers with the workspace lock because a separate process can change the file after the final check.

The origins ledger asks the host for each agent's database once during an operation. A Forget request keeps that selection across planning, retries, marking and deletion. A guarded recall checks and records the same session and file. An independent later operation can use a different host selection. If an existing database disappears or is replaced, the operation can stop so you can check the original ledger and retry.

A consolidation can reserve the source sessions for a replacement entry before writing the note. If publication is canceled, the SDK only undoes rows it still owns. A replaced ledger or another writer's SQLite commit can prevent the rollback, even when that writer changed an unrelated row. In that case cleanup raises an error and keeps the uncertain lineage. Check the note and ledger together before retrying.

A second publisher can adopt rows the first publisher reserved. Even a duplicate `record()` or reservation with no new rows commits the existing SQLite `user_version` value to signal ownership to other connections. This leaves the version number, origin values, row IDs and index revision intact. The file's change counter can advance. A duplicate claim on an unrelated row in the same database also prevents rollback. Separate databases settle independently.

Use one database filename for every writer in WAL mode. A reservation refuses a WAL database with multiple hard links, which could have conflicting SQLite journals. Symlinks resolving to the same file work. Stop all users and follow SQLite's backup procedures before replacing a database. Moving the main file while it has an active WAL can replay old pages over another database. The SDK attempts a checkpoint after small origin writes when the WAL is at most 1 MiB. It skips busy readers and larger logs. A failed checkpoint logs a warning. The origin transaction remains committed.

Direct callers of `reserve_memory_entry_origins()` can call the returned rollback once after a canceled write. Call `rollback.close()` after successful or uncertain publication to release the database handles and retain the rows. The built-in consolidation path handles both outcomes.

### Which files count as evidence?

For a search hit to count as a short-term recall, its final filename must match a daily note or a session corpus file. Daily notes use ASCII digits in `YYYY-MM-DD.md` or `YYYY-MM-DD-label.md`. Pass the filename alone or a path under `memory/`, including nested folders. Dreaming reports under `memory/dreaming/` are excluded. A directory named `2026-12-04.md` does not qualify a file named `other.md` inside it.

Only dated `.md` and `.txt` files directly under `memory/.dreams/session-corpus/` can supply user and assistant turns. An extra extension such as `.txt.bak` disqualifies the file. Grounded signals always exclude raw turns. Existing rows remain on disk and earlier session sources still require interactive provenance and live evidence for model consolidation.

Light and REM group similar entries from the same path. The first entry keeps its peak score and query history. The group records all contributing keys and combines tags and recall days. Only the first key receives the Light signal. Grouping leaves the individual recall records intact.

### Claim text and upgrades

Dreaming uses OpenClaw’s whitespace rules for new claim identifiers and promoted text. A byte order mark (U+FEFF) acts as whitespace. NEXT LINE (U+0085) remains part of the claim. A leading byte order mark cannot hide a user or assistant turn from the daily note filter. The SDK also keeps its existing filter for turns preceded by control characters such as NEXT LINE.

Daily scans and historical imports skip transcript lines before combining notes. The filter recognizes user and assistant labels inside Markdown lists, block quotes, headings and nested emphasis. Before promoting a claim, the SDK checks the original source range for embedded user and assistant turns. A turn separated from a note by a Unicode line break can share its Markdown line number. If an edit adds a new logical line within the same Markdown line, the SDK skips the expanded candidate before sending text to a consolidation model. Record a fresh claim to include new content.

Long notes can exceed the daily limit of 280 UTF-16 units or the recall limit of 800. For longer daily spans and claims with a heading or list parent, the SDK keeps an optional `dailySourceHash` of the full source alongside the original claim key. Interactive and grounded recalls use the existing full claim hash. A matching prefix alone cannot authorize promotion of unseen text, even if an edit removes a logical line break. A contextual heading can help identify a daily claim without appearing in the promoted source range. If the heading or list parent takes up the entire snippet, it cannot authorize the unseen body. If an older daily record lacks the digest, import the current note again to verify its full text.

Opening a workspace leaves existing claim keys and their session origins in place. An older identifier can coexist with a new one if the earlier SDK normalized that text differently. Preserve the original keys when handling session deletion or interpreting historical promotion markers. [Recall and promotion tests](../tests/parity/test_recall_whitespace.py)
