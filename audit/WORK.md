# Proposed work packages

The ordering below is an engineering judgment. The generated `backlog.md` and `backlog.json` hold 146 individual follow-ups, including candidate evidence gaps. Several records describe the same behavior. Use a single implementation ticket for each common cause and attach all related IDs. [Source reviews](reviews/), [paired case triage](probes/triage.json) and [change groups](evolution/changes.json) identify files, function anchors, supporting tests, severity, impact, estimated complexity and reproduction. [Approved decisions](deviations.json) retain their original scope. No implementation work is authorized by this queue.

S covers one local contract, M a small group of collaborating paths, L a stateful change with integration tests and XL a migration or new backend. These are relative engineering estimates. Do not infer calendar dates or incident frequency.

## 1. Protect retained memory during deletion · P0 · L

**Owners and inputs** — Forget and storage maintainers. Begin with [LIFE-001 and LIFE-002](reviews/lifecycle.json), [RISK-001](reviews/deletion.json), UP-01, UP-02, UP-23, UP-24 and UP-38. Inspect the Markdown range selector in `memory_remains/consolidation/forget.py` and upstream `memory-forget-content.ts`. Review the transaction boundary, repair and reindex paths before enabling a write.

**Immediate operational guidance** — Preserve a recoverable filesystem snapshot and suspend unattended destructive Forget on mixed notes. A preview count alone cannot tell the operator which unrelated bytes would disappear. Avoid copying private content into generic logs.

**Acceptance** — Preserve every unrelated byte in all 15 controls, including LF, CRLF, an empty second ID, paragraphs and independent lists. Add nested lists, Markdown fences, quoted references, ownership conflicts and incomplete files. Compare preview plans with applied ranges. Reapply with no further changes. Interrupt separately before and after each durable step. Reopen populated FTS, vector, cache, recall, session and provenance tables. Rebuild and attempt historical reimport. Require zero resurrection and exact survival of the control records. Document the stronger behavior against the buggy pin.

## 2. Establish privacy and host authority · P1 · L

**Dependencies** — Session, bootstrap and host maintainers need to agree on a single owner for identity. This can proceed alongside package 1. Cover LIFE-004, LIFE-005, LIFE-015, LIFE-016, LIFE-022, HOST-004, PRIV-001, PRIV-002, SEARCH-004 and UP-03 through UP-06.

**Scope** — Reconcile catalog state and the incoming privacy request before writes or observation. Separate ordinary and volatile identifiers. Exercise legacy and automatic Dreaming, disabled writes, conflicting plugin overrides, personal overlays, linked agents and sessions with the same filename. Decide whether the default search source includes sessions. Keep user authorization independent of source selection. Retain masking of registered secrets, containment and quarantine until an explicit safety review.

**Acceptance** — Repeat the [privacy matrix](privacy/README.md). Require absence of private query content, digests, observer events and durable results across restart. Verify all legitimate same-owner and explicit-sharing controls. Rerun all four accepted masking routes, including live, history and replay projections. Require host identity revalidation after a profile read.

## 3. Repair embedding attribution and publication · P1 · L

**Dependencies** — Provider, cache and index maintainers. Inspect SEARCH-003, SEARCH-006, SEARCH-014 through SEARCH-020 and SEARCH-028. Evaluate UP-08, UP-15 through UP-20, UP-22 and UP-34 separately from the pinned fixes. Package 1 supplies the non-resurrection checks for the repair.

**Scope** — Validate positional batches or complete integer permutations and dimensions before any publication. Reject mixed, boolean, negative, repeated, incomplete and out-of-range indexes. Fault the provider before and after each batch split. Define how to invalidate previously poisoned cache generations and retain good rows. Honor aggregate token limits, cap-aware splitting and permanent provider failures.

**Acceptance** — Run the [11-process study](provider/README.md). Malformed batches leave zero new cache or chunk rows. A repaired index keeps the correct first note across ordinary reopen, forced refresh and a second reopen with the cache enabled. Include billing failures, retry floors, cache capacity, profile changes and cancellation. Simulate a swap failure with readers attached. Check that provenance and ordering survive rollback.

## 4. Correct the caller-visible contract · P1 · M–L

