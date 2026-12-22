# Memory compatibility assessment · 19 December 2026

> **Historical assessment.** The [December 22 source review](reviews/README.md) revisits all 71 records. The counts and priorities below describe the original checkout.

**The SDK implements substantial memory behavior. Full port fidelity remains unverified.** The first operational priority is to protect neighboring notes during deletion. The next two are to protect private activity and to reject ambiguous embedding responses before indexing. The reviewed SDK still has all three risks. This branch adds diagnostics and repeatable checks. No production behavior, reference, public API or release decision changed.

[How to reproduce](README.md) · [Frozen sources](references.json) · [Machine mappings](baseline/initial/mappings.json.gz) · [Recorded comparisons](baseline/initial/evidence.json.gz) · [Behavior queue](scope.json) · [Corrections and upgrade decisions](WORK.md)

## Source custody

The initial local checkout was a clean full clone on `work` at `c55fdd17f01aac96878b9d2ebeec7b57ec15d829`. Its old memory-core origin had a local tracking tip of `fc0f6bcf1a5fdb10b8958ca5c7be7c9ceb0343d1`. The remote resolved to a newer merged tip. A separate full clone of memory-remains supplied that tip, with 1,303 reachable commits. It had no staged, unstaged or untracked work before the audit. Audit work stayed on `audit/continuous-parity`. The original checkout remained untouched.

