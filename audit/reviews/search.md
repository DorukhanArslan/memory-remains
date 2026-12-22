# Memory tools, retrieval, embeddings and index publication

> **Historical study.** The findings below describe the original SDK revision. See the [December 21 review](README.md) and [current records](search.json) for the latest assessment.

The first fixes to test are validation of provider response indices, preservation of mixed-script search terms and normalization of the `limit` alias. An ambiguous provider reply reached two persistent chunk rows. A mixed-script query returned the wrong note. The ordinary search tool also returned more notes than the caller requested. Review the default session policy separately with the host owner. The observed transcript belonged to the authorized session.

The [30 review records](search.json) compare OpenClaw [v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) with SDK commit `d51d9a60553250748dfba890224b619aa3a6eadd`. Each record identifies the relevant functions and tests, scope, impact, proposed work and regression conditions. Static matches apply only to the responsibility and inputs named there. The links to tests identify related coverage, including tests that encode the current difference.

## Reproduce the paired observations

Use a clean checkout of the pinned OpenClaw commit, Node 24.22.1 and pnpm 12.15.0. Install the frozen dependencies in that checkout with `pnpm install --frozen-lockfile --ignore-scripts`. From the SDK root with its frozen environment installed, run

```sh
.venv/bin/python -m audit.reviews.replay_search /path/to/openclaw --node /path/to/node > search-result.json
```

The [replay](replay_search.py) checks the source identity and creates independent temporary workspaces. It calls the real TypeScript manager and search tool under the upstream test background context with plugins, embeddings and watching disabled for text retrieval. It forces publication, searches, closes the managers, reopens and repeats. Python uses `HostKit.open` and `dispatch` with the same Markdown bytes and timestamps. It also records the Python argument preparation helper separately. The [recorded run](evidence/search.json) includes the inputs, runtime versions, source identities, ordered rows, prepared arguments, stale flag, warning and action when present. Debug timing, transport wrappers and the complete Gateway are outside the comparison.

The script returns 0 for equal observations, 1 for differences and 2 for a handled setup or runtime failure. The recorded run returned 1. Two first-pass controls matched. The other 15 observations differ, including five reopened reads that share a pending-update warning. These are deliberately selected boundary cases with correlated outcomes. They cannot estimate a defect rate.

