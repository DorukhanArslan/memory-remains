# Memory Core upgrade review

The [December 22 follow-up](review-9722e4df.md) checks the 47 historical groups against the updated SDK.

Keep **v2026.12.4** as the compatibility target until a separate adoption decision. The immediate exception to investigate is selective deletion. Python can match the reference exactly and still erase an unrelated note. A second risk appears when an SDK workspace is opened by a build that retires Dreaming. Its cleanup selector recognizes live SDK files.

This is a historical review. [Frozen identities](frozen.py), [release metadata](../references.json) and the full [change register](changes.json) let a later review distinguish new evidence from this snapshot. `head` means the selected main commit throughout this directory. It has no implied release status.

| Source | Immutable revision | Role |
| --- | --- | --- |
| [memory-remains](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd) | `d51d9a60553250748dfba890224b619aa3a6eadd` | Python implementation before the audit |
| [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) | `ba32dcf00fb71074f3e8bac94d14c1cb009430a0` | Pinned baseline |
| [OpenClaw v2026.12.16](https://github.com/openclaw/openclaw/releases/tag/v2026.12.16) | `012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76` | Latest official stable at discovery, published 2026-12-19 08:42:08 UTC |
| [OpenClaw main](https://github.com/openclaw/openclaw/tree/e3f342a97f426d678c3dc1cb656003ae71567b37) | `e3f342a97f426d678c3dc1cb656003ae71567b37` | Development snapshot committed 2026-12-19 21:40:08 UTC |

## How to read the evidence

[History](history.json) records 181 distinct path-limited commits across both directions of each pair. [trace.py](trace.py) measures raw Git paths under six Memory Core and SDK roots, without rename detection. Its commit search adds five host paths or globs for configuration, flushes and the session hook. The test subset counts paths ending in `.test.ts`. Other fixtures, specially named tests and helpers can fall outside that subset. This lens is narrower than the [source inventory](../inventory.md). File churn includes test rewrites and comment removals such as [#221123](https://github.com/openclaw/openclaw/pull/221123).

| Endpoints | Files before and after | Added / deleted / modified | Test subset in the same order | Right-only / left-only commits |
| --- | ---: | ---: | ---: | ---: |
| Pin to stable | 623 to 627 | 5 / 1 / 460 | 2 / 0 / 166 | 115 / 13 |
| Pin to main | 623 to 572 | 26 / 77 / 431 | 6 / 30 / 159 | 158 / 13 |
| Stable to main | 627 to 572 | 24 / 79 / 153 | 5 / 31 / 61 | 53 / 10 |

All three pairs diverge. The stable and main merge base is `13f30ffd8e4ddfa1d6e7ce8b9fdfd74642795910`. The pin shares `f1debfde108afe1ff4078abb6c247bd6cfa8cad2` with either newer snapshot. Read the actual endpoint files. For example, [#205016](https://github.com/openclaw/openclaw/pull/205016) already has a pin-side implementation (`40cb752ca7`) despite appearing under `7ff72b54d9` in later history. Stable and main contain separate commits for shutdown admission ([#224048](https://github.com/openclaw/openclaw/pull/224048)) and cold model identity ([#225764](https://github.com/openclaw/openclaw/pull/225764)). Similar subjects alone cannot prove the patches are equivalent.

[changes.json](changes.json) groups 106 distinct commits into 47 manual assessments. Of those groups, 32 use stable source anchors and 15 use main anchors. Each row describes a feature or failure mode, the previous and observed behavior, the affected Python code, compatibility and migration concerns, priority, effort and a test to require before adoption. Follow `observed_at` for source and test paths. Each commit's `reachable_from` identifies the exact snapshots containing that SHA. Related branch commits supply historical context. PR IDs are extracted from parenthesized subject references. A null ID means that convention supplied no link. Commit timestamps preserve the original Git offset.

The remaining 75 commit IDs have no individual adoption decision here. [Triage](triage.json) identifies 23 touching only test files in scope, 8 more limited to tests and their helpers, 22 sharing a pin-side PR reference, 2 inspected lint and documentation edits and 20 describing comment cleanup in the subject. The [classification rules](triage.py) apply in that order after matching review IDs. Shared PR references need patch comparison and the comment label cannot establish semantic equivalence. The register is a review queue. Its rows overlap and some describe superseded intermediate steps. Treat source-only conclusions as hypotheses until the required tests run. No row grants approval to change Python.

A [second pass](patches.json) examines the actual path-limited edits for all 75 remaining commits. Thirteen pairs share the same paths and changed lines. Ten pairs also share the Git patch ID. These comparisons ignore surrounding code. Among 22 cleanup commits, compiling 490 changed file pairs with comments removed produced 483 identical JavaScript outputs. Six had different formatting with equal parsed syntax. The remaining edit [renames an internal manager cleanup function](https://github.com/openclaw/openclaw/commit/3766eb4f08428f3a6332073f09626bac5b98f56f) and updates three calls. Review any name-based diagnostics separately. The other 27 commits touch test files or helpers in the tracked paths. Include their new cases when auditing the corresponding production change. This pass does not run the emitted programs, compare declarations or rule out unrelated changes outside the selected paths.

## A. Python against the pin

The primary parity record is the audit inventory, cross-language mappings and review findings. This directory adds small probes spanning all three upstream snapshots. They execute production functions selected by the TypeScript compiler from locked Git objects. The harness supplies only the dependencies and inputs described here. It does not start a gateway.

### A shared deletion defect

[Risk RISK-001](../reviews/deletion.json) starts with a `MEMORY.md` containing `Session ID: target\nRemove this note.\n\nKeep this note.\n`. The Python [scrubber](../../memory_remains/consolidation/forget.py#L305) scans through the separate paragraph. The preview leaves bytes unchanged. Applying once leaves an empty file. Repeating the operation cannot recover the missing note. The existing [heading test](../../tests/unit/test_forget_and_fence.py#L206) exercises a different branch.

[The 14 cases](forget.json) pair LF and CRLF with seven boundaries. Each case uses a fresh Python workspace, a real ledger and `forget_memory_entries` for preview, apply and repeat. Upstream receives the same text in `scrubMemoryContent`. The expected surviving suffix includes the original separator. The table counts exact suffixes retained.

| Boundary | Python | Pin | Stable | Main |
| --- | ---: | ---: | ---: | ---: |
| Empty line, whitespace or horizontal rule | 0/6 | 0/6 | 6/6 | 6/6 |
| Bulleted or numbered top-level item | 0/4 | 0/4 | 0/4 | 4/4 |
| Heading or next session label | 4/4 | 4/4 | 4/4 | 4/4 |
| Total | 4/14 | 4/14 | 10/14 | 14/14 |

Python and the pin produced identical bytes in all 14. This experiment covers unindexed notes without provenance records, imports, code blocks or historical quotation hashes. Only Python performed file rewrites. No inference about upstream filesystem transactions, links or reindexing follows from this experiment.

**P0 recommendation**. Hold destructive use for ambiguous plain blocks. Backport the stronger list and paragraph boundaries in UP-01 and UP-02 together, retain the SDK's lineage checks and show the exact affected ranges at preview. Require independent tests for unselected citations, indented continuation, mixed newlines, malformed bytes, concurrent edits, restart and reindex. Preserve recoverable backups before any repair. Existing data loss cannot be reversed by updating the scanner.

## B. Pin to stable

The [frozen release notes](https://github.com/openclaw/openclaw/blob/012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76/CHANGELOG/2026.12.16.md#L26) explicitly mention paragraph boundaries. The [release-line patch](https://github.com/openclaw/openclaw/commit/a72752fc76d53eecbf30a6e016bd95a7e0696a0e) cites issue #226159 and credits #226161. Its [regression cases](https://github.com/openclaw/openclaw/blob/012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76/extensions/memory-core/src/memory-forget.test.ts#L110-L133) exercise separators and a real rewrite. The later [main tests](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/memory-forget.test.ts#L95-L190) cover additional adjacent entries and promotion boundaries.

| Stable changes | SDK implication and adoption order |
| --- | --- |
| UP-03, UP-04, UP-06 | Preserve trust across explicit recall and subsequent writes. Authenticate ownership before accepting an edit to quarantined data. Review merged `excludePaths` and the default omission of `memory/dreaming` across enumeration, watcher updates and index invalidation. A search exclusion still needs separate Forget handling. |
| UP-07 through UP-11 | Backfill journals distinguish replay from a genuinely new transcript. Verify crash recovery, indexing races and safe promotion writes first. Evaluate sweep telemetry and better signal filtering separately for retained Dreaming. |
| UP-12 through UP-14 | Search diagnostics move out of model text. Prompt guidance moves toward tool descriptions. Update both sides of a host contract together, including empty-query handling and citation behavior. Resolve existing pin discrepancies first. |
| UP-15 through UP-21, UP-39 | A retry floor larger than the remaining budget should terminate retries. Inactive billing is terminal. Bind the on-disk vector namespace to resolved model identity and width. Require cold-open and provider-switch tests before reusing cached vectors. Keep media, managed providers and PostgreSQL as separate scope decisions. |
| UP-22, UP-23, UP-36 through UP-38 | Close admissions across managed stores before awaiting shutdown, bound large Forget work and preserve the final revision check. Measure the impact of transcript enumeration and worker changes before translating host optimizations. |
| UP-25 through UP-27, UP-43, UP-44 | Coordinate idle and threshold compaction with checkpoints. Validate targets without creating files during preparation. Gate prompt reuse on authorization and provider state. Preserve private-session and timeout handling. Verify user quotes against original visible input. Recheck runtime compatibility on model fallback. |
| UP-46, UP-47 | Keep the backfill type-only move and Dreaming settings panel links with the TypeScript host. Neither requires an SDK storage change. |

The [stable changelog](https://github.com/openclaw/openclaw/blob/012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76/CHANGELOG/2026.12.16.md#L53-L54) names index aliases, embedding widths, billing and large Forget operations. The Memory Core package manifest changes TypeBox 1.4.3 to 1.4.5, Kysely 0.29.7 to 0.29.9 and both Solid packages from 2.0.0-rc.18 to 2.0.5. These are implementation dependencies. The Python review concerns observable validation and storage semantics.

### Retry budgets and billing errors

[Nine deterministic provider cases](retries.json) exercise the real retry policy with synthetic exceptions, a fixed random draw of 0.5 and a callback that records each delay in milliseconds. The upstream policy uses the scheduler from the corresponding Git revision. The adapter omits the host's database admission check and error history wrapper. No provider, timer, adapter translation or external service is involved.

The SDK and pin produced the same attempts, wait sequence and outcome in all nine cases. The two newer snapshots agree with them on four controls. In five others, Python and the pin attempt a call that the newer versions suppress.

| Synthetic response | SDK and pin requested waits | Stable and main requested waits |
| --- | --- | --- |
| Query floor 7,999 or 8,000 | 8,000 | 8,000 |
| Query floor 8,001 | 8,000 | Stop without retry |
| Query floors 5,000 then 3,001 | 5,500 then 2,500 | 5,500 then stop |
| Query floors 8,000 then 1 | 8,000 then 0 | 8,000 then stop |
| HTTP 429 with inactive billing code or nested flag | 500 | Stop without retry |
| HTTP 429 with insufficient quota and no hint | Stop without retry | Stop without retry |
| Index floor 8,001 | 8,802 | 8,802 |

The simulated provider succeeds after exhausting the programmed failures. That success can hide the premature retry. Review [#222204](https://github.com/openclaw/openclaw/pull/222204) and [#212493](https://github.com/openclaw/openclaw/pull/212493) together. Check the remaining budget before invoking sleep and keep terminal billing metadata across exception wrappers. Test real adapter classification separately.

## C. Pin to main and differences from stable

Main combines many post-pin changes with later removals and rewrites. Stable still includes Dreaming and automatic quarantine. In main [#225963](https://github.com/openclaw/openclaw/pull/225963) deprecates automatic quarantine lookup and preserves historical write evidence used by Forget. Retain Python's safeguards pending an explicit trust decision. A rollback or migration must preserve historical writes and promotion exclusions. The [main manifest](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/package.json) adds `markdown-it` 15.0.3. Its OpenClaw peer minimum is 2026.12.15 while the stable manifest asks for 2026.12.16. A version constraint alone cannot establish release ancestry.

| Main work | Decision |
| --- | --- |
| UP-02, UP-05, UP-24 | Prioritize safe block boundaries. Preserve Python's stricter trust policy and verify index-only purge invalidation with a surviving note after restart. |
| UP-28 through UP-31, UP-40 | Keep retry text stable, validate cached tools after permission changes and separate requester-specific preferences from shared workspace files. A host must actually expose a private tool before a prompt recommends it. Stable already carries one fallback-compaction fix from #226137. |
| UP-32, UP-33, UP-42 | Retain opt-in SDK consolidation. Treat explicit session imports, durable deletion receipts and standing intents as independent facilities. |
| UP-34, UP-35, UP-41, UP-45 | Consider cooperative cancellation with a defined commit point. Check reset capture and lock behavior. Require an explicit product decision before adding cross-agent Knowledge import. Distinguish failed connections from metered work in host fallback telemetry. |

### Query-aware evidence windows

The [six sample rows](snippets.json) compare a real in-memory Python SQLite FTS5 `unicode61` query with the TypeScript projection of the same already-matched row. The Python snippet equals the pin and stable in all six. Main agrees in the short and tied examples. It selects stronger evidence in the other four, including a long single line, a later line, a surrogate-pair boundary and a diacritic case. [#217264](https://github.com/openclaw/openclaw/pull/217264) and [#225777](https://github.com/openclaw/openclaw/pull/225777) affect the [keyword branch](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/memory/manager-search.ts#L463-L485). The probe compares `displaySnippet` when present, falling back to `snippet`, with a 700 UTF-16 unit budget. The raw fields remain in the capture.

Assess UP-29 as a retrieval quality improvement. Test line citations, partial and final hybrid results, token budgets and unchanged ranking independently, including the [upstream buried-answer cases](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/memory/manager-keyword-retrieval.test.ts#L47-L88). This probe does not cover candidate ordering, vector search, path-only hits, trigram or PostgreSQL.

## Dreaming retirement and shared workspaces

**Release boundary.** Every sampled tag from `v2026.12.4` through `v2026.12.16`, plus `v2026.12.6-1`, `v2026.12.18-beta.1` and `v2026.12.18-beta.2`, contains `extensions/memory-core/src/dreaming.ts` and calls `registerShortTermPromotionDreaming(api)`. The [stable entrypoint](https://github.com/openclaw/openclaw/blob/012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76/extensions/memory-core/index.ts#L290) confirms this. Main has neither. [Main documentation](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/docs/concepts/memory.md#L356-L373) places the boundary after 2026.12.15 and 2026.12.18-beta.1. The later stable and beta source tags contradict that cutoff. Use the actual build's registration and migration code. The tag scan checks source presence only, with no assumption about publication of a beta artifact or activation by default.

**Evidence for removal.** [PR #222218](https://github.com/openclaw/openclaw/pull/222218), merged as [c2aa033e5b](https://github.com/openclaw/openclaw/commit/c2aa033e5be6cf4da67d745312a6d82f88326828) on December 17, reports 2,974 candidate appearances over 30 nights with no recorded promotion in one active workspace. The author also cites scheduler, diary and maintenance costs. This single observation provides no general estimate of promotion quality. [#226399](https://github.com/openclaw/openclaw/pull/226399) and [#226674](https://github.com/openclaw/openclaw/pull/226674) refine migration and cleanup. No bundled automatic replacement is installed.

**What survives.** Recognized scheduled sweeps, generated excerpts, machine stores and obsolete settings can be retired. The documented migration preserves `MEMORY.md` and previous promotions, daily files, the editable diary, original transcripts, existing reports, manual imports, rollback receipts and Forget exclusions. It retains source references and hashes for exact quotation matching. Search, flushes and standing intents continue independently. The [main entrypoint](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/index.ts#L299-L314) registers standing intents before the ordinary ownership return.

[Explicit session imports](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/docs/cli/memory.md#L374-L401) take eligible owner and agent messages and publish Markdown under `memory/session-backfill/<agent-id>/YYYY-MM-DD.md`. This makes imported excerpts searchable by Memory Core even with transcript search disabled. Preview near midnight using the user's timezone. Rollback rewinds the cursor and removes unchanged excerpts. Forget must separately prevent future re-import. Porting this workflow would require explicit admission, path and privacy tests before hosting it alongside Python Dreaming.

**Measured compatibility risk.** The [retirement experiment](retirement.json) opens a new Python workspace with `dreaming=True`, writes one synthetic daily note, searches for it and drains on close. Light, REM and Deep all completed. The main [retirement selector](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/migration/doctor-retired-memory-files.ts#L55) recognized all three real SDK files under `memory/.dreams`, namely `daily-ingestion.json`, `phase-signals.json` and `short-term-recall.json`. Copies with an unknown `externalOwner` field were all rejected. That control only tests the schema check.

The probe exposed a read-only adapter simulating ordinary single-link files. It never called a removal method. The [Doctor migration](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/migration/doctor-dreaming-state.ts#L229-L276) can remove eligible sources during apply. Its [startup path](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/migration/doctor-dreaming-state.ts#L338-L348) skips this migration. Recognition alone cannot establish actual removal in a complete upgrade.

**Recommendation.** Keep Python's [opt-in queue and lock management](../../memory_remains/consolidation/automatic.py#L107-L181) and [subject-scoped promotion tests](../../tests/unit/test_automatic_dreaming.py#L28). Repeated grounded recall and user-scoped reindexing have independent SDK value. Take ownership of promotion quality metrics, phase and scheduler compatibility, cancellation, owner-scoped draining, restart safety, private input filters, lineage, tombstones and backup recovery. Track future divergence as a product decision. Isolate the SDK's active machine state before a shared workspace upgrade, back up data and verify restoration. Never apply the upstream retirement cleanup to live SDK stores. No production behavior changed in this audit.

## Reproduction

From the repository root, use an environment with the SDK and test dependencies, Node, npm, Git and SQLite FTS5. Use trusted copies of the frozen objects. The source probes execute selected upstream code. Set `PINNED`, `STABLE` and `HEAD_ROOT` to local OpenClaw Git repositories containing the relevant objects. A single repository with all objects can supply all three paths.

```sh
npm ci --prefix audit --ignore-scripts --no-audit --no-fund
python -m pytest -q audit/tests/test_evolution.py
python -m audit.evolution.triage | cmp audit/evolution/triage.json -
python -m audit.evolution.forget "$PINNED" "$STABLE" "$HEAD_ROOT" | cmp audit/evolution/forget.json -
python -m audit.evolution.snippets "$PINNED" "$STABLE" "$HEAD_ROOT" | cmp audit/evolution/snippets.json -
python -m audit.evolution.retries "$PINNED" "$STABLE" "$HEAD_ROOT" | cmp audit/evolution/retries.json -
python -m pytest -q tests/unit/test_automatic_dreaming.py tests/unit/test_forget_and_fence.py
```

The two SDK test modules passed 31 tests in this review. The separate safety check below intentionally exits **1** on the historical Python revision. A successful byte comparison of frozen observations measures reproducibility and does not clear the defect.

```sh
python -m audit.evolution.forget "$PINNED" "$STABLE" "$HEAD_ROOT" --check
```

The read-only migration probe needs the same TypeBox version and npm archive integrity as the main lockfile. Install it in a separate temporary prefix. Compare phases and recognized filenames. Timestamps and derived SDK state vary per run.

```sh
TYPEBOX=$(mktemp -d)
npm install --prefix "$TYPEBOX" --ignore-scripts --no-fund --no-audit typebox@1.4.5
python -m audit.evolution.retirement "$HEAD_ROOT" "$TYPEBOX"
```

To reproduce Git history from scratch, use a separate temporary object database. This step needs network access unless you already have the tags, objects and common ancestry. The generator rejects a shallow boundary within a compared symmetric difference.

```sh
HISTORY=$(mktemp -d)
git -C "$HISTORY" init -q
git -C "$HISTORY" remote add origin https://github.com/openclaw/openclaw.git
git -C "$HISTORY" config remote.origin.promisor true
git -C "$HISTORY" config remote.origin.partialclonefilter blob:none
git -C "$HISTORY" fetch --no-tags --filter=blob:none --shallow-since=2026-11-20 origin \
  '+refs/tags/v2026.12.*:refs/tags/v2026.12.*' \
  e3f342a97f426d678c3dc1cb656003ae71567b37:refs/heads/frozen-main
python -m audit.evolution.trace "$HISTORY" | cmp audit/evolution/history.json -
python -m audit.evolution.patches "$HISTORY" --fetch-missing | cmp audit/evolution/patches.json -
```

For a new baseline, keep this capture and its SHA locks intact. Run the audit's upstream comparison for the new pair, inspect changed declarations and callers, and review trust and state migrations separately. Reauthorize each affected regression fixture against the new source before using it to certify an upgrade.
