# Application layer audit against OpenClaw v2026.12.4

The application layer grew by **780 net lines** from `11f348d` to `f20ecb2`. This pass reduced its footprint by **18 lines** from `d0a009c`. The [earlier pass](active-ablation.md) saved 36, for **54 net lines** since `3741b44`. No runtime code moved outside the application package. The public signatures, managed runner and Gedik application are unchanged. Two fallback edge cases are stricter, as described below.

OpenClaw [decides whether to run Active Memory][maybeResolveActiveRecall] and [exposes memory search][createMemorySearchTool]. An application can also bring its own transcript, access rules, preference evidence and database transaction. The helper cannot determine which of those records a host has just revoked. Those checks remain at the application boundary.

## Counting the change

Run `git diff --numstat <start> <end> -- memory_remains/application` and subtract deletions from additions. These are physical lines, including comments, imports and whitespace. Tests and documentation are separate. A negative entry in the last column means a smaller file.

| File | `11f348d` to `d0a009c` | `11f348d` to `f20ecb2` | This pass |
| --- | ---: | ---: | ---: |
| [`__init__.py`](../memory_remains/application/__init__.py) | 33 | 27 | −6 |
| [archive.py](../memory_remains/application/archive.py) | 210 | 200 | −10 |
| [native_records.py](../memory_remains/application/native_records.py) | 7 | 7 | 0 |
| [preferences.py](../memory_remains/application/preferences.py) | 133 | 130 | −3 |
| [provenance.py](../memory_remains/application/provenance.py) | 22 | 19 | −3 |
| [records.py](../memory_remains/application/records.py) | 0 | 2 | +2 |
| [retrieval.py](../memory_remains/application/retrieval.py) | 62 | 65 | +3 |
| [session.py](../memory_remains/application/session.py) | 6 | 6 | 0 |
| [sqlite_records.py](../memory_remains/application/sqlite_records.py) | 17 | 17 | 0 |
| [staging.py](../memory_remains/application/staging.py) | 223 | 222 | −1 |
| [stats.py](../memory_remains/application/stats.py) | 85 | 85 | 0 |
| **Total** | **798** | **780** | **−18** |

The original difference was +871/−73. The final difference is +870/−90. This pass alone was +53/−71. Intersecting zero-context Git hunks shows that 53 of the 71 deleted lines were in the original additions and 18 predated them. The saving measures package size. It does not count 18 identifiable lines of new functionality as expendable.

## Function map

The comparison covers 48 added, changed or removed Python function definitions in the original diff, including nested functions. It compares Python syntax trees by qualified name, so moving a nested edit is visible at both names. Aliases, data structures and extra helpers touched during this pass are described alongside them. Each link goes to the nearest original TypeScript function in [the pinned source](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). Functional similarities do not imply identical APIs or whole-product parity.

### Public entry points and records

| Python function | Nearest OpenClaw code | Decision |
| --- | --- | --- |
| `ApplicationMemory.temporary` | [MemoryIndexManager.get][get] | Keep. A disposable workspace isolates a host snapshot and closes on exceptions. |
| `ApplicationMemory.forget_many` | [forgetMemoryEntries] | Keep the public bulk operation and its dry run. The input is a set of external IDs. |
| `ApplicationMemory.recall` | [executeMemorySearchToolQuery] | Reuse the shared limit validator and import privacy checks directly. Keep separate strict and lexical score floors. |
| `ApplicationSession.recall_authorized` | [filterMemorySearchHitsBySessionVisibility] | Reject a private session before consuming host records or invoking a resolver. The application method itself is an alias to the archive function. |
| `RecordStore.search` | [search] | Retain the single entry into the existing shared ranker. |
| `RecordStore._search` | [searchCandidates] | Already removed in the earlier reduction. No second saving to claim. |

`_record_ids` now checks record type and unique valid IDs for both `RecordStore._write` and authorized admission. A write still rejects conflicts with deletions and validates text, session and lineage. `RecordStore._visible` calls the SDK privacy policy directly. The explicit `preferences.is_private` export remains available to strict type checkers.

### Archive admission and retrieval

