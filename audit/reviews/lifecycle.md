# Session memory, recall, Dreaming and deletion

> **Historical study.** The findings below describe the original SDK revision. See the [December 21 review](README.md) and [current records](lifecycle.json) for the latest assessment.

**Block unsafe deletion first.** The pinned plugin and the SDK report the same deletion count even when Python removes an extra sentence. Preview alone cannot establish safety. A separate plain-paragraph loss affects both implementations. Resolve both boundaries before using the operation on irrecoverable files. Also prioritize the incognito recording path and the archive cleanup gap.

The [23 review records](lifecycle.json) identify the compared symbols, exact source lines, relevant tests, triggering inputs, history, risk, proposed change and regression criteria. The comparison uses OpenClaw `v2026.12.4` at `ba32dcf00f` and Python at `d51d9a6055`. These records describe selected responsibilities. Their status does not certify whole files. Findings against later revisions belong in the separate evolution review.

## Paired state transitions

The [replay](replay_lifecycle.py) calls the installed pin's real plugin exports with its keyed-state test host and the production Python functions in isolated temporary workspaces. It executes locally with synthetic data and no model, remote embedding provider or live user state. Use a clean checkout of the exact pinned commit with its frozen pnpm dependencies installed, the SDK test environment and Node 24.22.1. From the SDK root run

```sh
TZ=UTC python -m audit.reviews.replay_lifecycle /path/to/pinned --node /path/to/node > lifecycle-run.json
```

The process returns 1 when any comparison differs, 0 when all match and 2 for an input or runtime error. [Captured output](evidence/lifecycle.json) includes the inputs, source identities, runtime versions, raw compared fields and five outcomes. The two observed mismatches make the expected exit code 1 for this revision. Never update the expected data from a failing run without reviewing it.

| Observation | Pinned result | Python result | Scope |
| --- | --- | --- | --- |
| `regular` | Retains the next heading and public note | Same | Preview, apply and repeat with full receipt and file text |
| `legacy` | Retains the next populated session label and body | Same | Same three operations |
| `emptyId` | Retains `Session ID:\nKeep this.\n# End\n` | Only `# End\n` survives | LIFE-001, P0 |
| `ranking` | Corpus before daily, both 0.5580951484430731 | Same complete ordered candidates | LIFE-019, score and count gates deliberately set to zero |
| `repair` | Only the daily key survives both calls | The corpus key also survives both calls | LIFE-002, P1 |

Each side uses one fresh workspace. The script overwrites the dated file for each case in order, reuses the unresolved session identifier `target`, then seeds the two recall rows. It compares JSON recursively with exact numeric equality, preserving array order and distinguishing booleans from numbers. The repair projection compares change flags, archive flags, warnings and sorted surviving recall keys. Randomized archive paths, file permissions, runtime logs, crash safety and phase-signal bytes are outside that projection. These five observations are a separate experiment and must not inflate any release-suite denominator.

### Deletion and repair

The `emptyId` input is `# Session ID: target\nRemove this.\nSession ID:\nKeep this.\n# End\n`. Both preview and apply report one affected file and one affected entry. Preview leaves the text intact. Repeat reports zero affected files even after the SDK erased additional content. At `forget.py:356` the scan needs a nonempty ID to stop, while `memory-forget-content.ts` recognizes the label alone. Treat an ambiguous neighbor conservatively and compare surviving bytes. [RISK-001](deletion.json) covers the distinct plain-block issue inherited from the pin.

The repair case uses a real `memory/.dreams/session-corpus/2026-04-01.txt` file and a daily control. Both sides report an archive on pass one, no change on pass two and no warnings. The native operation prunes stale evidence under the mutation lock. Python's public artifact mover leaves the orphan in the recall store. A later filter can independently reject that row. No successful promotion of deleted content was established. A repair test must exercise the retained alternate-source case before removal, then inject a failed phase write, retry, reopen and verify exact survivors.

The deletion receipts here contain zero index, vector, FTS, cache and origin rows. Existing Python tests exercise those paths separately. A paired run with mixed session lineage, a populated vector extension, interrupted index mutation and subsequent reindex is still needed to establish non-resurrection across storage backends.

## What enabling Dreaming does

