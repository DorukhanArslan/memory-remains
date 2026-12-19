# Automatic reset carryover after the audit freeze

The second automatic reset changed in **8 of 14 scenarios**. With no intervening messages, the frozen builder retained a prior exchange again. After [OpenClaw #228304](https://github.com/openclaw/openclaw/pull/228304), the second boundary omitted `firstKeptEntryId` and replay returned no messages. A fresh user and assistant exchange between resets remained visible on its own. All original event IDs remained in the in-memory input history.

This is a separate check of upstream evolution. It does not change the frozen comparison or count as a Python defect. [Recorded inputs and observations](evidence.json) cover 27 boundary calls per revision, 81 calls in total. Each first boundary matched. The patch and later snapshot produced identical boundary fields and role/content sequences at every step.

| Revision | Purpose |
| --- | --- |
| [e3f342a97](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/src/config/sessions/session-reset-boundary-event.ts#L51-L95) | Frozen source and direct parent of the patch |
| [3d0a564958](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/src/config/sessions/session-reset-boundary-event.ts#L50-L103) | Patch isolated from subsequent commits |
| [ae4a44527d](https://github.com/openclaw/openclaw/blob/ae4a44527dc6a3cad635ce422dfee75491e865cc/src/config/sessions/session-reset-boundary-event.ts#L50-L103) | Follow-up snapshot ten commits past the freeze |

Only the boundary builder changed among the eleven executed TypeScript modules. For `idle` and `daily` under `preserve-tail`, it now collects IDs after the most recent reset, projects the latest context including placed background messages, then filters the projected records to those IDs. The [six-message replay selector](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/src/config/sessions/transcript-replay.ts#L38-L58) then skips leading assistants. This implements the [documented carryover rule](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/docs/gateway/config-agents/sessions.md#L122).

## Final boundary in each scenario

The cells give `firstKeptEntryId` and the number of visible messages. A dash means the key was absent. The compaction-only control has one reset. Every other row has two.

| Case | Frozen | Patch and later |
| --- | --- | --- |
| daily-quiet | u1 / 2 | - / 0 |
| idle-quiet | u1 / 2 | - / 0 |
| daily-idle-turn | u1 / 4 | u2 / 2 |
| idle-daily-turn | u1 / 4 | u2 / 2 |
| idle-assistant | u1 / 3 | - / 0 |
| daily-placed-quiet | u2 / 5 | - / 0 |
| idle-placed-turn | u3 / 5 | u4 / 2 |
| idle-full-window | u2 / 6 | u2 / 6 |
| daily-compaction-only | u1 / 2 | u1 / 2 |
| daily-reset-then-compaction | u1 / 4 | u2 / 2 |
| manual-reset | - / 0 | - / 0 |
| manual-new | - / 0 | - / 0 |
| recovery | u1 / 2 | u1 / 2 |
| cron | u1 / 2 | u1 / 2 |

Explicit `clear` requests with reason `new` or `reset` cleared context throughout. Recovery (`reset` with `preserve-tail`) and `cron-stale` retained the old exchange in these controls. A compaction pointing back to u1 did not override the new reset cutoff. Filling the whole six-message window with fresh exchanges hid the change.

## What the SDK demonstrated

At SDK `d51d9a60553250748dfba890224b619aa3a6eadd`, [append_reset_boundary](../../memory_remains/transcript_rewrite.py#L422-L426) records a caller-supplied marker. The [window resolver](../../memory_remains/session_context_window.py#L48-L77) reads stored markers. The replay supplied the exact boundary selected by each TypeScript call to Python [build_session_context](../../memory_remains/session_context.py#L102-L141). The reviewed SDK paths do not independently choose a marker for repeated idle or daily resets. A host that writes the old marker can still expose old turns. Matching a supplied marker cannot establish equivalent automatic selection.

On these inputs the Python role/content sequences differed from the native [buildSessionContext](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/packages/agent-core/src/harness/session/session.ts#L322) on **4 of 27** frozen steps and **2 of 27** at each newer revision. The only difference was the placed background result. The direct Python projection omitted it when the native projection included it. Both placement scenarios differed on the first step in every revision. The discrepancy disappeared at step two on newer revisions because the older placement fell outside the new window. This is a separate observation on raw path entries. A host that resolves placement before calling the SDK could give different results.

## Reproduce

Use a local OpenClaw Git object store containing all three revisions and the source blobs named in [replay.py](replay.py). From the SDK repository root, with SDK dependencies installed and a Node executable on PATH, run

```sh
npm ci --prefix audit --ignore-scripts
env -i PATH="$PATH" HOME=/tmp TZ=UTC .venv/bin/python -B audit/reset/replay.py /path/to/openclaw > /tmp/reset-replay.json
cmp audit/reset/evidence.json /tmp/reset-replay.json
```

The recorded tools were Node 24.22.1, TypeScript 5.9.3 and Python 3.12.14. Use `--node /absolute/path/to/node` to select another binary. Tool versions and SDK package tree are part of the output. Two local runs produced byte-identical files.

The driver verifies each Git tree and materializes the selected source blobs in a new temporary directory per revision with lazy Git fetching disabled. [The Node harness](native.cjs) transpiles whole modules to CommonJS. It resolves named imports on access, so unrelated module initialization and package startup are outside this check. No provider credentials are passed. Each request specifies a deterministic boundary ID. The harness validates and omits the wall-clock timestamp and appends the returned boundary using the fixture time. It checks parentage and input immutability. The evidence records source digests, requests, boundary fields, event IDs and projected role/content sequences. It does not compare hidden metadata, provider prompts or model output.

The placement fixtures follow the [builder regression](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/src/config/sessions/session-reset-boundary-event.test.ts#L26-L65) and [session accessor regression](https://github.com/openclaw/openclaw/blob/3d0a5649586fae896e3e5097d74cb9264614fe3f/src/config/sessions/session-accessor.reset-placement-facts.test.ts#L78-L111). This replay exercises in-memory functions. It does not run those test suites, trigger a timer, compress a transcript or verify a persistent session write.
