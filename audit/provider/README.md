# Duplicate embedding indices survive a restart

**SEARCH-003 can change the first result even after the provider recovers.** A valid batch returned the amber compass on line 1 of MEMORY.md. Changing one response index to a duplicate returned the cobalt sail on lines 2-3. Both searches reported vector score 1, text score 0 and a valid index identity. The source note stayed unchanged.

The [SDK-only replay](replay_cache.py) exercises the actual provider adapter, Markdown chunker, SQLite publication, cache and `Memory.search`. It uses a new Python process for every stage, temporary databases, two synthetic text entries and one fixed query vector. Only the HTTP boundary is replaced. No provider credentials, user files or network connection are required. Run from the repository root after `uv sync --frozen`.

```sh
.venv/bin/python -m audit.provider.replay_cache > provider-result.json
```

The [recording](evidence.json) contains the exact request bodies and reply rows, persisted chunk vectors, cache bytes and decoded values, source hashes and first hits. The process returned 1 for an observed safety issue. It returns 0 if no review signals remain and 2 for a handled runtime or control failure. The preceding [paired check](../reviews/search.md) covers the upstream parser. This independent replay isolates Python persistence and recovery.

## What survived each process

| Stage | Document requests | Published vectors | Cached vectors | First line |
| --- | ---: | --- | --- | ---: |
| Valid reversed indices, separate control | 1 | Correct | Correct | 1 |
| Short batch, separate control | 1 | Rejected | Empty | None |
| Duplicate indices | 1 | Swapped | Swapped | 2 |
| Restart with healthy provider | 0 | Swapped | Swapped | 2 |
| Forced rebuild | 0 | Swapped | Swapped | 2 |
| Forced rebuild with cache disabled | 1 | Correct | Swapped | 1 |
| Ordinary restart | 0 | Correct | Swapped | 1 |
| Forced rebuild with cache enabled | 0 | Swapped | Swapped | 2 |
| Fresh SQLite path with healthy provider | 1 | Correct | Correct | 1 |
| Restart on fresh path | 0 | Correct | Correct | 1 |
| Forced rebuild on fresh path | 0 | Correct | Correct | 1 |

The provider returns the two document vectors in reverse order. The valid control marks them `[1, 0]` and the malformed response marks them `[0, 0]`. Every query response remains valid. The [adapter](../../memory_remains/embeddings/openai_compatible.py#L53) sorts and strips indices before [batch validation](../../memory_remains/index/embedding_cache.py#L231). Count, dimensions and finite coordinates all pass. [Publication](../../memory_remains/index/sqlite_store.py#L1193) associates the vectors with the wrong content hashes. A [forced rebuild](../../memory_remains/index/sqlite_store.py#L871) still consults the [cache](../../memory_remains/index/sqlite_store.py#L1253).

## Remediation and limits

Validate ownership before discarding response indices. Reject incomplete, duplicate, mixed or invalid index sets before caching any part of a response. Preserve the valid reordered case and check positional responses separately against the pinned contract. Rejection alone cannot repair earlier cache entries. A recovery test should compare the published rows, cached vectors and first hit through a second forced rebuild.

In this fixture a distinct empty SQLite path allowed regeneration without touching the original database. Bypassing the old cache for a single rebuild left the wrong vectors available for reuse. The replay covers a local text index with known synthetic vectors. It establishes no prevalence estimate, live provider fault or production database migration procedure.
