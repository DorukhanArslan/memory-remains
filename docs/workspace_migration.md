# Check a workspace before changing memory hosts

A session export can become an ordinary search result when another host stores it as Markdown. Anyone with access to the workspace may be able to find it. Review the files before handing an existing workspace to a new agent, attaching a new embedding provider or enabling background indexing.

## What can become visible

| Source | Behavior to check |
| --- | --- |
| `memory/session-backfill/<agent>/<date>.md` from another importer | The SDK can return it as `source="memory"` even with `session_search=False`. A folder name or an external receipt does not establish ownership for the SDK's rewind operation. |
| `memory/dreaming/` reports | Searches can expose generated text. A report excluded from short-term recall can still be discoverable and trigger an index refresh. |
| Markdown in `memory/.dreams/` or another dot-directory | A leading dot does not make a note private. Keep unapproved Markdown outside indexed directories. |
| [SDK session backfill](session_backfill.md) | Preserve the matching workspace, catalog, origin ledger and batch receipt. Check eligibility, pending work and changed entries before retrying or rewinding. |
| Materialized live transcripts | Preserve the authorized agent and session identifiers. A completed scan can reuse the previous checkpoint if the export has the same size and modification time. Publish a fresh modification time when updating an export. |

These paths are examples. A copied note can have any name. Disabling session search cannot remove an ordinary workspace note from the file index. Restrict access to the workspace itself and review the host's explicit reads and source choices separately.

## Count files without opening memory

Use a private, read-only snapshot with no active writers. This example calls the SDK's default discovery helper. It returns counts without logging filenames or reading note bodies. It never opens a store or calls a provider.

```python
from collections import Counter
from pathlib import Path

from memory_remains.workspace import list_memory_files


def migration_counts(snapshot: Path) -> dict[str, int]:
    root = snapshot.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    counts = Counter()
    for path in list_memory_files(root):
        relative = path.relative_to(root)
        folder = relative.parts[:2]
        if folder == ("memory", "session-backfill"):
            counts["external_import_candidates"] += 1
        elif folder in (("memory", "dreaming"), ("memory", ".dreams")):
            counts["dreaming_candidates"] += 1
        else:
            counts["other_notes"] += 1
    return dict(counts)
```

Review all three groups. A missing group has zero discovered files. This check cannot identify private text, authorize sharing or inspect a previous index. Review any [additional roots](optional_search.md), catalogs, provider caches, backups, generated summaries and host-side exports separately.

## Rehearse the change on a copy

1. Pause writers, scheduled jobs and watchers. Capture a consistent restore point for Markdown and every database. Use SQLite's backup facilities or a coordinated offline snapshot. Copying only the main database file while a write-ahead log is active can omit committed data.
2. Keep the original snapshot unchanged. Use a different, writable rehearsal directory and isolated copies of its stores. Check absolute store paths and provider settings before opening it. Avoid running two hosts over the same live files.
3. Confirm which users can read each file. Preserve edited paragraphs, neighboring sessions and uncertain ownership for review. Obtain an explicit retention decision before moving, importing or removing generated material. Keep private copies outside every configured search root.
4. On a synthetic fixture, put distinct markers in one authorized note and one excluded note. With the intended host settings, rebuild the index, query both markers and repeat after restart. Check direct reads, session retrieval and the actual tools the agent can call. The authorized marker should remain accessible and the excluded marker should stay absent.
5. [Preview a session deletion](usage.md#preview-a-session-deletion). Check the proposed files and byte ranges. Zero rejected edits can also mean that no owned range was selected. A session deletion cannot establish that another importer's copies disappeared. Verify the actual files, search results and relevant catalog entries after reopening.
6. If any source is ambiguous or a control fails, keep the new host disconnected from the original workspace. Reconcile the conflicting copy with its owner and repeat the rehearsal. Restore the matching files and stores together if you roll back.

See [private sessions](private_sessions.md) for volatile identities and [session backfill](session_backfill.md) for the SDK's own recovery and rewind checks.