| Entry point | Trigger and scheduling | Work and persistence |
| --- | --- | --- |
| Pinned managed plugin | Managed cron defaults to `0 3 * * *`. The before-reply hook requires a trusted cron or heartbeat trigger carrying the internal event. Service startup reconciles cron and service shutdown joins tracked tasks. | Resolves workspace owners and plugin policy. Can discover transcripts, call the agent runtime, consolidate memory and append a narrative. |
| Python managed turn | Host passes trigger, event, workspaces, policy and callbacks. A cron caller can dispatch narrative work. Heartbeat waits for it. | Runs the shared phase pipeline. A disabled cron gets a handled reason. A disabled heartbeat returns `None`. A zero Deep limit bypasses all phases. |
| Python manual sweep | The caller selects a phase and supplies options. | One invocation. Unless a policy is supplied, the manual Deep path uses default promotion thresholds without the managed age gate. The caller owns scheduling, ingestion and model adapters. |
| Python `dreaming=True` | Off by default. The first signal opens a fixed 30-second window per handle. A lazy process-wide daemon runs a synthetic heartbeat for one workspace. | Uses persisted daily and recall evidence, default phase options, the bound index and available provenance. No automatic model or live transcript provider is supplied. |
| Python `HostKit` with only `dreaming_enabled=True` | Tool recall tracking only. | Can write recall rows and emit query-bearing observer events. No phase worker is started. See LIFE-005. |

See [usage](../../docs/usage.md), [automatic worker](../../memory_remains/consolidation/automatic.py), [managed turn](../../memory_remains/consolidation/managed_dreaming.py) and LIFE-004, LIFE-008, LIFE-009, LIFE-014 and LIFE-017. Pin-specific scheduling comes from `src/memory-host-sdk/dreaming.ts:22,245` and `extensions/memory-core/src/dreaming.ts:371,614`. The custom-slot opt-out bug affects the OpenClaw-shaped configuration importer. The SDK switch is an independent activation decision.

### Queue and shutdown

A recorded eligible recall, a curated daily append, a saved summary, a successful host flush append or a saved reset note can request a run. Opening a handle does not start a thread. Activity on the same pending handle preserves its original deadline. Two handles can have different trust ledgers even for the same path. The worker removes the selected batch before executing it, allowing new activity to request another turn. A slow run delays other handles in that process.

The automatic job acquires the workspace's `memory/.dreams/automatic.lock` and the index lock. The managed phases have their own shorter locks. Observer callbacks run after the outer locks are released. Closing disables new work and brings outstanding work for that handle forward. A nonworker caller waits for settlement. The thread avoids waiting on itself. A forced exit can lose pending work, and opening alone does not replay a dropped batch. Published notes can still contribute to a later cycle. A failed observer or run is logged by error type. There is no persistent retry queue.

The automatic and host suites cover one recall during streaming, batching, sibling handles, writes during completion, an invalid report path, preserving the session index, callbacks outside the lock, private live context and closing a managed owner. These Python tests cannot establish equivalent Gateway scheduling. Process death during publication, cross-process cancellation, lock interruption and multi-workspace starvation remain open.

### Phase boundaries and scoring

1. Managed Light and REM ingest enabled sources before publication. Light defaults to a two-day lookback, limit 100 and similarity 0.9. REM defaults to seven days and limit 10. An ingestion failure can leave prior successful input available for publication. A report failure stops later publication. Either failure skips Deep in that workspace. Already prepared narrative material can still be combined.
2. Light's duplicate grouping changes observable metadata in `dream-dedupe/duplicate` and `dream-dedupe/boundary`. The pin keeps the first maximum of 0.4 and the first query lists. Python reports 0.5 and combines the two lists of identities. This observation concerns grouped evidence. A downstream score change has not been shown. REM's separate truth selector uses duplicate threshold 0.88 and confidence floor 0.45. LIFE-018 records the four weights.
3. Deep defaults to ten candidates, minimum score 0.75, three total signals, three distinct user queries, 14-day recency half-life and 30-day maximum age. Daily and grounded signals count toward frequency. Their synthetic queries cannot satisfy user diversity. The promotion text estimate caps each snippet at 160 tokens by default. The prior-entry loss guard defaults to 0.25.
4. Both inspected score expressions weight frequency, relevance, diversity, recency, consolidation and concepts by 0.24, 0.30, 0.15, 0.15, 0.10 and 0.06. Frequency is capped `log1p(signals) / log1p(10)`. Consolidation takes the higher of day evidence and capped `groundedCount / 3`. Light and REM add decaying boosts up to 0.06 and 0.09. The raw score gates admission before clipping. Ties use descending recall count then locale path order. The replay covers a single unboosted tie.
5. With a completion callback and a workspace owner, the managed SDK can use a model plan. Inspect `dreaming-consolidation.ts` and `llm_consolidation.py` for plan validation, merging, loss protection and application. The automatic path uses deterministic promotion. The publication path rechecks sources and memory preimages and updates promotion state. The resulting index refresh can fail after a successful file write. Test lineage and file survival separately from index freshness.
6. Phase output can include managed diary sections, dated files under `memory/dreaming/` and completion events. A successful narrative may depend on a callback deadline. LIFE-014 records a fixed Python request of 60000 ms versus the host-resolved value. Existing managed message comparisons do not establish identical timeout handling, fallback models or cancellation.