| Source | Measured commit | Verification |
|---|---|---|
| [Merged SDK](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd) | `d51d9a60553250748dfba890224b619aa3a6eadd` | Full tree `46ab073159d692831d61a316f249bf7175bf5cee`, product subtree `fe7c9774378de322eef4221e96c4cd3450100909` |
| [Accepted v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) | `ba32dcf00fb71074f3e8bac94d14c1cb009430a0` | Tag object `954b84b17c2f0807611c6fce33d3db9679688775`, tree and [npm integrity](../equivalence/reference.json) verified |
| [Latest stable v2026.12.16 at discovery](https://github.com/openclaw/openclaw/releases/tag/v2026.12.16) | `012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76` | Published release, tag object `2008d4ddb4408924385b07b45d2c8f283f0ac878`, tree and npm integrity verified |
| [Frozen upstream main](https://github.com/openclaw/openclaw/tree/e3f342a97f426d678c3dc1cb656003ae71567b37) | `e3f342a97f426d678c3dc1cb656003ae71567b37` | Git tip and tree at the start. No release package assigned. See [post-freeze changes](baseline/drift.md) and [reset replay](reset/README.md). |

The reference checkouts used exact shallow snapshots. A separate filtered history supplied ancestry, changed blobs and release tags. [The history procedure](evolution/README.md) checks shallow boundaries in the compared ranges. The evidence includes source identity, runtime, package integrity and run hashes. A release archive check establishes artifact identity. The portable behavioral probes execute code from the verified Git source. The independent [release smoke](history/smoke.json) also uses the official installed package.

[All 163 SDK branch heads](baseline/sdk-branches.json) were recorded separately. Eighty-one were outside the ancestry of main, the most recent dated December 7. This includes archived or separately integrated work. Ancestry alone cannot identify active development. The only open PR was [draft 18](https://github.com/DorukhanArslan/memory-remains/pull/18) at `793bb128f6191fc8228b3dc1cc40d6667fc2897c`. Its 154-file experiment preserves historical comparisons, including failed evidence. [PR 19](https://github.com/DorukhanArslan/memory-remains/commit/cdfb6e9c9b35f3c50dd12fc322371c1b217fcac5) independently landed the 25-file production change to guard forgotten memory during publication and search. The draft is excluded from the measured tree. Keep it as a source of regression inputs. Neither PR establishes that the Markdown removal range is safe.

The review includes the [SDK rename and compatibility behavior](https://github.com/DorukhanArslan/memory-remains/pull/119), [scheduler](https://github.com/DorukhanArslan/memory-remains/pull/123), [idle recheck](https://github.com/DorukhanArslan/memory-remains/pull/124) and [automatic Dreaming](https://github.com/DorukhanArslan/memory-remains/pull/125). The [original design](https://github.com/DorukhanArslan/memory-remains/blob/c605df4a43d3fda8a528add37faf528472b53d83/docs/superpowers/specs/2026-05-03-openclaw-memory-python-port-design.md) is historical design evidence. The merged code determines observed behavior.

## How far the evidence reaches

Run `2026-12-19T221718Z-d51d9a60-ba32dcf0` repeated all three frozen comparisons. The dispositions cover every selected callable. The [inventory boundaries](inventory.md) include mixed host modules and optional backends. A host call site may have no SDK obligation. Counts depend on those boundaries.

| Measure | Native | SDK |
|---|---:|---:|
| AST files | 2,587 | 555 including 41 JavaScript and TypeScript verification files |
| Raw declarations | 96,490 | 12,911 |
| Selected executable units | 8,776 | 3,339 |
| Core / host units | 2,244 / 4,907 | 2,911 / 428 |
| Additional plugin / backend units | 1,314 / 311 | Included in SDK roles |
| Explicit bilateral responsibility links, distinct units | 193 | 198 |
| Units with inventory disposition only | 8,554 | 3,109 |

The 11,847 mapping rows include 11,663 unresolved inventory dispositions, 79 [reviewed correspondences](mappings-notes.md), 71 source reviews and 34 executable contracts. A single review can cover several functions and vice versa. The code comparison recorded 184 explicit and 2,034 candidate structural observations. [Candidate limitations](traits.md) apply to all name hints. The manual reviews include 20 mismatches, 13 partial operations, five missing responsibilities, seven host responsibilities, five SDK extensions, 16 bounded static matches, four unresolved assessments and one existing decision. The 71 source records break down into two P0, 19 P1, 33 P2 and 17 P3. Severity includes the impact of losing existing protection.

Only 35 upstream callable units have direct contract bindings. 8,619 have no classified review or tested result under this metric. Unverified units are neither defects nor confirmed matches. The [public API inventory](surface/index.md) separately resolves 617 export paths and locates 575 production units. The roles of 437 of those units still need review in that inventory. The behavior register has 338 topics across 14 domains. 262 have a related record, sometimes an adjacent boundary only. 76 lack an attached reference. All require scope-aware interpretation.

## Measured behavior

| Independent sample | Observations | Limit |
|---|---|---|
| [Portable differential catalog](probes/findings.md) | 284 equal, 56 different out of 340. All inputs equal in 19 of 34 contracts. Fifteen contracts contain at least one difference. | Controlled boundary values, seeded ranking inputs, errors and JSON projections. No contract was certified universally equivalent. |
| [Import control](probes/state/imports.json) | 340 matching raw upstream results under isolated and native loading | One shared adapter, two import strategies |
| [Existing 54 observations](history/README.md) | 50 equal, four accepted registered-secret masks | Bounded release smoke with explicit Vitest project selection |
| [Focused release checks](history/release.json) | All 92 tests across 37 modules and nine groups passed with no missing cases or skips. | Mixture of native comparisons and SDK assertions. The smoke and these modules ran separately. |
| [Restored archive inputs](history/verification.json) | 572 equal, 10 different out of 582. Separate removed prompt matrix, 8 equal and 24 different out of 32. | Overlap with the portable catalog. No recovered condition score inferred. |
| [Admission and compaction](flush/README.md) | 172 equal, 27 different out of 199. All 144 ordinary observations agreed. | Includes invalid helper arguments and unequal host prerequisites. Stops before writing. |
| [Deletion](evolution/forget.json) and [empty-ID case](reviews/evidence/lifecycle.json) | Four of 15 independent SDK byte checks passed, 11 unsafe | Synthetic files with exact known survivors. Preview, apply and repeat. |
| [SDK branch measurement](baseline/coverage.json) | 3,809 passed, 51 skipped. 11,010 of 14,640 Python branches covered. | Offline product suite excluding equivalence. Source-dependent cases are rerun separately. No native branch instrumentation. |

These sets are not additive. The [test crosswalk](test-pairs.md) records 138 links in 6,052 upstream test definitions, including seven paired, 121 partial and ten Python-only analogues. Four more have explicit missing coverage. 5,910 definitions remain unresolved. Table-driven definitions can cover many different assertions. The [native suite](native/README.md) passed 687 tests with one Bun-only skip. It covered 61 of 207 files. The [release test selection](history/README.md) has a separate denominator.

The [historical crosswalk](history/crosswalk.json) starts with 125 verified conditions out of 128 in September. Of those 125, 59 passed again on December 3, 65 went unmeasured and one differed. The other three stayed unmeasured. The later smoke changed units. The 582 restored archive cases touch 28 former conditions. No retained test percentage can legitimately be calculated by dividing 54 by 128. The [history study](history/README.md) traces changed baselines, deleted tests, old expectations, projections and the module-counting blind spot.

## Agent-facing consequences

* **Deletion.** LIFE-001 is a port difference. A blank second session label can cause Python to remove the independent note below it. RISK-001 is a shared defect. With an unheaded label, the pin and SDK both lost an unrelated suffix in 10 of 14 trials. The release after the pin still lost four list suffixes. Frozen main kept all 14. A matching removal count misses the damage. [Exact boundary matrix](evolution/README.md)
* **Privacy.** [Legacy recall](privacy/README.md) with `dreaming_enabled=True` stored a private search signal and exposed plaintext to an observer. Automatic `dreaming=True` excluded the incognito search in the same study. Reusing a durable ordinary key and ID with a conflicting incoming flag could persist a message and expose it to a second same-workspace session. The separate-workspace and self-only controls found no match. No cross-user breach or native-equivalence claim follows. Use isolated volatile session identities. [Repair](reviews/lifecycle.md) also left stale evidence after archiving a corpus.
* **Search and embedding.** [Search experiments](reviews/search.md) show that `limit=1` could return two notes while `maxResults=1` returned one. Embedded ASCII between Han runs can disappear and produce a false bigram. The wrong note ranked first. The session source default is broader in Python, still subject to visibility policy. [An 11-stage provider replay](provider/README.md) shows how duplicate indices attach vectors to the wrong text. Reopening and forcing reindex can reuse bad cache rows. Bypassing the cache once did not repair those rows permanently.
* **Algorithms.** The 48 seeded hybrid comparisons agreed within scope. The [paired findings](probes/findings.md) distinguish this from Unicode tokenization, whitespace, FTS fallback generation, embedding split policy, claim identity, Light deduplication and expiry parsing. The pin splits a five-item batch directly to 2, 2, 1 when given the cap. The SDK can issue another failing three-item call. For an aggregate token rejection, it can fail instead of splitting.
* **Prompts and defaults.** [Bootstrap evidence](reviews/host.md) reproduces transient-read loss and different symlink flags. The older recall instruction mandates redundant retrieval. USER.md can retain superseded advice. The search alias and guidance trace to `582f5bd8`, the tokenizer to `086b6c15` and the dated directive format to `1d0f1599`. Existing Python expectations can preserve older semantics. A selected plugin's explicit Dreaming opt-out can also be overlooked. Keyword fallbacks, model wrappers, provider ownership and host identity require separate decisions.
* **Automatic work.** [Dreaming](automatic/README.md) uses a per-handle queue, batches eligible events and drains on close. An abrupt exit retained 12 recall records and the note. Reopening alone did not resume the pending work. Another search promoted once. A failed REM phase suppressed Deep until later work. Three overlapping-handle trials each produced one promotion. These do not cover a mid-write crash or native scheduled model execution. [Heartbeat](heartbeat/README.md) delivered once under two competing workers. A post-send receipt failure left work running in the same process. A new process recorded uncertain delivery and avoided a second send.

### Absent or incomplete responsibilities

The [lifecycle records](reviews/lifecycle.json) identify **LIFE-011** for `recordSessionBackfillRewindBatch`, `markSessionBackfillRewindBaseline`, `rewindSessionBackfillIngestionState` and `resetSessionBackfillIngestionState`. **LIFE-023** covers the combined diary write, removal, deduplication and grounded-candidate cleanup operations. Existing per-day helpers do not provide the batch lifecycle. The [search records](reviews/search.json) identify **SEARCH-010** for the trigram branches of keyword planning and path/body search, **SEARCH-011** for full structured multimodal indexing after file classification and **SEARCH-012** for PostgreSQL vector and keyword search, publication and staging. These are five reviewed operation groups. They are not a complete list of every missing function.

Partial paths also include ingestion from historical sessions, file-based transcript materialization, promoted subject lineage, managed narrative timeouts, current-only directives, extra-root indexing, recovery journals, provider request settings, vector precision, fallback on SQLite MATCH errors and forced recovery admission. See the generated `partial.json` and `findings.md` for exact anchors and reproductions.

## Version decision and remaining work

| Comparison | Added / removed / modified / raw-only units | Same upstream value | New divergence | Changed divergence | No verdict |
|---|---|---:|---:|---:|---:|
| Pin to stable | 615 / 684 / 695 / 1,256 | 316 | 6 | 18 | 0 |
| Pin to frozen main | 1,001 / 1,407 / 929 / 1,048 | 229 | 11 | 18 | 82 |
| Stable to frozen main | 434 / 771 / 531 / 12 | 253 | 5 | 0 | 82 |

The first column counts AST unit changes. The other columns partition 340 fixed inputs with unchanged SDK results. Stable yielded 278 matches and 62 differences. Frozen main yielded 201 matches and 57 differences. Four absent source modules account for 82 errors across eight contracts. The full verdict is `INCOMPLETE_CANDIDATE`. Candidate discrepancies are evidence of changed compatibility, without attribution to a Python regression.

The [evolution review](evolution/README.md) associates 106 commits with 47 decision groups and [compares the remaining 75 edits](evolution/patches.json). No group is recorded as formally adopted. Prioritize the combined deletion guards and retry classification. Evaluate main's query-aware evidence windows on long notes. Dreaming remains registered on v2026.12.16 and the sampled v2026.12.18 beta tags. Main removes it. Main's read-only cleanup selector recognized three of three machine files produced by the SDK. This was a selection test. No actual user data was deleted. Keep SDK consolidation independently supported and isolate upgrades from shared state until migration tests pass.

Outstanding work includes full caller and backend coverage, all unresolved mappings, stable-only names, native branch instrumentation, remaining native tests, provider-backed media and PostgreSQL, paired multi-process crash windows, cleanup and replay after deletion, and host authority across identities. The release and CI evidence is bounded in [validation](baseline/validation.md). Resume from the [procedures](README.md). Unknown areas remain explicit even when every scheduled sample succeeds.
