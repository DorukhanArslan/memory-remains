# Findings from paired source probes

The initial comparison used [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) and [memory-remains d51d9a6](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd). Across 34 contracts and 340 inputs, 284 results agreed and 56 differed. All inputs ran. Nineteen contracts agreed on every tested input. Fifteen had at least one difference. Repeated variants can exercise a single cause. These counts measure observations, with no weighting by user frequency or severity.

Use the [reproduction instructions](README.md) to generate `observations.json`. Select an object by its `contract/case` ID to see both outputs and the input. The [original evidence](../baseline/initial/evidence.json.gz) preserves all 56 differences described below. The [December 21 review](../baseline/2026-12-21/README.md) confirmed 50 resolutions. The [active fingerprints](../baseline/open.json) retain the other six historical values. [Triage](triage.json) gives proposed regression checks and effort estimates. Confidence is high in the returned values within the documented boundaries. Host reachability and downstream effects are distinguished below. The review records cover product-level impact, which can carry a higher priority than an isolated helper difference.

## Tool calls and model guidance

### search-arguments (7 of 11 differ, P1)

[`MEMORY_SEARCH_TOOL_CONTRACT`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L92) and [`prepare_memory_search_arguments`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/search_factory.py#L38)

In `limit`, the pin prepares `maxResults=1` and drops `limit`. Python keeps `limit=1` with no canonical bound. It also leaves that key behind in `camel-wins`, `snake-wins` and `invalid-wins`. In `zero`, `null` and `numeric-text`, the value travels under the wrong name. The extra property can evade intended validation or fail a closed schema. In the [SEARCH-001 review](../reviews/search.json), dispatch returned two matching notes for the alias and one for the canonical bound. Resolve by key presence in order `maxResults`, `max_results`, `limit`. Remove consumed aliases and preserve invalid winners for validation.

### recall-prompt (18 of 21 differ, P1)

[`buildMemoryPromptSection`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L133) and [`build_prompt_section`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/prompt_section.py#L8)

All six nonempty tool sets (`search`, `get`, `both`, `history`, `sessions`, `all`) differed under each citation mode (`auto`, `off`, `on`). The three empty sets agreed. The pin limits retrieval to missing context, describes the default corpus for search and distinguishes optional unregistered corpora from top-level failures. Python broadly requires retrieval before an answer and provides less specific disclosure guidance. This can cause redundant lookups or warnings. The three search and two get tool definitions agreed with the pin, leaving an inconsistency between the SDK prompt and its tool descriptions. Align the assembled policy and verify it with deferred descriptions as well. See [HOST-005](../reviews/host.json).

### search-unavailable (4 of 8 differ, P3)

[`buildMemorySearchUnavailableResult`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.shared.ts#L69) and [`build_memory_search_unavailable_result`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/memory_search.py#L196)

In `worker`, Python describes a provider issue for `SQLITE_READONLY_WORKER_SCOPE_CLOSED`. The pin points to a closed storage scope. The diagnostic repeats in nested debug metadata. Verify runtime reachability before adding worker-specific recovery. In `sqlite`, `migration` and `agent`, the SDK gives host-specific recovery instructions for SQLite support, catalog migration and timeout diagnosis. Retain instructions the Python operator can follow and document the compatibility decision. See [SEARCH-007](../reviews/search.json).

## Retrieval and embeddings

### keywords (3 of 15 differ, P1)

[`extractKeywords`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/packages/memory-host-sdk/src/host/query-expansion.ts#L632) and [`extract_keywords`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/keywords.py#L220)

In `mixed-script`, the pin emits three ordered terms from U+5C71, ASCII `API` and U+6C34 in direct succession. Python loses `api` and joins the two separated Han characters into a spurious bigram. In `bom` the pin splits on U+FEFF and Python keeps the token intact. In `next-line` the reverse happens for U+0085. Preserve contiguous script runs and align whitespace handling. [SEARCH-002](../reviews/search.json) records the Python tool returning the unrelated pair and missing the API note. The [archived catalog replay](../history/replay.json) found six distinct OR fallback differences. See [SEARCH-008](../reviews/search.json) for the whitespace cases.

### embedding-order (9 of 11 differ, P1)

[`readEmbeddingVectors`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/packages/memory-host-sdk/src/host/embedding-vectors.ts#L6) and [`OpenAICompatibleEmbeddingProvider._embed`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L41)

Two valid indexed permutations agreed. Of the nine differences, five allow an invalid response to associate vectors with the wrong input. The pin rejects index pairs `[0,0]`, `[0,9]`, `[1,2]`, `[false,true]` and `[-1,1]` in `duplicate`, `range`, `one-based`, `booleans` and `negative`. Python sorts the rows and accepts the detached vectors. In `positional`, the pin accepts two rows without indices and Python raises `KeyError`. In `mixed`, `short` and `empty-vector`, both reject the response with different diagnostics. Validate either a wholly positional response or a complete integer permutation before publishing anything. [SEARCH-003](../reviews/search.json) traced duplicate indices through the cache into two SQLite chunks. Verify reopened cache contents after the fix.

### embedding-split (2 of 3 differ, P1)

[`runMemoryEmbeddingBatchRetryWithSplit`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.ts#L307) and [`run_memory_embedding_batch_retry_with_split`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/embedding_policy.py#L155)

One batch contains five items. In `limit`, the provider declares a two-item cap. Request sizes are `[5,2,2,1]` upstream and `[5,3,2,1,2]` in Python. The outputs agree, but Python makes an extra failing call. In `tokens`, the pin recovers with `[5,3,2,1,2]` while Python propagates the aggregate token error after one call. Both stop immediately for `bad data`. Honor explicit caps, split recognized aggregate failures and keep retry bounds and completion order under test. See [SEARCH-006](../reviews/search.json).

## Workspace and recall

### artifact-path (1 of 13 differ, P3)

[`normalizeMemoryArtifactRelativePath`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/memory/memory-artifact-provenance.ts#L51) and [`normalize_memory_artifact_relative_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L56)

In `newline`, Python recognizes `users/reader/USER.md\n` as a profile path. Its expression can match before the final LF. The pin returns no tracked path. Require a full-string match and verify policy at the actual read and write boundary. This probe demonstrates classification only.

### recall-path (2 of 13 differ, P2)

[`isShortTermMemoryPath`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-utils.ts#L491) and [`is_short_term_memory_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L118)

Python accepts `memory/2026-10-01.md/other.md` in `nested` and `memory/.dreams/session-corpus/2026-12-04.txt.bak` in `backup`. The pin rejects both. The SDK permits a dated component earlier in the path or a trailing suffix on a corpus name. Anchor the dated filename and extension to the final component. See [LIFE-003](../reviews/lifecycle.json) and the store replay below.

### corpus-path (1 of 13 differ, P2)

[`isShortTermSessionCorpusPath`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-utils.ts#L501) and [`is_short_term_session_corpus_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L114)

The same `backup` input also passes Python's dedicated session corpus test. This classification can exempt a supplied transcript snippet from the ordinary strict filter. Require the complete corpus filename and check the discovery path for backups and nested files. This case overlaps the recall path finding.

### contamination (1 of 12 differ, P2)

[`isContaminatedDreamingSnippet`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-utils.ts#L204) and [`is_contaminated_dreaming_snippet`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L613)

In `bom-turn-strict`, a leading U+FEFF shields the user-turn prefix from Python's strict transcript check. The pin still recognizes contamination. Align whitespace normalization before checking the prefix and review previously admitted candidates. The [LIFE-006 review](../reviews/lifecycle.json) includes the higher-impact store result below.

### claim (2 of 15 differ, P2)

[`buildClaimHash`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-utils.ts#L244) and [`build_claim_hash`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L132)

In `bom` and `next-line`, the text used for identity differs because JavaScript collapses U+FEFF and preserves U+0085, while Python does the reverse. Distinct claim keys can split evidence or merge different claims. Coordinate normalization with stored keys, provenance and Forget propagation. Test migration and reopening before changing the algorithm.

### promotion-text (1 of 5 differ, P3)

[`formatPromotedSnippetForMemory`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-utils.ts#L116) and [`_format_promoted_snippet_for_memory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L1567)

In `bom`, the pin strips a list marker and returns `note`. Python returns `\ufeff- note\ufeff`. Normalize the text before marker removal and verify the final rendered list. This probe covers the formatting helper only.

## Dreaming and automation

### dream-dedupe (2 of 6 differ, P2)

[`dedupeEntries`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-snippet-dedupe.ts#L14) and [`dedupe_dreaming_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/light_phase.py#L69)

In `duplicate` and `boundary`, both implementations group two entries and preserve both source keys. The pin keeps the representative's maximum score of 0.4 and one value in each query-hash list. Python reports 0.5 and two values in each list. This can imply broader evidence in the Light result. A changed Deep promotion decision has not been demonstrated. Check report and scoring consumers before choosing aggregate or representative semantics. See [LIFE-007](../reviews/lifecycle.json).

### dream-policy (1 of 10 differ, P2)

[`resolveMemoryDeepDreamingConfig`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/memory-host-sdk/dreaming.ts#L361) and [`resolve_deep_dreaming_policy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L58)

In `custom-memory`, the selected slot explicitly disables Dreaming while the core entry enables it. The pin resolves the selected plugin first and returns disabled. Python returns enabled. The other eight compared fields agree. Honor explicit slot settings or reject unsupported imports. This input is a full host configuration. Verify scheduling separately from the SDK opt-in. See the managed-policy implications in [LIFE-004](../reviews/lifecycle.json).

### intent-expiry (2 of 6 differ, P2)

[`parseExpiry`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/standing-intents-tool.ts#L62) and [`StandingIntentStore.create`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/standing_intents.py#L137)

In `rollover`, the pin accepts `2030-02-30T12:00:00Z` as 1898683200000 milliseconds since the epoch. Python rejects the invalid calendar day. In `basic`, Python accepts `20300102T05:00:00Z` as 1893560400000 and the pin rejects it. The runtime parsers allow different timestamp grammars. Decide explicitly whether invalid-day rollover is safe for reminders. Document the grammar and check persisted expiration and exact-boundary behavior. See [HOST-011](../reviews/host.json).

## Additional recall store replay

A separate [driver](state/recall.py) exercised seven cases outside the 340 inputs above. It uses the pinned Node runtime and native TypeScript modules via tsx. The OpenClaw keyed plugin state backend uses its test host. Each implementation records an explicitly supplied synthetic search hit against a matching file in its own temporary workspace. Production store readers return the recorded claim identities. The [raw observations](state/recall.json) include the source revisions, driver digest, inputs and returned values.

| Case | OpenClaw entries | Python entries | Claim identity |
|---|---:|---:|---|
| strict-control | 0 | 0 | No claim |
| strict-bom | 0 | 1 | Python only |
| nested | 0 | 1 | Python only |
| backup | 0 | 1 | Python only |
| corpus-control | 1 | 1 | Same |
| bom-claim | 1 | 1 | Different |
| next-line-claim | 1 | 1 | Different |

Three extra entries and two differing claim identities establish an effect beyond the predicates. The experiment does not measure automatic discovery, cross-user exposure, promotion or crash durability. To repeat it, set `OPENCLAW_SOURCE` to a clean checkout of the release tag with its tag object available. Use Node 24.22.1 and pnpm 12.15.0.

```sh
(cd "$OPENCLAW_SOURCE" && pnpm install --frozen-lockfile --ignore-scripts)
uv run --frozen python -m audit.probes.state.recall "$OPENCLAW_SOURCE" --node "$(command -v node)"
```

The driver writes JSON on success. Exit code 1 indicates observed differences, 0 indicates all seven agree and 2 indicates an execution failure.

## Candidate revisions

The [locked candidate sources](../references.json) use the same inputs against the same Python tree. In full runs inspect `stable-observations.json` and `main-observations.json` alongside the pinned results.

| OpenClaw revision | Match | Mismatch | Error | Direct comparison with prior upstream |
|---|---:|---:|---:|---|
| v2026.12.4 | 284 | 56 | 0 | Initial reference |
| v2026.12.16 | 278 | 62 | 0 | 24 changed outputs out of 340 |
| main at e3f342a | 201 | 57 | 82 | 5 changed outputs out of 258 comparable pairs |

Stable changed the 18 nonempty prompt results, the five tool definitions and the diagnostic for an isolated `429` in `search-unavailable/quota`. The prompts were already different from Python at the pin. Compare model-visible instructions and descriptions together before adopting the shorter prompt. Main changed four flush plans and `forget/session`. Main preserves a section headed `# sessions/audit/selected.jsonl` that the other three implementations remove. Inspect how a selected session ID relates to the reference filename and [unselected citation protection](https://github.com/openclaw/openclaw/blob/e3f342a97f426d678c3dc1cb656003ae71567b37/extensions/memory-core/src/memory-forget-content.ts#L14) before adopting that behavior.

On main, source entry points were unavailable for `claim` (15), `recall-path` (13), `corpus-path` (13), `contamination` (12), `dream-policy` (10), `budget` (8), `dream-dedupe` (6) and `promotion-text` (5). These 82 errors leave the candidate run incomplete. They cannot close findings or establish that equivalent behavior disappeared everywhere.

All seven narrow Forget inputs agree with the pin. The separate [deletion review](../reviews/deletion.json) and [stateful replay](../evolution/forget.json) show why even matching behavior can carry P0 risk. An unrelated note can disappear on apply. Prioritize retention and recovery tests independently of the mismatch totals.