## Session and recall boundaries

**Discovery and admission.** Compare `session-ingestion.ts:134,201,302,327` with [session_ingestion.py](../../memory_remains/consolidation/session_ingestion.py). The native adapter accepts an explicit purpose and carries a content revision. The SDK's live collector checks for interactive, active, non-checkpoint transcripts in the adapter and caller together. Generated cron and narrative exports are excluded at scan time. Foreign JSONL has no authenticated session origin. Channel and chat-type exclusion depends on the host metadata adapter. The pin batches those lookups by agent and store and verifies a supplied session key. SDK hosts must ensure their lookup resolves the correct session.

**Checkpoints.** The ordinary file fast path checks mtime, size, a nonempty saved hash and completion unless content verification is requested. Both distinguish a missing source from a transient read failure after stat. Prefix hashes permit append-only progress. Python materializes the entry, while OpenClaw streams. With a logical SQLite source, Python reported `absent` before invoking a supplied builder. LIFE-021 describes this concrete boundary. Search over a separately bound catalog is a different path. Compressed archive recovery, simultaneous replacement during decoding, file generation changes, quiet-period scheduling and migration of old cursor state need paired filesystem tests.

**Backfill and reset.** LIFE-010, LIFE-011 and LIFE-023 separate candidate preparation from a bounded import preview, application, rollback and reapplication. Python helpers can reserve origins and build diary fragments. They cannot independently rewind import checkpoints or remove only marked backfill blocks. A manual reset in the native hook waits for capture and can acknowledge before writing. The SDK caller sees a synchronous result. The host owns the final session key, trusted provenance, deferred acknowledgement and redaction. A shared transcript filename is also a conservative SDK alias check. Preserve it while testing whether the same filename across distinct roots should imply shared content.

**Recall state.** Both source paths bound query digests to 32, recent days to 16, snippets to 800 UTF-16 units and retained rows to 512. Python filters phase evidence idle for more than 30 days. Admission, normalization, recording, ranking and promotion are distinct contracts. The [paired recorder](../probes/state/recall.py) tests the persisted row after a synthetic hit. Nested dated paths and a corpus filename with a backup suffix can enter the SDK store. A leading `U+FEFF` on a user turn also changes rejection. Embedded `U+FEFF` and `U+0085` change claim identity. See LIFE-003 and LIFE-006. This evidence establishes a difference before ranking. Resolving changed claim keys requires a migration and deletion strategy.

**Trust and provenance.** LIFE-016 records explicit SDK containment checks for subject storage. LIFE-022 describes a narrower low-level contract. With a bound ledger, the recorder checks tombstones under a publication guard and reserves origins before publication. Without one, a supplied session origin is ignored. Verify the concrete host wiring before asserting a deletion guarantee. A correct result for an authenticated catalog gives no such guarantee for an independently supplied hit.

## Private search under the two Python flags

LIFE-005 is a reproduced SDK behavior. The native search tool at `extensions/memory-core/src/tools.ts:448-478` records surfaced primary hits asynchronously for successful or partial searches with Dreaming enabled. That branch alone does not establish how a Gateway incognito session resolves its owner or store. Upstream parity for this combination remains `UNVERIFIED`. The test helpers pin the date, synthetic note and query. The counts are persisted recall rows after shutdown. The private columns exercise independent privacy signals.

