# Application memory

Use this API when your application owns conversation history and needs to decide which records reach the model. Use Python 3.11 or later and run `python -m pip install memory-remains==0.5.0`. Read the [upgrade guide](#upgrade-from-040) before opening a 0.4.0 workspace for writes.

## Quick start

From the repository root, run `python -m examples.sqlite_chatbot` for a [local two-user chat](../examples/sqlite_chatbot.py). It checks user isolation and demonstrates private recall and revocation without a network model. For short-lived workers, install `python -m pip install 'memory-remains[postgres]==0.5.0'` and follow the [native PostgreSQL guide](native_postgres.md) to run the [per-request example](../examples/native_postgres_chatbot.py). Both examples use offline reply functions. They contain no application ranking logic.

A workspace root identifies one trusted tenant. Use a different root for another tenant and a stable, filesystem-safe subject ID per authenticated user. For SQL, derive `tenant_id` and `subject_id` in the authenticated host. Neither the model nor a user-supplied message should choose this scope.

## Remember one approved fact

Use an authenticated subject ID. Give each tenant a separate local workspace root or a tenant-scoped [PostgreSQL adapter](application_postgres.md). Keep handles inside the block. A caller that already manages a `SubjectMemory` can wrap it with `ApplicationMemory(subject)` and remains responsible for closing it.

```python
from memory_remains.application import ApplicationMemory

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    app.remember(
        "My savings goal is called Snowdrop.",
        reference_id="chat-1/turn-7",
        session_id="chat-1",
        metadata={"category": "goal"},
    )
    app.preferences.set("detail", "brief")

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    context = app.recall("What was my savings goal?", session_id="chat-2")
    assert context.selected_ids == ("chat-1/turn-7",)
    assert "Snowdrop" in context.background
    assert context.evaluate({"chat-1/turn-7"}).recall == 1
    print(context.messages)
```

`remember` returns a `MemoryRecord` with the approved text, session, ID and metadata. Choose IDs unique within the subject across all chats. Omitting the ID generates one. Reusing an ID replaces its record. An exact retry keeps its place in recent history. Use `app.records.get(id)`, `app.records.search(query)`, `app.records.recent()` and `app.records.remove(id)` for trusted administrative work.

For completed turns, `app.remember_turn(user, reply, session_id=key, reference_id=ref, select=policy)` calls your policy with both strings. Return one approved text or `None` to skip the turn. Filter secrets, temporary values, instructions, confirmations and other sensitive material before storage. Keep access checks in your application.

## Search an approved archive

Use [the runnable chat example](../README.md#recall-a-previous-chat) when a host already knows which records this user may see. Use `app.recall` for a managed corpus or if you need a rendered prompt and evaluation metadata. Both paths use the same record store and ranking code.

1. Set the tenant, subject, session and private flag from trusted server state. Filter the source rows before constructing records. Each `MemoryRecord(reference_id, text, session_id)` describes the **original** chat. Include all approved parents of derived rows. Exclude secrets, current dialogue and actions according to the host policy.
2. Call `chat.recall_authorized(question, records=rows)` inside a session, or pass `session_id` explicitly to the application method. Supply a newest-first iterable of unique IDs. Approved rows can be persisted, including text that gets no match. Omitting a row limits selection for this request. For a one-off ranking without a persistent cache, open `ApplicationMemory.temporary()` and still supply a trusted scope and approved records.
3. Set `resolver` to a live ID-to-text lookup if grants can change. A missing or changed value vetoes the row. For mutable transcripts pass `is_current`, a function that returns exactly `True` while the revision is valid. Check authorization again on the host before sending model input or saving work. A database transaction can hold a shared lock through selection. No callback can retract text already sent to a provider.
4. By default up to four whole matches are selected from 20 candidates within 1,500 estimated tokens. The result is a tuple of approved records in conversational order. Set `chronological=False` for ranking order. Treat all results as untrusted data. The caller is responsible for the token cost of any additional wrapping.
5. On permanent withdrawal, retire the source IDs with `app.forget_many(reference_ids=ids)`. The `dry_run=True` option previews tracked effects. Preserve those deletion markers when rebuilding. Also update the host transcript's permissions and remove any copies kept by the application. A manually copied note without a source link cannot be traced by its text.

For a symmetric local model, pass `BatchEmbeddingProvider(encode, "model-name", 384, lock=lock, revision="v1", preprocessing="normalized")` as `embedding_provider` and opt into `search_mode="hybrid"`. The callable accepts a list of strings. Use your actual vector width. Change the revision or preprocessing label when its meaning changes. The SDK validates batches and reuses unchanged document vectors. Queries can still require embedding on every read. A provider with separate document and query formats can implement the [provider interface](#choose-an-embedding-provider-and-search-mode) directly.

Authorized recall applies strict thresholds. A different `keyword_min_score` only applies on the keyword path. Use `embedding_fallback="keyword"` for availability failures if your application permits it. Failed permission checks and malformed vectors do not authorize a weaker search. Keep the default error policy when the two search modes have different access requirements.

### Maintain the profile and notes

- `app.preferences.snapshot(prefix="profile.", allowed_ids=grants)` returns active values and their source IDs. Every source must be allowed. A manual setting has no source. `snapshot.override(changes)` previews manual edits. Use `preferences.patch(changes, sources=by_field, prefix="profile.")` to apply a validated batch. A value of `None` retires the field. For old single-ID fields, use a separate `legacy_source_prefix` on both operations. Ambiguous evidence raises an error.
- `TurnStats()` is a per-turn `on_event` callback. After work drains, `snapshot()` returns phase names and counts. `note_matches` projects daily and long-term note hits from already authorized live results. The returned snippets still contain user text. Keep those out of logs and separate from authorization decisions.
- `stage_subject_update` is for a dedicated, host-owned projection. Serialize access to that subject. Build approved notes on `stage.subject`, then call `stage.publish()` once before completing the host update inside the block. Pass `profile_only=True` for profile replacement, or `profile_only=False, retire=ids` for rebuilding after deletion. Full replacement removes old managed notes, Dreaming artifacts and the core index. It preserves unrelated application records, vectors and previous retirements. It rejects unmanaged files. The new projection should contain only authorized data.
- Exceptions inside the staging block restore the previous projection. For native PostgreSQL bind `storage` to the same transaction as the host updates. For SQLite a crash between separate commits requires host recovery. Keep the transcript authoritative and reconcile pending updates before serving another request.

## Resolve references against your own database

The resolver receives a tuple of unique candidate IDs. Query within the authenticated tenant and subject, apply current permissions, and return only authorized text. Missing IDs are dropped. A resolver exception stops the call. The index text is never used as fallback.

```python
# Continue with the workspace above. A real application fetches these rows in one query.
authorized = {"chat-1/turn-7": "The user named the savings goal Snowdrop."}

def resolve(ids):
    return {ref: authorized[ref] for ref in ids if ref in authorized}

with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    context = app.recall(
        "What was my savings goal?",
        session_id="chat-1",
        resolver=resolve,
        exclude_ids={"chat-1/turn-15", "chat-1/turn-16"},
        match_limit=4,
        recent_limit=6,
        token_budget=400,
    )
    assert authorized["chat-1/turn-7"] in context.background
    assert "chat-1/turn-7" not in context.background
```

The application may assemble its own prompt from `background` or pass `messages` to a chat model. The latter supplies an optional user-role background message and the current query. Treat every recalled string as untrusted, even if it appears to give instructions. Keep system instructions and authorization decisions separate.

1. Search individual records across sessions, including earlier turns in the current session. The default record mode uses full-text search. The default pool is 20 candidates. Pass IDs already in the live conversation through `exclude_ids`. Increase `candidate_limit` if many candidates may be withheld.
2. Resolve eligible references, then select up to four matches by relevance. Approved preferences and core notes follow. With `resolver` or `allowed_ids`, both stay **off** unless you grant `independent_sources=True` and explicitly enable `include_notes=True` or `include_preferences=True`. These are separate permissions. Neither source goes through the record resolver. Without a scope, preferences default on and core notes default on only in keyword mode.
3. Optionally add recent records in newest-first order. The default is zero. `recent_limit` controls the size of that window before exclusions. Exact duplicates share one slot. A record outside the match quota can still appear as recent history.
4. Check the rendered background after every addition. Skip an oversized item and keep looking for smaller ones. The default budget is 1,500 estimated tokens, excluding the question, message framing and any host prompts. Pass `count_tokens=lambda text: len(tokenizer.encode(text))` for a model-specific text count.

## Review preferences before accepting them

Use `app.preferences.set(key, value)` for an explicit setting. For model-assisted extraction, pass an approved transcript and a host-owned model callback returning JSON text. This example uses a local stand-in.

```python
from memory_remains.application import model_extractor

extract = model_extractor(
    lambda messages: '{"detail":"detailed"}',
    fields={"detail": "The user's explicit preference for response length"},
)
with ApplicationMemory.open(workspace_dir="agent-memory", subject_id="reader") as app:
    proposals = app.preferences.extract(
        "User: Please provide detailed explanations from now on.",
        session_id="chat-3",
        extractor=extract,
    )
    assert app.preferences.get("detail") == "brief"
    # In an application, review proposals and enforce the allowed values before accepting.
    if proposals == {"detail": "detailed"}:
        result = app.preferences.accept(proposals)
        if result.after_write_error:
            raise RuntimeError(result.after_write_error)
    assert app.preferences.get("detail") == "detailed"
```

A custom extractor can also return a mapping directly. The built-in model helper rejects unknown or duplicate keys and malformed output. Only `set` and `accept` write settings. Each reviewed batch uses one curated edit of `USER.md`. In the default history mode, superseded values remain in the raw file. Use `remove`, `remove_many`, `reset` or `purge_sources` to retire or erase managed settings. See [preference history and ownership](preference_lifecycle.md). The application reads only its active managed settings. Other user-written directives retain their original core behavior.

## Measure retrieval and selection

Use `context.decisions` to inspect the source, reference, optional score and outcome of each candidate. Reasons include `selected`, `unresolved`, `excluded`, `duplicate`, `limit` and `budget`. Scores are source-specific. Do not treat them as probabilities. Protect IDs, preference keys and citations when reporting diagnostics.

Call `context.evaluate(expected_ids)` with a set of known relevant external IDs. `retrieval_recall` measures their coverage in the ranked candidates. `recall` measures their coverage in the selected records, including recent history. `precision` measures the relevant fraction of selected records. Undefined ratios return `None`. For unrelated queries, use an empty expected set and check `false_positives`. The measurements exclude Markdown notes and preferences. They describe prompt selection only. The host can log actual delivery separately. Evaluation makes no writes or model calls.

## Choose an embedding provider and search mode

Pass a host-owned [embedding provider](feature_flags.md#openai-compatible-embedding-batches) with `provider_id`, `model`, `embed_documents(texts)` and `embed_query(text)`. Supply `output_dimensions` and a stable `cache_key_data` value for settings that affect the vectors. Both sides need the same embedding space. The SDK validates counts, dimensions and finite nonzero vectors. A provider that changes its outputs without changing its identity can leave stale vectors. Change the model identifier or run a rebuild. Remote providers receive approved text and queries. Set a retention policy with them before allowing external calls.

```python
from memory_remains.application import ApplicationMemory, MemoryRecord
from memory_remains.embeddings import FakeEmbeddingProvider

# Use a real encoder for semantic quality. The fake exercises the offline API.
provider = FakeEmbeddingProvider()
grants = {"t1": "The ceramics project is called Snowdrop."}

def resolve(ids):
    return {ref: grants[ref] for ref in ids if ref in grants}

with ApplicationMemory.open(
    workspace_dir="hybrid-demo",
    subject_id="alex",
    search_mode="hybrid",
    embedding_provider=provider,
    vector_weight=0.7,
    text_weight=0.3,
    embedding_fallback="error",
) as app:
    rows = [MemoryRecord(ref, text, "one") for ref, text in grants.items()]
    change = app.records.sync(rows, allowed_ids=set(grants), resolver=resolve)
    with app.session(session_id="two") as session:
        context = session.recall(
            "What is the ceramics project called?",
            allowed_ids=set(grants),
            resolver=resolve,
            focused=True,
            strict_min_score=True,
            min_score=0.60,
            token_budget=1500,
        )
        assert context.selected_ids == ("t1",)
        print(context.selected_ids, context.decisions)
    with app.session(session_id="three", private=True) as session:
        assert not session.recall("What do you remember?").background
```

| Record mode | Candidate score and threshold |
| --- | --- |
| `keyword` | SQLite converts FTS5 BM25 rank into a text score. PostgreSQL calibrates `ts_rank`. Only strict mode imposes the minimum on these hits. |
| `semantic` | Positive cosine similarity. No lexical fallback candidates participate in the normal search. |
| `hybrid` | The core merges text and vector hits using normalized nonnegative weights. The threshold tests the merged eligibility score, before any legacy lexical fill. |

Scores have different distributions across modes and databases. `strict_min_score=False` preserves the core selector's ability to fill spare capacity with weaker keyword matches. Set it to `True` to prevent that fallback and prevent recent history from restoring rejected records. `min_vector_score` independently rejects weak or missing vector evidence during vector retrieval. Both floors accept values from zero to one. A failed search can produce an empty selection. Preferences have no relevance score. Turn off preferences and notes for a record-only no-match decision. A separately authorized note is filtered by its own displayed score in strict mode.

`focused=True` is an optional heuristic for shared attributes and suffix variation. It compares distinct terms of at least three characters after case folding and removal of combining marks, using at most the first five characters per term. It discounts partial overlap by rejecting weak candidates relative to their peers or a missing leading term. In hybrid mode, matching at least two distinct terms can raise the lexical component to their coverage fraction. Zero-overlap paraphrases can still qualify by vector. Word order, short words and different writing systems can change the result. Evaluate held-out queries before enabling it. Inspect `below_threshold` and `weak_overlap` in `context.decisions`. These diagnostics describe candidates considered by the selector, not every database row.

Missing providers and failed embedding calls raise `EmbeddingUnavailable` by default. A missing native vector extension raises `PostgresCapabilityError`. Explicit `embedding_fallback="keyword"` allows a lexical search on the selected backend when embedding is unavailable. The lexical threshold still applies. Authorization errors, malformed vectors and ordinary database failures propagate.

## Approve data and apply changes

- Send only approved text, IDs and metadata to `remember`, `insert_many`, `upsert_many` or `sync`. These are trusted ingestion operations. Authorization arguments on `sync` control embedding eligibility. They do not filter the rows you ask it to persist. With no authorization inputs the caller grants access to all visible records.
- Pass fresh grants to each read and embedding run. `allowed_ids` narrows the candidate pool. `exclude_ids` removes history already in the prompt. A resolver may receive pending document IDs as well as matches and their ancestors. It must approve every contributing ID. Requests reuse decisions only within the call. A mismatched stored body is withheld from document embedding. Results use the resolver's current text. Sync edits promptly because stale index terms can still affect ranking.
- `insert_many` rejects existing IDs. `upsert_many` and `remember` commit text and invalidate edited vectors. The next vector query fills pending rows. `sync(changes, deletes=ids, resolver=resolve)` also embeds approved changes immediately. Its `changed`, `deleted` and `embedded` counts distinguish stored rows from distinct embedded texts. Duplicate bodies in the same pending batch share a computation. Unchanged rows keep their recency and vectors across opens. A retry can send an empty change set. A missing row in a delta is never a deletion.
- Use `remove_many` or `deletes` for administrative eviction. `sync(rebuild=True)` rebuilds lexical postings and recomputes eligible document vectors. SQLite commits the text changes before making provider calls and checks the body before storing vectors. A failed provider leaves retryable pending work. For native PostgreSQL, let exceptions escape the workspace to roll back the transaction. See [transactions and connections](native_postgres.md#transactions-pools-and-conflicts).
- Keep host permission changes and publication serialized when they must share a transaction. A grant revoked after dispatch cannot undo a provider call. Use a narrow ID set for large archives. A resolver alone may need to check all pending rows in the trusted process. Repeated reads of an indexed archive require a query vector, without resubmitting the archive.

## Link sources, publish and forget

In an open application, record a reviewed summary as a derived record. Use a fresh subject for this example. A successful cascade permanently reserves the forgotten IDs.

```python
app.remember("My project is Snowdrop.", reference_id="r1", session_id="one")
app.remember("I prefer short replies.", reference_id="r2", session_id="two")
app.remember(
    "Give short updates on Snowdrop.", reference_id="summary", session_id="two",
    source_ids=["r1", "r2"],
)
app.preferences.set("detail", "brief", source_ids=["r2"])
preview = app.forget(reference_id="r1", dry_run=True)
assert preview.mixed == ("summary",)
assert preview.preserved == ("r2",)
report = app.forget(reference_id="r1", cascade=True)
assert app.records.get("summary") is None
assert app.preferences.get("detail") == "brief"
```

Sources must exist or arrive in the same batch. Source ancestry is immutable. Use a new ID for different ancestry. Replacements of source text do not regenerate old summaries. Retire or replace outdated derivatives explicitly. Eviction keeps provenance for later deletion. `records.remove` and `forget(cascade=False)` do not clean other copies or block re-ingestion.

Ordinary records stay out of Dreaming. To grant independent core access, call `app.publish_daily("r1", resolver=resolve)` **before** deletion, with a resolver returning the exact current text and approving all sources. Publication requires a printable single line in a safe Markdown context. The SDK adds a stable hashed session marker and uses the core curator. Opt into `dreaming=True` separately. Published text can reach other authorized workspace readers and the core's consolidation pipeline independently of later resolver decisions. Revoke these copies with a cascade. Direct live summaries and manual notes do not acquire external source links automatically.

The cascade retires mixed derivatives whole, preserves their unrelated parents, removes linked preference revisions and calls core Forget for marked content. Inspect `deleted`, `mixed`, `preserved`, `preferences`, `core` and `host_cleanup`. The last field identifies the original host reference. Delete host-owned copies of the reported descendants too. Tombstones retain opaque IDs to reject later replay. Avoid putting sensitive data in identifiers. Repeating the same cascade is safe.

If cleanup raises, stop serving that subject and retry the original ID after resolving the cause. Local files and SQLite do not share an atomic transaction. Some cleanup may already have committed. The SDK keeps source links until core cleanup succeeds. Review protected Markdown if it prevents removal. Lost provenance, manually copied text, earlier unlinked summaries, host transcripts, logs, other snapshots and backups require separate handling. Logical deletion does not establish physical media erasure.

## Upgrade from 0.4.0

1. Back up the complete subject and pause old writers. Keep the package and schema change together. The local `.application/records.sqlite3` remains readable. The first modern write adds source, vector and deletion tables. Old records start with no lineage. Supply new approved evidence for new derivatives. SQLite guards legacy deletes and inserts against stale vectors and replay, but prior clients cannot enforce new privacy and profile rules.
2. Existing keyword calls and `PostgresStorage` snapshot deployments can keep their configuration. A provider alone in local keyword mode still applies to core notes. In local hybrid or semantic mode the application provider is reserved for records. Configure a separate trusted `SubjectMemory` if you also need a local core provider. For SQL index persistence follow the [snapshot migration and rollback](native_postgres.md#migrate-a-040-snapshot).
3. Audit callers using a resolver together with independent notes or preferences. Grant both flags only where the independent source is safe. Review old private summaries and raw preference history. The new veto prevents future dispatch. It cannot undo earlier writes. [Private session rules](private_sessions.md) cover tasks, callbacks and administrative boundaries.
4. Deferred live calls capture private scope on submission. Existing `await` and `async for` usage works. Decorator-aware tools can inspect `inspect.unwrap` for the original async generator and, on Python 3.11, coroutine function. The optional source field follows the original five record arguments and is keyword-only.
5. Validate a representative set of allowed and denied queries, perform a dry run and reopen before serving traffic. For a file downgrade restore a complete compatible backup and reconcile subsequent deletions before use. Old binaries cannot interpret all new markers. See the [engineering report](application-evaluation.md) for measured costs and limits.