**Dependencies** — Bootstrap, tools and search maintainers. Use HOST-001 through HOST-006, LIFE-012, SEARCH-001, SEARCH-002, SEARCH-005, SEARCH-007 through SEARCH-009 and SEARCH-021 through SEARCH-027. Pair package 2's source policy with prompt updates. Track UP-12 through UP-14 and UP-29 through UP-31 separately.

**Scope** — Prepare count arguments by presence in the documented order. Align prompt conditions, optional corpus handling, current preferences, transient file reads, script boundaries, whitespace and FTS error fallback. Preserve useful Python diagnostics through an explicit decision. Treat main's query-aware snippet windows as an optional new behavior pending a pinned contract.

**Acceptance** — Run real tool dispatch with zero, negative, null and conflicting aliases, full serialized output and matching visibility. Recheck the 32 recovered prompt cases, source-unavailable errors, retained directives and mixed-script ranking before and after reopening. Verify the exact citation, selected range and result budget. Preserve seeded ranking agreements. Test a recoverable workspace read, permanent denial, symlink and file replacement.

## 5. Complete session ingestion and consolidation recovery · P1 · XL

**Dependencies** — Requires packages 1 and 2 for durable deletion and identity. Use LIFE-002 through LIFE-011 and LIFE-013 through LIFE-023, plus UP-07, UP-09, UP-10, UP-32, UP-33 and UP-35 through UP-39. Separate feature retention from import policy.

**Scope** — Specify import preview, rewind receipts, batch limits, reset baselines, grounded-only cleanup, diary deduplication and rollback. Align duplicate candidate merging, claim identity, model timeout and provenance. Keep `dreaming=True` useful if upstream no longer provides a scheduler. Decide explicitly whether pending sweeps must survive a crash.

**Acceptance** — Replay the same archive twice, include deleted and private sessions, interrupt each stage, and roll back only the affected batch. Verify unchanged unrelated diary entries and index consistency. Compare automatic sweeps with deterministic manual phases. Repeat the [failure and concurrency matrix](automatic/README.md) in separate processes. Test a copied shared workspace against a dry-run migration selector before allowing cleanup. Require an explicit export and retention decision for all three identified artifacts.

## 6. Specify host scheduling, flush and compaction · P2 with privacy dependencies · L

**Dependencies** — Host-owned scheduling and SDK persistence must agree on the receipt authority. Review HOST-007 through HOST-011, FLUSH-001 through FLUSH-004 and UP-25 through UP-28, UP-40 and UP-42. Resolve package 2 before enabling cross-session delivery.

**Acceptance** — Compare an unavailable store, an empty transcript and current usage independently. Include a forced recovery below the threshold, inconsistent clocks, local midnight, repeated resets, cancellation and a lost acknowledgement after a real append. Preserve pending and completed tool calls through restart. Use the [paired heartbeat checks](heartbeat/README.md) with two processes, a busy target and a failed settlement. Prevent duplicate sends, recover abandoned jobs and disclose uncertain delivery explicitly.

## 7. Make optional capability decisions · P2–P3 · XL

**Dependencies** — SEARCH-010 through SEARCH-015, SEARCH-030 and UP-19 through UP-21. Depend on package 3 before adding new persistence modes. Obtain a separate product decision for trigram search, structured media, PostgreSQL, remote provider discovery and additional source roots.

**Acceptance** — Publish a support matrix. Either document the unavailable mode and reject requests clearly or run independent provider and backend suites with identical fixtures, migrations, authorization, cancellation, rollback and publication tests. File detection alone does not satisfy a media indexing contract. Keep Python-only cooldown partitioning and containment subject to explicit retention review.

## Continuous verification work

In parallel, prioritize the 76 behavior topics without an attached reference and resolve ambiguous pairings by risk. Review all 5,910 unresolved upstream test definitions, starting with the destructive, privacy and persistence paths. Retain both an independent safety invariant and an upstream comparison for every irreversible change. Add native branch data and a production-path differential harness for restart and competing writers. Record the exact upstream version, SDK commit, projection, method and unavailable portions for every new result. Do not mark a queue item resolved until its regression and acceptance criteria have new evidence or the project records a decision.