| Python function | Nearest OpenClaw code | Decision |
| --- | --- | --- |
| `BatchEmbeddingProvider.__post_init__` | [createEmbeddingProvider], [buildMemoryEmbeddingBatches] | Validate the Python callback, model identity, dimensions and batch size. |
| `BatchEmbeddingProvider.cache_key_data` | [resolveMemoryIndexProviderIdentities], [computeProviderKey] | Keep encoder revision and preprocessing in the cache key. |
| `BatchEmbeddingProvider.embed_documents` | [embedMemoryDocuments], [isValidMemoryEmbedding] | Keep batch validation. Carry refusals through locks, encoding, matrix conversion and provider wrappers. |
| `BatchEmbeddingProvider.embed_query` | [embedMemoryQuery] | Continue routing a single query through the same validated adapter. |
| `_complete` | [checkLineage] | Remove records with missing sources and every affected descendant. An old index cannot grant current access. |
| `recall_authorized` | [executeMemorySearchToolQuery], [finalizeMemorySearchToolQuery] | Share ID validation. Keep a list during admission and build the lookup map once after reapproval. Preserve order and retirement-race handling. |
| `recall_authorized.current` | [isTrustedRecallRequester] | Keep the host revision and session privacy checks. |
| `recall_authorized.granted` | [filterMemorySearchHitsBySessionVisibility] | Recheck exact text, ancestors, visibility and retirement at release time. |
| `recall_authorized.may_encode` | [filterMemorySearchHitsBySessionVisibility] | Recheck before each batch, including the query. The host can withdraw permission between batches. |
| `SnapshotResolver.__call__` | [filterMemorySearchHitsBySessionVisibility] | Limit resolution to the approved snapshot. Cached text and a current grant serve different purposes. |
| `_call` | [isInvalidEmbeddingResponse], [resolveMemoryEmbeddingRetryBudget] | Use the core malformed-response error hierarchy. Stop on a scoped refusal or malformed response. Upstream classifies retries. The application also governs lexical fallback. |
| `index_pending` | [embedChunksWithBatch], [collectMemoryCachedEmbeddings] | Keep a fresh access check for each missing batch and the query, including unknown dimensions. |
| `validate_minimum_scores` | [selectHybridSearchResults] | Reject invalid thresholds before any snapshot write. |
| `rank` | [mergeHybridResults], [finalizeKeywordOnlyResults] | Keep separate floors. OpenClaw can relax keyword-only selection. A strict host request must honor its configured threshold. |

`_GrantRevoked` stops the request without falling back. `EncoderPermissionError` and `InvalidEmbeddingResponse` carry adapter-originated errors across wrappers. A trial that checked the outer provider class lost this signal in two reproductions. The final implementation restores these types. A raw, unscoped provider still follows its existing opt-in outage policy. No new helper model or routing mode was added.

### Deletion and staged publication

| Python function | Nearest OpenClaw code | Decision |
| --- | --- | --- |
| `provenance.forget` | [forgetMemoryEntries] | Delegate a cascading request immediately. A single eviction retains its separate behavior. Both routes validate IDs and reject private writes. |
| `provenance.forget_many` | [forgetWorkspaceMemory], [scrubMemoryContent] | Bind the chosen backend operation once for planning and execution. Keep file cleanup and successful reindex ahead of lineage deletion. |
| `NativeRecordBackend.cascade` | [markMemoryForgotten] | Preserve the single-ID backend protocol and reporting of evicted descendants. |
| `NativeRecordBackend.cascade_many` | [purgeForgottenMemory] | Keep the scoped PostgreSQL closure over live and evicted records. Report live rows separately. |
| `SQLiteRecords.cascade` | [markMemoryForgotten] | Keep single-ID compatibility through the batch implementation. |
| `SQLiteRecords.cascade_many` | [purgeForgottenMemory] | Reuse the transaction-backed retirement plan for an immediate operation. |
| `SQLiteRecords.retirement` | [recordMemorySessionTombstonesInDatabase] | Hold the writer transaction while the host accepts the publication. Preserve deletion markers and mixed-source lineage. |
| `SubjectUpdate.publish` | [publishPostgresMemoryStage] | Keep the private, closed and double-publication guards. |
| `_check_workspace` | [inspectWorkspaceFile] | Validate subject ID, writable paths and database sidecars. Recheck paths before moving files. |
| `_old_paths` | [listWorkspaceDirectory] | Reject unmanaged paths, redirected directories and unsafe files. Preserve live locks and the application database. |
| `_retirement` | [recordMemorySessionTombstonesInDatabase] | Keep backend-specific lifetime rules. PostgreSQL requires a caller-bound transaction. |
| `_publish` | [renameWorkspacePath], [discardReindex], [resumeReindex] | Collect current and superseded sources in one profile read. Retain backup restoration, index refresh and rollback through transaction exit. |
| `stage_subject_update` | [withMemoryWorkspaceLock], [withPostgresMemoryReindex] | The host also owns a transcript. Keep scratch isolation and the scope that coordinates files with the host commit. |
| `stage_subject_update.publish` | [withMemoryWorkspacePreparation] | Check both roots at publication and register the reversible operation with the enclosing scope. |

