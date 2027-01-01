# Application preferences

Use a subject's `app.preferences` for host-approved, durable settings. Extraction
only proposes values. Review them and authorize their sources before calling
`accept`. An empty proposal changes nothing. Empty strings remain invalid.

```python
prefs = app.preferences
prefs.set("nickname", "Alex", source_ids=["message-1"])
prefs.set("nickname", "Sam", source_ids=["message-2"])
assert prefs.get("nickname") == "Sam"
assert prefs.sources("nickname") == ("message-2",)
assert prefs.history("nickname")[0].source_ids == ("message-1",)

prefs.accept({"tone": "brief", "layout": "list"}, source_ids=["message-3"])
prefs.remove_many(["tone", "layout"])
prefs.remove("nickname", purge_history=True)
```

## What each operation changes

| Operation | Active view | Raw managed history |
| --- | --- | --- |
| `items()`, `get(key)`, `sources(key)` | Read the current revision | Excluded |
| `history(key)` or `history()` | Excluded | Return archived values, dates and source IDs |
| `remove(key)`, `remove_many(keys)`, `reset()` | Retire selected keys or all managed settings | Keep previous revisions by default |
| Same operations with `purge_history=True` | Remove those settings | Delete every managed revision of the selected keys |
| `purge_sources(ids, dry_run=True)` | Preserve | Preview affected keys without writing |
| `purge_sources(ids)` | Remove matching active revisions | Delete only revisions citing at least one supplied ID |

A replacement never inherits another value's sources. Passing the same value
without IDs preserves its provenance. Giving it a different explicit set of
IDs creates a separate revision, even if the text is identical. A batch of
accepted proposals shares one source list. Use separate calls when evidence
differs. Removing a source never reactivates an obsolete value. A value based
on several sources is retired in full if one is forgotten. The host can
approve a replacement based only on the surviving evidence.

The default `user_directive_mode="history"` archives old values. With
`user_directive_mode="current"`, replacements update the active item in
place and removal deletes that item. Existing archives survive until explicitly
purged. The application keeps an ownership marker even in current mode so
manual bullets are distinguishable. The underlying curator still handles
unmanaged plain instructions separately.

## Ownership and recovery

The SDK recognizes global, top-level managed `Preference[key] = "value"`
directives, including 0.4.0 entries. It leaves unrelated directives, plain
bullets, project-specific instructions and fenced examples alone. Reserve the
exact managed syntax for the SDK. Ambiguous duplicate active settings or
edits that would detach a continuation raise a curation error. Each batch
uses the curator's lock, write policy, profile size cap and one post-commit
index refresh. Markers and superseded values are excluded from normal profile
injection and indexing.

Each source list is stored in the same hidden marker as the value's status.
Base64 protects Markdown structure. It provides no secrecy. IDs count toward
the profile cap. Treat the raw file and explicit history reads as sensitive.
A 0.4.0 installation cannot interpret markers with source metadata. Remove
linked revisions or restore a compatible backup before downgrading.

Use `app.forget(reference_id=..., cascade=True)` for coordinated record
retirement and source cleanup. A preference-only purge does not delete host
messages, records, unlinked copies or backups. A historical record with no
source link cannot be attributed automatically. Supply IDs when accepting
new settings. The application suppresses tombstoned sources even if cleanup
needs a retry. A failed post-write refresh appears in `after_write_error` on
curated edit results. A source purge reports that failure as a runtime error.
The file is already committed. Retry the coordinated forget or refresh the
workspace index before serving further core searches.

Use [a private session](private_sessions.md) to suppress extraction and
preference edits for a turn. Access to raw profile files and the decision
to expose preferences independently of a resolver remain host responsibilities.
