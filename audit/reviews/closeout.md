# Memory Core compatibility closeout · December 22, 2026

The target remains [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). The reviewed [SDK tree at 9722e4df](https://github.com/DorukhanArslan/memory-remains/tree/9722e4df3e84901dab14436ae50b1c77aeb7b1f7) includes the fixes through PR #247. This review covers a fixed set of responsibilities. It does not certify the entire port or approve a new upstream release.

## SEARCH-020

A resident OpenClaw manager [starts dirty](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager.ts#L294) when it indexes memory. The [managed SDK](../../memory_remains/host/managed_index.py) checks the actual note against its published snapshot. A pending warning on an unchanged reopen therefore depends on manager policy. Both managers returned the same content.

The [paired replay](replay_reopen.py) opens independent keyword indexes with a single note. It searches for a shared term, the old marker and the fresh marker at each stage. It blocks the real publisher, refuses a chunk insert with a SQLite trigger and permits the retry to commit. Events establish the ordering. The test uses no elapsed-time assumption about which generation a reader will see.

| Stage | Published marker | OpenClaw | Managed SDK |
| --- | --- | --- | --- |
| Initial publication | Old | Clean | Clean |
| Reopen without an edit | Old | Pending | Clean |
| Reconcile the unchanged file | Old | Clean | Clean |
| Reopen after an offline edit | Old | Pending | Pending |
| Hold the refresh | Old | Pending | Pending |
| Refuse the write and hold the retry | Old | Failed | Failed |
| Complete the retry | Fresh | Clean | Clean |

All 21 result arrays matched, including empty arrays. With the OpenClaw runtime identity, 18 of 21 comparisons also matched on the presence and contents of `stale`, `warning` and `action`. All nine queries in the last three stages matched on those fields. The three differences were confined to the unchanged reopen. The default Python actions point to the SDK. Synchronous `HostKit.open` waits for refresh and returns no handle if publication fails. These observations support keeping the snapshot check.

Run the [regression](../tests/test_search_reopen.py) against the [recorded native capture](evidence/reopen.json) from the repository root. For the live comparison, install the pinned checkout's frozen dependencies and put Node 24.22.1 on PATH.

```sh
python -m pytest -q audit/tests/test_search_reopen.py
python -m audit.reviews.replay_reopen --upstream "$OPENCLAW_ORACLE_REPO" > reopen.json
```

## Changes since the previous review

| Finding | Delivery | Scope that still matters |
| --- | --- | --- |
| LIFE-010 | [#239](https://github.com/DorukhanArslan/memory-remains/pull/239) drains authorized history batches and supports deterministic REM | The host selects snapshots and visibility. |
| LIFE-011 | [#240](https://github.com/DorukhanArslan/memory-remains/pull/240) restores a missing receipt | Recovery requires unambiguous pre-import evidence. |
| LIFE-012 | [#241](https://github.com/DorukhanArslan/memory-remains/pull/241) supports in-place profile updates | Select current mode for raw readers. History remains the default. |
| LIFE-022 | [#242](https://github.com/DorukhanArslan/memory-remains/pull/242) checks lineage through publication and Forget | Session recall requires a valid owner and a bound ledger. |
| LIFE-021 | [#243](https://github.com/DorukhanArslan/memory-remains/pull/243) reads live SQLite transcripts | Bind the authorized catalog explicitly. |
| LIFE-023 | [#246](https://github.com/DorukhanArslan/memory-remains/pull/246) maintains marked history and grounded evidence | Preview workspace-wide pruning and recheck after interruption. |
| SEARCH-013 | [#247](https://github.com/DorukhanArslan/memory-remains/pull/247) indexes selected additional Markdown | Indexing, reading and discovery use independent grants. |

The [source register](README.md) links the affected declarations and tests. The default comparison repeated the same 334 matches and six known differences across 340 frozen inputs. The OpenClaw identity matched all 340 in the separate compatibility run. These figures measure those inputs only. The two calendar cases and four recovery cases stay visible, including the [approved worker action](search-007.md). The [deviation register](../deviations.json) preserves its existing approval states.

## Host and SDK decisions

These recommendations apply to this release. They preserve existing public contracts. Any change to defaults or formal deviation approval requires a separate decision.

| Review | Disposition and evidence boundary |
| --- | --- |
| SEARCH-004 | The SDK defaults can admit other visible sessions of the same agent. In a two-session catalog, default visibility returned both. Self visibility returned only the requester. For notes alone, restrict the host source policy to memory and disable cross-conversation indexing. Setting only `session_search=False` suppressed ordinary session hits but still indexed both transcripts. |
| HOST-004 | Require an authenticated profile selection and a live or locked catalog. The loader checks the identity, sharing and workspace during the read. Reauthorize at delivery if the host can change ownership after the read. |
| FLUSH-002 | Supply the effective host timezone. The three Honolulu cases agree with the pin when the host supplies it. Raw configuration alone can select the next day. |
| FLUSH-003 | Validate numeric inputs before invoking low-level helpers. Keep the malformed string and threshold differences visible. |
| HOST-002 | Preserve symlink refusal. Account for the SDK diagnostic in the prompt budget when comparing a missing-file placeholder. |
| HOST-010 | Keep the optional heartbeat scheduler under one host owner. Supply external busy signals and reconcile interrupted delivery. |
| HOST-011 | Choose the runtime identity explicitly for date parsing. The Python default retains strict dates. |
| LIFE-008 | Keep per-handle Dreaming opt-in. Drain queued work before shutdown. It does not provide the upstream cron service. |
| LIFE-009 | Bind a live corpus and a model explicitly in managed execution. The automatic worker does not infer those bindings. |
| LIFE-013 | The host waits for synchronous reset persistence and handles write failures. Private resets skip durable notes. |
| LIFE-014 | Configure the narrative timeout explicitly for a host-specific deadline. The SDK default remains 60 seconds. |
| SEARCH-014 | Keep provider selection and retirement with the host. Match model and index identity on recovery. |
| SEARCH-017 | Treat CPU fallback precision as an implementation difference. The numerical sample alone establishes no ranking inversion. |
| SEARCH-018 | Keep revision checks and atomic publication. In-process retry, cache progress and process restart have separate guarantees. |

## Upgrade boundary

See the [47 reviewed changes](../evolution/review-9722e4df.md). The five optional capabilities in the source register remain outside this delivery. They cover provider-owned flush tools, trigram retrieval, media indexing, PostgreSQL and hosted embedding options. The upgrade assessment does not authorize retiring Dreaming, discarding history or changing a host's billing policy.