### Preferences

| Python function | Nearest OpenClaw code | Decision |
| --- | --- | --- |
| `PreferenceSnapshot.__post_init__` | [loadPersonalUserBootstrapFile] | Copy and freeze the maps so a caller cannot change the approved snapshot. |
| `PreferenceSnapshot.override` | [loadPersonalUserBootstrapFile] | Preserve evidence for unchanged values. Clear evidence when a value is replaced or removed. |
| `_prefixes` | [createHostWorkspaceEditTool] | Reject overlapping setting and historical source namespaces. OpenClaw exposes generic file operations. |
| `_clear_legacy` | [createHostWorkspaceEditTool] | Replace multiple derived name sets with one marker-to-field mapping. An identical retry must retain evidence. |
| `_set_value` | [createHostWorkspaceEditTool] | Keep revision ownership, explicit detachment, history mode and safe retirement. |
| `Preferences.snapshot` | [prepareMemoryIndexChunks], [loadPersonalUserBootstrapFile] | Attach legacy evidence before applying source restrictions. Filtering markers first could expose an apparently unlinked setting. |
| `Preferences.accept` | [createHostWorkspaceEditTool] | Keep the reviewed batch API, private-session guard and rejection of null proposals. Delegate to `patch`. |
| `Preferences.accept.edit` | [createHostWorkspaceEditTool] | Already replaced by the common edit below. |
| `Preferences.patch` | [createHostWorkspaceEditTool] | Validate per-field sources and explicit removals before editing. |
| `Preferences.patch.edit` | [createHostWorkspaceEditTool] | Check forgotten IDs and apply approved changes under one curator lock. |

`Preferences._revisions` can now read both statuses for staged publication. The public `history` and `items` methods still select a single status. The fresh staging profile needs the live store to check for prior deletions.

### Per-turn diagnostics

| Python function | Nearest OpenClaw code | Decision |
| --- | --- | --- |
| `TurnStats.__init__` | [registerMemoryHostEvent] | Keep per-turn state, locking and the initial privacy decision. |
| `TurnStats.note_matches` | [buildMemorySearchPresentation], [buildPromotionSection] | Only project approved note fields to the caller. Retain counters without snippets. |
| `TurnStats.__call__` | [recordShortTermRecalls], [applyShortTermPromotions], [replaceDreamingMarkdownFile] | Count valid events using a narrow list of phase names and integer fields. |
| `TurnStats.snapshot` | [listStoredMemoryHostEvents] | Return detached counts, with a blank result in private mode. OpenClaw's host event store serves a broader purpose. |

The `_Snapshot` type describes these output fields. The four entry-point exports (`BatchEmbeddingProvider`, `PreferenceSnapshot`, `TurnStats`, `stage_subject_update`) and the three failure signals above are included in the physical line counts.

## Verification history

Every checkpoint ran the targeted SDK suite with SQLite and an ephemeral PostgreSQL server with pgvector. It also ran the same 79 offline Gedik tests, 144 authorization traces and a separate replay of the recorded OpenClaw core reads.