| Observation in the recording | Pinned result | SDK result | Interpretation |
| --- | --- | --- | --- |
| `first/alias` and `first/canonical` | Both yield one hit | `limit=1` yields two hits and `maxResults=1` yields one | SEARCH-001 starts in argument preparation |
| `first/mixed` | `memory/a.md` containing API | `memory/b.md` containing the adjacent Han pair | SEARCH-002 loses ASCII between U+5C71 and U+6C34 |
| `first/dotless` | Both rows score 0.7425926276433248 | The stem starting with U+0131 scores 0.767570162427261 | SEARCH-005 changes the boost without changing this order |
| `first/snippet` | The long note matches but the marker is beyond the prefix | Same full projected row | SEARCH-029 establishes a bounded example of prefix selection |
| `reopened/canonical` | The same hit plus pending work guidance | The same hit with no pending warning | See the subsequent [controlled reopen replay](closeout.md#search-020) |
| `sources` | Memory only | Memory and sessions | SEARCH-004 compares configured admission. The SDK-only catalog example demonstrates one effect |
| `batch/0` | Requests of 5, 2, 2, 1 | Requests of 5, 3, 2, 1, 2 | SEARCH-006 changes provider load despite equal final values |
| `batch/1` and `batch/2` | Ordered recovery by splitting | Aggregate rejection stops after one request and timeout after three | SEARCH-006 changes completion |
| `duplicate` | Rejects a duplicate zero index | Two cache entries and two persisted vectors | SEARCH-003 compares the acceptance decision |
| `cache` | Evicts orphan | Evicts live | SEARCH-019 changes reuse at capacity |
| `cpuFallback` | 0.7999999999999998 | 0.7999999970197678 | SEARCH-017 compares two different scoring paths |

The batch tests inject errors and skip backoff waits. The malformed vector test calls the upstream reader directly. On the SDK side it supplies an HTTP 200 fixture to the OpenAI-compatible adapter and reads the resulting SQLite rows. It sends no provider request. The capacity test seeds equivalent SQLite data and calls each production upsert. The CPU example compares the native fallback against the SDK's indexed-score emulation on identical binary64 inputs. It does not measure an installed native vector extension or show a ranking inversion.

## Where the contracts change

**Tool boundary.** [Memory.search](../../memory_remains/client.py#L165) supplies five results, a zero threshold and all corpora by default. The [tool](../../memory_remains/tools/memory_search.py#L140) uses a six-result default and threshold 0.35. The public schema and actual argument preprocessing require separate checks. The differential contracts `search-definition` and `get-definition` exercise definitions, while `search-arguments/limit` detects a preparation difference. SEARCH-025 through SEARCH-027 cover presentation, merge order and read paging. A read grant for an extra root does not cause that root to enter the index.

**Failure boundary.** Compare `memory-corpus.ts:97` and [deadline.py](../../memory_remains/tools/deadline.py#L306) for the default 30-second corpus deadline. The SDK can emit a durable-memory keyword snapshot before embedding, invalidate a prior snapshot and interrupt an open SQLite statement. Mission-critical checks are cancellation while acquiring a read generation, invalidation before a delayed provider returns, and renewed session visibility before exposing any partial transcript. The normal replay does not induce those races. SEARCH-007 concerns the supplied upstream worker error code. SEARCH-016 records process-local cooldown isolation by workspace.

**Ranking boundary.** The pinned `manager-search-orchestration.ts:119` limits each candidate probe to 200 after multiplication. The [SDK search](../../memory_remains/index/sqlite_store.py#L1448) expands its working window before applying the candidate cap. Testing only the final result count can miss changes near the probe boundary. Trace body and filename hits independently, including exact path, basename and stem precedence, before joining by chunk ID. Inspect the pre-decay eligibility score and the score used for ordering separately. SEARCH-021 through SEARCH-024 detail scaling, MMR, project and importance factors and half-life decay. SEARCH-002 concerns fallback keyword extraction. The MMR tokenizer is a separate implementation.

**Provider boundary.** At this pin `src/agents/memory-search.ts:95` resolves `auto` to the OpenAI provider ID and honors explicit `none`. Provider initialization and failover run outside this resolver. The SDK accepts a host-supplied provider. Its OpenAI-compatible text adapter is one implementation. Local model ownership, credentials and a secondary provider are separate host responsibilities. The `embedding-order` differential cases exercise valid permutations, positional responses and invalid indices. For remediation, verify both query and document paths and inspect persistent cache contents after a malformed response. Test a model or dimension change while a previous generation is in flight.

**Persistence boundary.** Compare `packages/memory-host-sdk/src/host/markdown-chunks.ts:75` and `manager-index-preparation.ts:53` with [chunking.py](../../memory_remains/index/chunking.py#L104) and [source preparation](../../memory_remains/index/sqlite_store.py#L1341). The SDK uses weighted character estimates, 400 target tokens and 80 overlap tokens by default. Curated MEMORY.md and USER.md entries retain spans across fragments. Heading attachment, carrier removal, reset cutoffs, provider limits and provenance can change the final publication independently of raw chunking. Compare content hashes, line ranges and persisted metadata at each stage.

The [SQLite schema](../../memory_remains/index/sqlite_store.py#L447) separates chunk rows with text-encoded vectors, body and path FTS5 tables, source snapshots, publication metadata, revisions and a binary64 embedding cache. Native storage has different row layouts. Inspect logical state across rebuilds instead of assuming interchangeable databases. SEARCH-018 distinguishes prepared transactional replacement from resumable shadow work. SEARCH-028 covers lookup precedence, independent of capacity eviction. Process death during replacement, database corruption, competing publishers and rename followed by watcher shutdown still require paired recovery tests. PostgreSQL, trigram indexing and structured media are separate optional capability gaps.
