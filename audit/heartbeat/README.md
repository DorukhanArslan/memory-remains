# Scheduled heartbeat admission and recovery

Two workers contending for one due occurrence produced one reply, one send and one finished receipt. A fresh process also avoided replaying a send whose receipt failed to persist. **At the original audit revision, a live process could still leave a schedule blocked after that write failed.** Reopening a scheduler in the same process preserved the running marker even after its original worker thread had closed.

This replay extends [HOST-010](../reviews/host.json). [PR 123](https://github.com/DorukhanArslan/memory-remains/pull/123) introduced the scheduler in `31151318`. [PR 124](https://github.com/DorukhanArslan/memory-remains/pull/124) added idle admission in `409c385d` and the post-probe target recheck in `17b289d0`. The [observations](evidence.json) use the merged code at `d51d9a60553250748dfba890224b619aa3a6eadd`. The [host guide](../../docs/host_kit.md#run-heartbeat-checks) recommends one scheduler per target. The contention experiment deliberately exceeds that guidance.

## Current recovery behavior

The [frozen observations](evidence.json) and table below describe the original SDK at d51d9a60. With the receipt recovery fix, the replay also checks the following cases.

- One failed completion save retries the same receipt. A successful send produces one delivered record.
- If storage remains unavailable through the final attempt, the next healthy scheduler in that interpreter records an interrupted outcome with unknown delivery. The next interval can run.
- A child that exits with an unsettled receipt still exercises the original process recovery comparison. Running siblings remain protected.

The [integration tests](../../tests/integration/test_heartbeat_settlement.py) cover lost acknowledgements, reservation ownership, cancellation, a late completion and a separate live process.

## Repeat the checks

Use the project's frozen environment and a clean checkout of [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). Install the frozen upstream workspace with Node 24.22.1 and pnpm 12.15.0 using `pnpm install --frozen-lockfile --ignore-scripts`. From the SDK root run

```sh
.venv/bin/python -m pytest -q audit/heartbeat
.venv/bin/python -m audit.heartbeat.replay /path/to/openclaw --node /path/to/node > heartbeat-result.json
```

The three [SDK tests](test_replay.py) need only Python. The [full replay](replay.py) also executes [the TypeScript probe](reference.mjs) in the verified source checkout. A deliberate one-time store error produces a warning on stderr. The recording omits random IDs and machine identity. It retains timestamps, projected receipt fields, callback counts and deliveries. All destinations are in-memory lists. No model, user data or external transport participates.

The paired replay returned 0. This means the safety assertions and four selected comparisons passed. Exit 1 means a projected comparison differs. Exit 2 means a handled setup, execution or assertion failure. The SDK checks also require the same-process recovery and receipt retry outcomes above.

## Observed transitions

| Experiment | Control mechanism | Result |
| --- | --- | --- |
| Same due slot | Two independently opened kits register the same schedule. A barrier holds both external probes until both workers see the slot. | Registration preserved the same ID. A third claim during the callback returned `already-running`. Replaying completion after settlement returned false. One successful receipt remained. |
| New target activity | A foreground turn enters while the external probe is suspended. | The target retained priority. No reply ran and the original job remained unchanged. |
| Active sibling | A sibling chat holds activity when the target is free. A fresh handle scans at 29,999 and 30,000 ms. | The original slot survived. No early receipt was created. The retry produced one reply, including after an extra scan. |
| Failed completion | A child worker receives a successful synthetic send. The next store save containing its history raises one `OSError`. | No receipt reached disk. The replacement handle in that process saw the same active receipt. The due predicate still rejected the job at the next interval. |
| Owner process exits | After the child exits, a new owner starts at 1,000 ms after the original slot. | The interrupted receipt recorded error and unknown delivery. There was no immediate send. Late settlement failed. The next distinct occurrence at 60,000 ms produced one send and one successful receipt. |

In the original study, the controlled foreground and retry scans invoke [HeartbeatScheduler._check](../../memory_remains/host/heartbeat_scheduler.py#L199) directly. The contention and recovery experiments start real worker threads. The injected error occurs only at the [store save](../../memory_remains/automation.py#L602) during completion. The process exits normally after the same-process check. This test does not simulate a torn write, an operating system crash or transport acknowledgement loss.

## Original source boundaries and remaining risk

* [Admission](../../memory_remains/host/heartbeat_scheduler.py#L218) reserves local activity after the external callback. [The store](../../memory_remains/automation.py#L924) rechecks ownership and the expected job under its lock. [Settlement](../../memory_remains/automation.py#L1103) requires a current receipt. These observations cover two worker threads and one shared file. They do not prove exactly-once execution across hosts.
* [The scheduler](../../memory_remains/host/heartbeat_scheduler.py#L268) calls completion after sending. A failed save reaches the scan's exception handler. [Recovery](../../memory_remains/heartbeat_policy.py#L27) deliberately preserves a claim owned by the current process. This protects active work but cannot distinguish a stopped worker from a live sibling. Consider retaining the settled outcome for an idempotent receipt retry or surfacing a stranded claim to operators. Avoid repeating the external send merely because the store write failed.
* The pin's `src/cron/execution-idle.ts:11` and `src/cron/service/timer-execution.ts:152` produced the same idle sequence and busy explanation. `src/cron/service/timer-runnable.ts:78` gave the same five eligibility decisions for before due, at due, before retry, at retry and running. The native probe supplies the 30-second retry deadline explicitly. Its calculation is tested only on Python.
* The pin's `src/cron/service/startup-run-repair.ts:30` and `src/cron/service/jobs-scheduling.ts:542` reproduced the seven projected recovery fields. The native input is a synthetic interrupted interval job. Native durable store contention, delivery fencing and the Gateway startup sequence were outside this replay.