| Checkpoint | Change from preceding checkpoint | Net package increase over `11f348d` | SDK passed | Gedik passed |
| --- | --- | ---: | ---: | ---: |
| `d0a009c` | Baseline | 798 | 280 | 79 |
| `b88bb81` | Read both profile statuses once, simplify legacy mapping | 794 | 281 | 79 |
| `17738c0` | Reuse the retirement operation and input validators | 791 | 281 | 79 |
| `450b148` | Share record validation and direct privacy imports | 778 | 281 | 79 |
| `3d8a7ab` | Rejected trial using the outer provider type | 768 | 284 | 79 |
| `9485d3f` | Restore error signals across wrappers and add two reproductions | 781 | 286 | 79 |
| `f20ecb2` | Build the lookup once and restore the explicit typed export | 780 | 286 | 79 |

The three new [embedding checks](../tests/integration/test_authorized_archive.py) first reproduced the malformed-response and conversion issues. The two subsequent wrapper checks failed on the rejected trial and passed on the corrected code. The [single-read test](../tests/integration/test_subject_staging.py) caught the duplicate profile parse before the change. A strict mypy import check caught the missing explicit re-export and passed after restoration.

An independent differential run compared 370 serialized SQLite observations with `d0a009c` across preference modes, conflict handling, eviction, deletion, mixed ancestry, dry runs and retries. All matched, as did six direct and forwarded encoder outcomes. The 144 traces also matched byte for byte, including when the resolver and encoder ran and which records remained.

The recorded core replay spans 32 synthetic Turkish and English cases. All 73 `memory_search` calls matched original OpenClaw's ordered text and status (37 nonempty, 36 empty). One `memory_get` of a missing `MEMORY.md` still yielded a refusal in the SDK and a missing-file result upstream. This pre-existing difference is outside the application package. The core replay does not exercise the application adapter.

In Gedik `412a766` the two archive configurations (`A` and `A_tool`) matched all 96 recorded results. These were 32 bilingual cases in each configuration and 16 English-language controls in each configuration. The replay checks the stored answer, selected history, intents, calls and other stable fields. It reuses model responses and excludes timing and billing fields. This measures reproducibility. It does not measure fresh answer quality, latency or cost.

## Upstream version boundary