| HostKit options | Incognito key only | Incognito entry only | Ordinary control |
| --- | ---: | ---: | ---: |
| Neither | 0 | 0 | 0 |
| `dreaming=True` | 0 | 0 | 2 |
| `dreaming_enabled=True` | 1 | 1 | 1 |
| Both true | 0 | 0 | 2 |

Automatic ordinary runs record the query and a daily ingestion signal. Both private legacy runs emitted a `memory.recall.recorded` event containing the plaintext synthetic query `kestrel`. The stored row contained the note snippet and a query digest. No separate plaintext query field in that row or cross-user disclosure was demonstrated. [HostKit._memory_search](../../memory_remains/host/kit.py#L523) only checks private identity inside the active automatic branch. The existing tests cover legacy tracking and automatic privacy separately.

Run this observer in the SDK test environment with only synthetic inputs.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains import SessionState
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from tests.unit.test_host_automatic_dreaming import NOW, _open, _search, _seed

private = "agent:main:dashboard:incognito-private"
ordinary = "agent:main:main"
for options in ({}, {"dreaming": True}, {"dreaming_enabled": True},
                {"dreaming": True, "dreaming_enabled": True}):
    for key, flag in [(private, False), (ordinary, True), (ordinary, False)]:
        with TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            _seed(root)
            events = []
            session = SessionState(session_key=key, session_id="private",
                                   entry={"incognito": flag})
            with _open(root, events, **options) as kit:
                _search(kit, session)
            rows = read_recall_store(recall_store_path(root), NOW)["entries"]
            print(options, key, flag, len(rows),
                  [(e["type"], e.get("query")) for e in events])
```

## Curated writes

[MemoryCurator](../../memory_remains/curation.py) performs deterministic insertion, replacement, removal, preference updates and daily appends. The extension guards write authority, refuses link targets, rejects a changed preimage and checks growing edits against both file and bootstrap budgets. Shrinking edits can repair an oversized profile. Failed index refresh after commit returns an error in the result. Retrying the whole write could duplicate a daily append. Preserve these protections.

The format of `USER.md` needs a separate decision. The pinned `docs/reference/templates/USER.md:19` and `AGENTS.md:62` direct the agent to keep current preferences only. `docs/concepts/memory-architecture.md:360` still mentions metadata. Python's `upsert_user_directive_text` keeps the superseded bullet with a marker and appends an active replacement. Passing `"- Prefer morning.\n"` as existing text with `supersede="Prefer morning."` raises `CurationError` because no active marked directive matches. This is evidence about SDK behavior and conflicting native instructions. A native deterministic upsert was not identified. LIFE-012 proposes a lossless migration independent of write safeguards.

## Test evidence and remaining uncertainty

Two targeted Python runs passed 410 and 97 cases respectively under `TZ=UTC`. These are local correctness checks, separate from the five paired observations and the shared probes. The unit suites cover host and automatic scheduling, ingestion helpers, ledger failures, session scope and archives, curation budgets and races, forget recovery, deterministic promotion and model-plan validation. The test lists in the review records also point to relevant native and integration suites. A reference in that list does not itself indicate execution.

The two targeted selections can be repeated in Bash from the SDK root.

```bash
TZ=UTC python -m pytest -q -p no:cacheprovider tests/unit/test_{automatic_dreaming,host_automatic_dreaming,dreaming_automation,dreaming_lookback,recall_store_integrity,recall_citation_boundary,promotion_ranking_options,promotion_apply,session_archive_codec,session_catalog,session_catalog_native_scope,session_memory_provenance,session_visibility,session_entry,session_memory,session_incognito_catalog,session_corpus_admission,session_redaction_revision,curation,curation_tools,curation_memory,host_curation_trust,forget_and_fence,forget_publication_guard,forget_embedding_cache,forget_current_index_plan,managed_forget_recovery,live_privacy}.py
TZ=UTC python -m pytest -q -p no:cacheprovider tests/unit/test_{origins_callers,ingestion_helpers,live_subject_consolidation,session_memory_save,deep_consolidation,llm_consolidation,consolidation,consolidation_markers}.py
```

Prioritize exact surviving content after deletion, absence of private side effects under every flag, tombstone checks during publication, archive cleanup and safe backfill rollback. Broader confidence still requires paired process interruption, writer races, real transcript stores, locale and timezone variations, index failure on reopen and cancellation of managed model work. No product behavior was changed by this review.
