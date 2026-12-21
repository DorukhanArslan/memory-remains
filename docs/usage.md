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

## Change a preference

```python
curator = memory.curator()
curator.upsert_user_directive("Prefer brief summaries.")
result = curator.upsert_user_directive(
    "Prefer detailed summaries.", supersede="Prefer brief summaries."
)
```

The curator keeps both entries and their dates in the root `USER.md`. The old entry is marked superseded. Automatic workspace prompts and refreshed search indexes omit superseded bullets and their status comments. They also omit status comments above current directives. Citations keep the original line numbers. Explicit reads through `memory.get("USER.md")` still include the stored history.

The SDK recognizes a dated status comment above a top-level `- ` bullet. Plain bullets, examples in code blocks and unrelated text remain visible. Repeating an existing plain bullet leaves the file unchanged. Edit plain bullets or directives with continuation lines directly. The curator refuses ambiguous replacements.

For a project-specific preference, include the same project keys in the replacement. The curator refuses edits that would change project visibility, match a malformed project annotation or move a project comment onto another entry. These annotations control inclusion in workspace prompts. The host remains responsible for authorizing direct searches and file reads.

The full stored file counts toward the curator's 4,000 UTF-16 unit limit. The prompt budget applies to the current view. Opening with `reindex=False` can keep results from an older version. After a manual edit or a failed refresh, run `memory.store.reindex(memory.workspace)` before relying on the index.

## Diagnose missing bootstrap instructions

`load_workspace_bootstrap_files()` omits absent optional files such as `USER.md` and `MEMORY.md`. If the workspace denies directory listing, the loader still tries a guarded read of each requested name. Check `unreadable_reason` for a denied or refused file. A missing required file has `missing=True`.

A transient filesystem error (`EAGAIN`, `EWOULDBLOCK` or `EINTR`) allows up to three attempts, 50 ms apart. Each retry checks the path again and reads from the beginning with a fresh descriptor. Permission denials, links at the final path, hard links and oversized files stop the read immediately.

The loader checks the workspace directory’s device and inode before listing files and again before returning context. If the directory changes during a load, the entire selection receives unreadable diagnostics. Start a new load after selecting the intended workspace. Replacing a regular file within the same directory remains supported.

## Read a citation

Continue the [quickstart](../README.md#quickstart). A search hit gives you a snippet and an inclusive line range. Read the original Markdown before you quote it.

```python
for hit in result["results"]:
    start = hit["startLine"]
    source = reopened.get(
        hit["path"], from_line=start, lines=hit["endLine"] - start + 1
    )
    if source["status"] == "ok":
        print(hit["citation"], source["text"])
```

For vector search, see [hybrid search](feature_flags.md#hybrid-search).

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

Each edit gives a workspace-relative `relativePath` and a zero-based interval `[startByte, endByte)` in the original document. Adjacent selected rows form one interval. For notes and session corpus files, count the original bytes, including line endings and invalid UTF-8. For a backup, `backupIndex` is the zero-based position returned by `read_memory_preimages()`. Measure the decoded `content` as UTF-8, replacing any lone surrogate with U+FFFD.

The backup reader lists only JSON objects. An object without a text `content` field still occupies a position. Forget changes only the selected text and its content hash, preserving unrelated bytes including escapes, numbers and spacing. Backup rotation retains unrecognized rows alongside the eight most recent recognized snapshots.

Duplicate object keys make a backup ambiguous and raise `MemoryWriteConflictError` even in a preview. Repair the duplicate keys before retrying. Forget skips unreadable backups, and the backup writer refuses to replace them. If another writer changes the backup after it was read, Forget or the writer raises `MemoryWriteConflictError`. Earlier cleanup steps may already have completed. Review a fresh preview before retrying.

`replacementBytes` counts any bytes inserted to keep adjacent Markdown code intact. Zero means deletion only. `removeFile: true` means the entire corpus file will be removed. Consult `preview.artifacts` for index and other store changes, and check `preview.refusals` before proceeding.

Use `preview.to_json(include_byte_ranges=True)` for a `byteRanges` array. The default JSON stays compatible with OpenClaw. The ranges omit excerpts, but paths may be sensitive. Keep the report private. A dry run leaves the workspace unchanged. Applying the request plans again, so repeat the preview if the workspace changes before approval.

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