The mapping and executable comparison use `ba32dcf00fb`. A separate source inspection of [OpenClaw main at `155287055085`](https://github.com/openclaw/openclaw/tree/155287055085bd35ba13d3e55b6eb5829c2b4ace) on 2027-01-02 found 26 of the 29 cited paths at the same locations. Only one file was byte-identical. Of the 49 named declarations, 44 still appeared by name at their pinned paths. The three files for promotion, recall events and Dreaming Markdown were absent at the pinned paths, and the workspace file module no longer declared `renameWorkspacePath`. A moved declaration alone cannot establish that the behavior was removed.

The [current helper](https://github.com/openclaw/openclaw/blob/155287055085bd35ba13d3e55b6eb5829c2b4ace/extensions/active-memory/recall.ts) adds an optional sender ID to the recall parameters. Both revisions skip cached summaries for conversation recall. In both [current visibility code](https://github.com/openclaw/openclaw/blob/155287055085bd35ba13d3e55b6eb5829c2b4ace/extensions/memory-core/src/session-search-visibility.ts) and the pinned version, `recallAuthorized` is a local boolean. It does not implement the SDK's host snapshot API. No results from the pinned tests are attributed to main.

## Wider checks and reproduction

The [previous full run](active-memory-comparison.md#verification-on-january-2-2027) used `c7e6900`. Its SDK code and tests are identical to `d0a009c`. The targeted, full and pinned runs overlap and their totals should be read independently.

| Check | Result |
| --- | --- |
| Pinned Active Memory | The 20-file source manifest matched. All 244 checks passed, including paired TypeScript probes. |
| Full SDK suite with disposable PostgreSQL and SQLite | 12,310 passed, 59 skipped and 11 failed. Comparing JUnit test IDs gave exactly the [same 11 failures](application-evaluation.md#sdk-regression-evidence) as the baseline. They cover one partial append, four diagnostic checks, one path fingerprint and five SQLite keyword cases. |
| Static checks | Ruff lint, formatting of changed Python files, mypy on all 16 application modules, the explicit privacy import check and the project name check passed. |

The local regression runs used synthetic data, an isolated workspace and offline provider fixtures. The recorded Gedik and prior live model tapes remain outside the package. The [authorization trace](../equivalence/active_grant_trace.py) is reproducible without a model. Use a clean checkout of the pinned OpenClaw revision with its dependencies for the last command.

```sh
git diff --numstat d0a009c f20ecb2 -- memory_remains/application
python -m pytest -q tests/integration/test_authorized_archive.py tests/integration/test_subject_staging.py
python -m equivalence.active_grant_trace
python -m equivalence.active_memory /path/to/openclaw --verify
```

[maybeResolveActiveRecall]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/active-memory/recall.ts#L432
[loadPersonalUserBootstrapFile]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/workspace-personal-bootstrap.ts#L17
[createHostWorkspaceEditTool]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/agent-tools.read.ts#L711
[registerMemoryHostEvent]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/memory-host-sdk/event-store.ts#L247
[listStoredMemoryHostEvents]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/memory-host-sdk/event-store.ts#L285
[get]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager.ts#L97
[createEmbeddingProvider]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/embeddings.ts#L135
[embedMemoryQuery]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L31
[embedMemoryDocuments]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L50
[buildMemoryEmbeddingBatches]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L121
[isInvalidEmbeddingResponse]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L206
[resolveMemoryEmbeddingRetryBudget]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L222
[isValidMemoryEmbedding]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-vectors.ts#L2
[collectMemoryCachedEmbeddings]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-vectors.ts#L11
[computeProviderKey]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-ops.ts#L150
[embedChunksWithBatch]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-ops.ts#L166
[resolveMemoryIndexProviderIdentities]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-reindex-state.ts#L73
[mergeHybridResults]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/hybrid.ts#L81
[selectHybridSearchResults]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/hybrid.ts#L299
[finalizeKeywordOnlyResults]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-retrieval.ts#L179
[search]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-orchestration.ts#L48
[searchCandidates]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-orchestration.ts#L104
[prepareMemoryIndexChunks]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-index-preparation.ts#L53
[withPostgresMemoryReindex]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-postgres-reindex.ts#L5
[publishPostgresMemoryStage]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-postgres-reindex.ts#L42
[discardReindex]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-reindex-ops.ts#L58
[resumeReindex]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-reindex-ops.ts#L77
[filterMemorySearchHitsBySessionVisibility]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-search-visibility.ts#L141
[isTrustedRecallRequester]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-search-visibility.ts#L108
[createMemorySearchTool]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.ts#L215
[executeMemorySearchToolQuery]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-search-tool-query.ts#L61
[finalizeMemorySearchToolQuery]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-search-tool-query.ts#L163
[checkLineage]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget-kernel.ts#L22
[markMemoryForgotten]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget-kernel.ts#L36
[purgeForgottenMemory]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget-kernel.ts#L52
[forgetMemoryEntries]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget.ts#L81
[forgetWorkspaceMemory]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget.ts#L116
[scrubMemoryContent]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget-content.ts#L29
[recordMemorySessionTombstonesInDatabase]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-session-tombstones.ts#L76
[inspectWorkspaceFile]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-workspace-files.ts#L55
[listWorkspaceDirectory]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-workspace-files.ts#L73
[renameWorkspacePath]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-workspace-files.ts#L101
[withMemoryWorkspacePreparation]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-workspace-lock.ts#L137
[withMemoryWorkspaceLock]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-workspace-lock.ts#L149
[buildMemorySearchPresentation]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.citations.ts#L17
[applyShortTermPromotions]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-apply.ts#L220
[buildPromotionSection]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-apply.ts#L106
[recordShortTermRecalls]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-record.ts#L121
[replaceDreamingMarkdownFile]: https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-markdown.ts#L48
