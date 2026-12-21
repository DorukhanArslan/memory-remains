# Workspace, bootstrap, compaction and automation

> **Historical study.** The findings below describe the original SDK revision. See the [December 21 review](README.md) and [current records](host.json) for the latest assessment.

[Eleven reviewed responsibilities](host.json) compare the merged SDK and the primary reference. The [four admission reviews](flush.json) add measurements on the real preflight runner. Use the named functions, line anchors and existing test paths in each record. The [probe report](../probes/findings.md) includes the paired prompt, expiry, alias and tool boundary cases. Treat the host's obligations as integration contracts. There is no blanket equivalence finding for a gateway or a running agent.

## Startup files

A transient open or read failure can cause the agent to miss an instruction for the current turn. [HOST-001 and HOST-002](../baseline/workspace.json) use a regular file with a stable instruction, a symlink to the same file and a normal control. The JavaScript test executes the actual guarded reader and loader in the upstream Vitest project. It injects EAGAIN at the asynchronous read callback. The Python probe raises the corresponding BlockingIOError at the reader's operating system boundary.

| Faults configured | OpenClaw content | Python content | Observed fault callbacks, native / SDK |
|---:|---|---|---:|
| 0 | Preserved | Preserved | 0 / 0 |
| 1 | Preserved | Unavailable | 1 / 1 |
| 2 | Preserved | Unavailable | 2 / 1 |
| 3 | Unavailable | Unavailable | 3 / 1 |

Both loaders blocked the symlink target and returned the diagnostic. Native marked the entry missing. The SDK marked it present. This concerns the state seen by the prompt assembler. Neither path disclosed the target. The regular control loaded. An uppercase-only request for the lowercase legacy name in this fixture did not insert an extra entry. See the [filesystem replay](../history/discovery.json) for a different discovery path, including mutation and error order.

Use a disposable clean copy with the release package manager's dependencies installed. This writes a short-lived test next to the native implementation. Use Node 24.22.1 and pnpm 12.15.0.

```sh
(cd "$UPSTREAM" && pnpm install --frozen-lockfile --ignore-scripts)
uv run --frozen python -m audit.reviews.replay_workspace "$UPSTREAM" --out .audit/workspace.json
```

Inspect the results and checkout identities. The command captures outcomes regardless of equality. These are synthetic fault injections. They cannot measure real contention frequency, retry latency on other filesystems, or whether an agent's final answer changes. To reproduce a failed listing, inspect HOST-003. Never turn a denied directory into an empty corpus silently. Verify hard links, concurrent replacement and invalid byte sequences before changing the policy.

## Prompt and identity boundaries

The pinned prompt asks for retrieval only when the needed information is absent and distinguishes unregistered optional sources from top-level failures. Python's older instruction can prompt a redundant search or an unnecessary warning. All 24 nonempty sections of the [historically recovered matrix](../history/prompts.json) differed. The three empty cases in the portable probe and eight empty historical sections agreed. Some inputs overlap. Keep the assembled prompt, tool descriptions, selection, budgets and model behavior as distinct observations.

The SDK accepts caller-supplied personal context. A host that needs the native discovery guarantee must authenticate the person, prevent aliases and namespace confusion, enforce canonical workspace boundaries and recheck the identity after the read. User profiles and incognito sessions are separate trust decisions. See the [private-session study](../privacy/README.md). A caller switching a flag on a previously ordinary key is a particularly important integration case.

## Flush and compaction

The static three-failure limit and calendar budget are narrower claims than a completed write. [Admission measurements](../flush/README.md) stop before workspace preparation. A forced recovery checkpoint can start below the normal token threshold. Explicit host zone resolution fixes the three date differences. An unavailable store and a genuinely empty transcript require different evidence. Keep session ownership, provider tools, cancellation and acknowledgement loss in the release checks. A follow-up should compare exact target bytes, checkpoint lineage, replay after interruption and pending tool state at the same phase boundaries.

## Standing intents and heartbeat

The expiry helper accepts different forms across JavaScript Date and Python datetime. Include invalid civil dates, compact ISO, timestamps without zones, exact cutoff and clock rollback. PRs [123](https://github.com/DorukhanArslan/memory-remains/pull/123) and [124](https://github.com/DorukhanArslan/memory-remains/pull/124) add an opt-in worker and recheck the target after probing external activity. A local lock or a successful admission check is insufficient evidence about multi-process delivery. Test the handoff from reservation through delivery and settlement on restart separately. Do not infer scheduler parity from a matching intent predicate. See the [paired admission and restart study](../heartbeat/README.md) for the measured contention and failed receipt cases.
