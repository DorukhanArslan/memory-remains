# Application memory and the OpenClaw reference

## Scope and revisions

The comparison covers the built-in memory plugin and the host entry points
listed below. `main` advanced during this run on 2027-01-01. The second
lookup at approximately 19:49 UTC is the reporting cutoff.

| Snapshot | Immutable source | Use |
| --- | --- | --- |
| OpenClaw v2026.12.4 | [ba32dcf00fb71074f3e8bac94d14c1cb009430a0](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) | Port reference. The annotated tag peels to the commit in [reference.json](../equivalence/reference.json). |
| Previously reviewed main | [a4ebea809efcf45f90271b2f81104c665d8d1482](https://github.com/openclaw/openclaw/tree/a4ebea809efcf45f90271b2f81104c665d8d1482) | Historical comparison requested by the host |
| First main lookup | [6ef1e0488eaefbdeed1bdefb5e54bc558b3531b3](https://github.com/openclaw/openclaw/tree/6ef1e0488eaefbdeed1bdefb5e54bc558b3531b3) | Also used in the SQL calibration probe |
| Final main lookup | [4f2593ab507e9d46fc1586079277ec3a838dd8a7](https://github.com/openclaw/openclaw/tree/4f2593ab507e9d46fc1586079277ec3a838dd8a7) | Current upstream for this report |
| Memory Remains 0.4.0 | [08fd28846d842c487ad808df99745c024b8bf348](https://github.com/DorukhanArslan/memory-remains/tree/08fd28846d842c487ad808df99745c024b8bf348) | SDK baseline |
| Python selector with strict mode | `7d97acf`, exercised in the tree at `4192e5c` | Feature branch |

The [0.4.0 application guide](https://github.com/DorukhanArslan/memory-remains/blob/08fd28846d842c487ad808df99745c024b8bf348/docs/application_memory.md#L102-L103)
explicitly separated application records from embeddings, Dreaming and Forget.
The [original comparison scope](openclaw-2026-12-4.md#release-boundaries)
excluded PostgreSQL. These two decisions explain several missing capabilities
without attributing them to a failed TypeScript translation.

## Seven findings

| Capability | v2026.12.4 | Prior and current main | 0.4.0 Python core and application | Classification of the change |
| --- | --- | --- | --- | --- |
| Hybrid external records | Hybrid files and session sources | Same scope in inspected search paths | Core hybrid existed. Application record search used FTS5 only. | Existing core reused with new host reference and resolver rules |
| Strict threshold | Lexical fallback | Same selection rule | Core reproduced fallback. Application records had no strict selector. | Intentional opt-in divergence |
| Cascading deletion | Session, participant and hook selectors | Same selectors, later cleanup changes | Core Forget existed. Record removal did not know its derivatives. | New reference mapping to an existing core capability |
| Preference lifecycle | Personal file get and set via the Gateway | Same tool | Curated directives and current/history modes existed. Application settings lacked removal. | New managed revision and cleanup API |
| Incognito | Flush and session capture veto | Veto moved for flush planning | Core veto existed. The SDK's direct summary methods missed it. | SDK privacy bug and extension of the guard to new paths |
| Incremental sync | File and session sync, staged refresh | Retained, with later recovery changes | Core reused unchanged chunks and embeddings. Records supported single writes. | Existing provider identity and validation reused for new record operations |
| Native PostgreSQL | Direct text and vector search | Retained | Original port excluded it. The 0.4.0 adapter persisted snapshots. | Selected scoring behavior ported, new Python SQL and transaction integration |

In this section, `memory/` denotes `extensions/memory-core/src/memory/`
in OpenClaw. Both main snapshots used in the earlier comparison and the final
lookup use the current symbol names below. The following are source findings
except where the probes explicitly report an execution.

### 1. Native hybrid recall

`memory/manager-search-orchestration.ts` implements
`MemorySearchOrchestration.searchCandidates`. It combines the results of
`MemorySearchRetrieval.searchKeyword` and `searchVector` from
`memory/manager-search-retrieval.ts`. The common functions are
`mergeHybridResults` and `selectHybridSearchResults` in `memory/hybrid.ts`.
[Reference orchestration](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-orchestration.ts#L104)
and [current orchestration](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory/manager-search-orchestration.ts#L145)
work on indexed sources. Neither exposes an equivalent host-owned
`reference_id` resolver contract.

The Python [record ranking path](../memory_remains/application/retrieval.py)
uses `Authorization.filter`, `index_pending` and `rank`. It maps external
identities to merge candidates in memory. It reuses `merge_hybrid_results`
without synthesizing Markdown files. A host can restrict IDs and resolve approved
text before embedding. Independent core material requires its own access decision.
This separation matters when the host has revoked an original record but a
manually authored note still exists.

### 2. Strict relevance

The [reference selector](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/hybrid.ts#L299-L344)
and [current selector](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory/hybrid.ts#L281-L322)
first test `eligibilityScore`. When there is no passing hit, a nonnegative
lexical candidate can still qualify. When there is room beside a passing hit,
a weaker lexical candidate can fill it under the vector-origin rules.
Python preserves that default. Its [strict switch](../memory_remains/index/hybrid.py)
returns immediately after threshold selection. Application keyword search
checks its own lexical score. Semantic and hybrid results go through the
common selector. A vector floor and optional focused matching are independent
application choices. A strict cutoff cannot distinguish two objects with an
equally strong shared attribute.

### 3. Source links and deletion

`extensions/memory-core/src/cli.ts` registers the selectors in
`registerMemoryCli`. `cli-index-search.runtime.ts::runMemoryForget`
calls `memory-forget.ts::forgetMemoryEntries` and `forgetWorkspaceMemory`.
Both the [reference](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget.ts#L81)
and [current implementation](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory-forget.ts#L86)
use recorded lineage, a preview and deletion markers. The current
[provenance guide](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/docs/concepts/memory-provenance.md)
also describes surviving transcripts, archives and unrelated freeform text.

The Python [bridge](../memory_remains/application/provenance.py) maps an
explicitly approved `publish_daily` to a stable core session selector.
`forget` combines the backend's `cascade`, `Preferences.purge_sources`
and [`forget_memory_entries`](../memory_remains/consolidation/forget.py).
A mixed summary registered as a derived record is retired whole. Its other
parent records survive. An independent summary or note with no source link
cannot reliably be attributed. Host transcripts and backups require separate
cleanup. The SDK does not import arbitrary external records into Dreaming.

### 4. Preferences

Both the [reference](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/tools/personal-instructions-tool.ts#L27)
and [current](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/src/agents/tools/personal-instructions-tool.ts#L27)
`src/agents/tools/personal-instructions-tool.ts::createPersonalInstructionsTool`
use an authenticated Gateway user and whole-file updates with an expected
hash. The tool does not implement keyed deletion or a record-revision ledger.

Python's [curator](../memory_remains/curation.py) already supported
`upsert_user_directive_text`. [Preferences](../memory_remains/application/preferences.py)
retains a marker on the managed bullet in both storage modes to protect
manual text. Source IDs belong to individual revisions. `remove_many`,
`reset`, `history` and `purge_sources` let a host erase selected revisions
without taking ownership of the rest of the file. See [lifecycle rules](preference_lifecycle.md).

### 5. Private admission

The pin checks incognito in
[`src/auto-reply/reply/agent-runner-memory.ts::runMemoryFlushIfNeeded`](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/agent-runner-memory.ts#L510).
Both later main revisions and the final lookup delegate that decision to
[`src/auto-reply/reply/memory-flush-plan.ts::resolveChatMemoryFlushPlan`](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/src/auto-reply/reply/memory-flush-plan.ts#L124).
`src/hooks/bundled/session-memory/handler.ts::saveSessionToMemory` checks
the key and trusted entry before capture in the
[pin](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/hooks/bundled/session-memory/handler.ts#L393)
and [current source](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/src/hooks/bundled/session-memory/handler.ts#L341).

The Python port already had `resolve_memory_flush_runtime_skip` and
`save_session_memory`. The SDK added direct sync and async summarizers
outside those paths. Their missing privacy checks were a separate SDK defect.
The [shared admission policy](../memory_remains/privacy.py) and
[bound session](../memory_remains/application/session.py) now check trusted
flags, known transcript identities and key aliases. The [live entry points](../memory_remains/live/__init__.py)
veto callback dispatch and recheck admission before publishing a summary.
Legacy local keyword reads and administrative boundaries are described in
[private sessions](private_sessions.md).

### 6. Incremental indexing

`memory/manager-sync-ops.ts::runSync` orchestrates updates.
`memory/manager-source-sync-ops.ts::syncMemoryFiles`,
`syncArchiveFiles`, `deleteStaleSourceFiles` and `deleteIndexedFile`
compare source state and remove retired rows.
`memory/manager-session-sync-ops.ts::processSessionUpdateBatch` and
`resolveTargetSessionSyncPlan` handle session changes. The
[pin](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-source-sync-ops.ts#L120)
already had change detection. The [current source](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory/manager-source-sync-ops.ts#L128)
also retains state for unreadable individual files and prevents a rebuild from
silently dropping those previously indexed notes. This last detail changed
since [the prior main snapshot](https://github.com/openclaw/openclaw/blob/a4ebea809efcf45f90271b2f81104c665d8d1482/extensions/memory-core/src/memory/manager-source-sync-ops.ts#L126).

The existing Python core uses `SQLiteMemoryStore.reindex` and
`index/embedding_cache.py`. External records now have [bulk operations](../memory_remains/application/records.py)
and per-record vectors keyed to provider metadata. The application reuses
`resolve_memory_index_provider_identities` and `validate_memory_embedding_batch`.
A host supplies record changes rather than filesystem notifications. This
separate ingestion boundary keeps external authorization in effect.

### 7. Native PostgreSQL

`memory/manager-search-postgres.ts` contains `searchPostgresMemoryKeyword`,
`textRank`, `calibrateTextRank` and `searchPostgresMemoryVector`.
`memory/manager-postgres-reindex.ts` uses `withPostgresMemoryReindex` and
`publishPostgresMemoryStage`. `memory/manager-publication-postgres.ts`
binds `bindPostgresMemoryPublication`. Outside the plugin,
`packages/memory-host-sdk/src/host/memory-path-postgres.ts` defines
`memoryPathPostgresExpressions` for exact-path indexes. Direct database
retrieval already exists in the [pin](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-postgres.ts#L83)
and remains in [current main](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/extensions/memory-core/src/memory/manager-search-postgres.ts#L86).

The earlier [snapshot adapter](application_postgres.md) ran searches locally.
The new [SQL backend](../memory_remains/application/native_records.py)
uses scoped text and vector queries plus a shared Python ranker. It adapts
the frequency-rank calibration `r / (r + 0.0027)` after a separate
[SQL probe and plan review](native_postgres.md). That probe covered the
pin, prior main and first main lookup. The last lookup's PostgreSQL search
file was byte-identical to the first lookup's. This integration uses the
host connection, subject revisions and transactions. It does not reproduce
OpenClaw's gateway database worker, stage protocol, exact-path indexes or
optional trigram ranking.

## Dreaming changed after the port

The [pinned guide](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/concepts/dreaming.md)
documents Light, REM and Deep work. OpenClaw
[removed bundled Dreaming on December 17](https://github.com/openclaw/openclaw/commit/c2aa033e5be6cf4da67d745312a6d82f88326828)
and [followed up on upgrade cleanup](https://github.com/openclaw/openclaw/commit/e8c6a88d8865373f089a2db7bcfa574089df9608).
The old guide is absent from all three sampled main trees. Their
[replacement guidance](https://github.com/openclaw/openclaw/blob/4f2593ab507e9d46fc1586079277ec3a838dd8a7/docs/concepts/memory.md#L140-L156)
preserves human-authored files and previous outputs while retiring scheduled
sweeps and machine state. The Python SDK retains its opt-in
[`AutomaticDreaming`](../memory_remains/consolidation/automatic.py). Hosts
that depend on those phases keep them. A reviewed publication is an explicit
decision to make a record independently usable as core memory.

## Executed comparisons

The [probe](../scripts/compare_application_openclaw.py) verifies the SHA-256
of each source before executing the unmodified function spans in Node.js
24.21.0. It extracts the hybrid range helper and selector, plus the incognito
regular expression and predicate. It compares complete selected payloads
against Python 3.12.7. No OpenClaw package setup or model was involved.

The threshold was 1.0. The weak row scored 0.6942261173910383 and the strong
vector row scored 1.0. Display and eligibility scores were equal in these cases.

| Input | Limit | All four TypeScript revisions | SDK 0.4.0 | New default | New strict |
| --- | ---: | --- | --- | --- | --- |
| Weak lexical hit | 1 | weak | weak | weak | empty |
| Weak hit absent from keyword candidates | 1 | empty | empty | empty | empty |
| Strong vector and weak lexical hit | 2 | strong, weak | strong, weak | strong, weak | strong |
| Same pair with no spare capacity | 1 | strong | strong | strong | strong |

All four upstream selectors matched both Python default runs on **4/4**
cases each. The strict switch intentionally changed two outcomes.
`packages/session-url-contract/src/session-key.ts::isIncognitoSessionKey`
also matched Python's `session_visibility.is_incognito_session_key` on
**6/6** inputs per revision. Full dashboard, mixed-case subagent and internal
effects keys matched. A short key, empty suffix and ordinary key did not.
Application admission expands short aliases before testing them.
This comparison does not execute the full Gateway, plugin jobs, session
hook, vector providers, Forget worker or SQL manager. It establishes no
whole-project equivalence.

### Reproduce

From this checkout with the development environment installed, use a recent
Node.js 24 release on the path. The script compares the SDK selected by
`PYTHONPATH` and prints its loaded location. The source downloads are small
standalone TypeScript files pinned to the inspected revisions.

```sh
work=$(mktemp -d)
mkdir -p "$work/baseline"
git archive 08fd28846d842c487ad808df99745c024b8bf348 memory_remains | tar -x -C "$work/baseline"
for revision in \
  ba32dcf00fb71074f3e8bac94d14c1cb009430a0 \
  a4ebea809efcf45f90271b2f81104c665d8d1482 \
  6ef1e0488eaefbdeed1bdefb5e54bc558b3531b3 \
  4f2593ab507e9d46fc1586079277ec3a838dd8a7
do
  prefix=$(printf '%.7s' "$revision")
  for file in extensions/memory-core/src/memory/hybrid.ts packages/session-url-contract/src/session-key.ts
  do
    mkdir -p "$work/$prefix/$(dirname "$file")"
    curl -fsSL "https://raw.githubusercontent.com/openclaw/openclaw/$revision/$file" \
      -o "$work/$prefix/$file"
  done
done
PYTHONPATH="$work/baseline" python scripts/compare_application_openclaw.py "$work"
PYTHONPATH=. python scripts/compare_application_openclaw.py "$work"
python -m pytest -q tests/integration/test_private_lifecycle.py tests/unit/test_preference_lifecycle.py
```
