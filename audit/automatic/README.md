# Automatic Dreaming after interrupted work

The public SDK retained the daily note and all 12 recorded query signals across an abrupt exit. **The pending sweep did not resume on a fresh open and close.** A subsequent eligible search caused one durable promotion. The same sequence recovered a failed REM report after its path was cleared. These observations narrow the restart and concurrency questions in [LIFE-008 and LIFE-017](../reviews/lifecycle.md).

[Replay code](replay.py) and [observations](observations.json) cover [PR 125](https://github.com/DorukhanArslan/memory-remains/pull/125), merged at `d51d9a60553250748dfba890224b619aa3a6eadd`. The measured `memory_remains` tree is `fe7c9774378de322eef4221e96c4cd3450100909`. The archive includes the Git tree, lockfile blob, replay digest, UTC start time, full synthetic input and interpreter and SQLite versions. The repeated check found no changed traces. These are independent SDK observations and do not count toward the OpenClaw differential denominator.

## Reproduce

From the SDK repository root in a frozen development environment run

```sh
uv run --frozen python -m audit.automatic.replay --check
uv run --frozen python -m pytest -q audit/automatic
```

The first command runs seven fresh workspaces and 19 child processes. It prints both SDK identities and any changed traces. Exit 0 indicates identical compared observations. Exit 1 flags different observations. Exit 2 indicates an execution problem, invalid input or failed invariant, including a missing expected search hit or duplicate promotion. Inspect the error before deciding whether the failure is behavioral. Omitting `--check` prints a fresh JSON capture on success and leaves the archived data untouched. The second command runs eight offline checks against the archived evidence and includes a deliberate duplicate-promotion mutation.

The script verifies clean SDK paths, pins imports to the checkout, records Git identities before and after execution, and uses a temporary home and a separate workspace-local SQLite database. Each child runs with UTC and an explicit environment without provider credentials. Public entry points are `Memory.from_workspace`, `memory.curator().append_daily_note`, `memory.search` and `memory.close`. Vector search is disabled. No clock, phase, lock or queue implementation is replaced.

## What survived

| Experiment | Before recovery | After recovery |
| --- | --- | --- |
| Graceful close | One append and 12 successful searches before the 30-second deadline | Light, REM and Deep completed. One durable copy and one indexed chunk included the fact. A fresh process found it through search. |
| Abrupt exit | The child calls `os._exit(23)` before close. The persisted note, 12 recalls and 12 distinct user-query digests survived. No report or promotion was present. | A new open and close retained the same state. A further search and close produced 13 recalls, one daily signal and one durable indexed copy. |
| Blocked REM output | A regular file occupies the REM report directory. Light completed and retained its report, REM failed and Deep did not run. Twelve recalls and one daily signal survived. | Moving the synthetic obstruction and reopening produced no additional report. A new query and close completed all phases with 13 recalls and one daily signal. The durable fact was searchable. |
| Blocked index refresh | A directory occupies the configured SQLite filename after opening. The daily append committed with `after_write_error`. No phase event, report or recall row appeared. | Restoring the original path and reopening repaired search access. A fresh query and close produced one recall, one daily signal, three completed phases and no promotion. One query falls below the diversity gate. |
| Concurrent handles, three independent trials | Two handles shared one workspace. Separate threads synchronized on each of six rounds of distinct queries and again before closing. One observer raised on Light in each trial. | Every trial retained 12 distinct query digests and one promotion. Both handles reported Light, REM and Deep in order. The observer fault generated a warning. A fresh process found the durable copy in each trial. |

The parent reads the recall JSON, counts literal fact occurrences in the daily note and `MEMORY.md`, counts reports by phase and checks the persisted SQLite database in read-only mode **before another SDK open can refresh it**. It requires `PRAGMA quick_check` to return `ok` when an index file exists. The final search for a promoted fact uses a fresh process with `dreaming=False` and `reindex=False`. Report counts, sorted synthetic user queries, distinct digest counts, promotion flags and phase outcomes form the comparison. OS errors are reduced to presence in the append receipt. Timing, generated paths, scores, digest values, report text and cross-thread event order are outside this projection.

## Consequences and remaining uncertainty

* The [process-local queue](../../memory_remains/consolidation/automatic.py#L42) drains pending jobs on an ordinary close. The observed loss of queued work after an abrupt exit is consistent with the [documented lifecycle](../../docs/usage.md#L64). A host requiring guaranteed execution needs durable scheduling and idempotent reconciliation.
* The [curator refresh callback](../../memory_remains/client.py#L264) requests a sweep after index refresh returns. The [committed-write handler](../../memory_remains/curation.py#L1094) preserves success and reports the error. A host should inspect the receipt and restore the index before relying on another eligible signal. Repeating an already committed append can duplicate content.
* The [managed turn](../../memory_remains/consolidation/managed_dreaming.py#L205) skips Deep after an earlier failure. This explains why retained recall evidence can precede durable promotion. Observer delivery occurs after the automatic workspace lock is released. These trials do not establish a fairness bound, a maximum close time or safety under arbitrary races.
* This is a Python extension. The pin's `extensions/memory-core/src/dreaming.ts:614` accepts managed cron and heartbeat events. These runs do not exercise a Gateway, a managed host scheduler, model callbacks, transcript discovery, multiple OS processes writing simultaneously or a crash midway through publication. The restart check covers immediate open and close without a new signal. It does not measure wall-clock timer accuracy or a long idle interval.
