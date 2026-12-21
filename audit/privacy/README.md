# Private-session replay

**Keep private chats on the volatile catalog.** The [host guide](../../docs/host_kit.md#L3) assigns authentication and tool permissions to the application, calls for one workspace per user and directs incognito chats away from the durable runner. It promises rejection of incognito keys. It does not define a transition to private mode by setting one field on a resumed ordinary session.

This independent SDK replay covers [LIFE-005](../reviews/lifecycle.json) and [PRIV-002](../reviews/incognito.json) at `d51d9a60553250748dfba890224b619aa3a6eadd`. From the project root, use the frozen SDK environment and run

```sh
.venv/bin/python -m audit.privacy.replay_incognito > private-result.json
```

The [script](replay_incognito.py) creates temporary workspaces, uses a synthetic model callback, closes each owner and reopens durable state. It does not call an external service. [Captured observations](evidence.json) retain the exact synthetic inputs, selected event fields, returned snippets, user messages, stored session metadata, file matches and recall counters. The script excludes host paths, scores and elapsed time. Exit 1 indicates a review signal, 0 indicates none, and 2 indicates a handled execution or control failure. The recorded result was 1. These signals describe SDK behavior. Upstream equivalence remains unverified.

## Search side effects

Each combination below returned the dated note. Counts are the sum of `recallCount` after close and reopen. The key and flag columns represent separate private sessions.

| HostKit options | Ordinary | Incognito key | Incognito entry flag |
| --- | ---: | ---: | ---: |
| Defaults | 0 | 0 | 0 |
| `dreaming_enabled=True` only | 1 | 1 | 1 |
| `dreaming=True` only | 1 | 0 | 0 |
| Both enabled | 1 | 0 | 0 |

[HostKit._memory_search](../../memory_remains/host/kit.py#L523) applies its private-session guard inside the automatic branch. In legacy mode, `memory/.dreams/short-term-recall.json` retained the query digest after reopen even without an observer. The observer saw the full query. A hit on MEMORY.md instead emitted the full query in `memory.recall.skipped` with no recall row. A miss emitted neither. A private search with the default score threshold also reproduced the legacy recording.

The query-only marker `amberprobe` did not appear in a subsequent search or a literal byte scan of the closed workspace files. This check cannot rule out transformed copies, external observer logging or transient writes. Apply the privacy check before selecting either recorder and before emitting skipped events.

## Durable admission and visibility

[HostSessionRunner.open](../../memory_remains/host/lifecycle.py#L713) rejected the recognized private key before workspace creation. With an ordinary key, [admission](../../memory_remains/host/lifecycle.py#L874) reads the stored record. On first use the supplied flag reached the catalog before the runner rejected the turn. No user message was stored in that case.

In `runner.flagExisting`, the catalog already held an ordinary record for exactly the supplied key and session ID. The incoming flag was true. The callback ran once and the user message survived in the catalog and search index. A second session in that same workspace retrieved the snippet from `sessions/main/sample.jsonl`. Its search under `visibility="self"` returned no hit. A stored true flag or a different stored ID prevented admission. Consider rejecting a true supplied flag before creating durable state. The documented private-chat route remains the volatile catalog.

## Explicit daily writes

[HostKit.dispatch](../../memory_remains/host/kit.py#L457) accepted an explicitly permitted `append_daily_note` in all twelve combinations. A second session in the workspace could read and search the note after reopening. Automatic consolidation also surfaced the marker in Light and REM reports. Disabling `curated_memory_writes` prevented the write. Withhold write tools during private turns if persistence is forbidden.

The separate workspace and separate catalog returned no hits for any of the four markers and no daily note. The replay shows same-workspace visibility and a risk when callers supply conflicting privacy state. It establishes no cross-user exposure under the documented isolation model.
