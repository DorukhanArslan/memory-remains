# Keep a conversation private

Choose a private identity before the first turn. Give each person a separate workspace and catalog. Workspace notes are shared by conversations that can access that workspace.

## Application sessions

Choose privacy in the authenticated host, before handing any turn to memory. A model
must never choose the privacy flag, subject or session ID.

```python
with app.session(session_id="chat-3", private=True) as session:
    context = session.recall("What do you remember?")
    assert context.background == ""
    assert session.preferences.extract("Call me Alex", extractor=extract) == {}
    result = session.record_session_summary(transcript=transcript, summary_llm=summarize)
    assert not result.wrote
```

The bound methods supply the session ID. A private recall preserves the current
question for the caller. It omits stored context, token counting, resolution,
embedding and Dreaming. Explicit `remember` raises `ValueError`, as it did for
incognito keys in 0.4.0. `remember_turn` skips selection and returns `None`.
Preference reads are empty and edits are skipped. Neither summary variant runs
redactors, a trace sink or the model. Both return the existing `silent` skip
reason with empty path and text fields. The host still owns the decision to
send a question to its own chat model.

An OpenClaw incognito key (including a short key such as
`dashboard:incognito-example`), a known private catalog entry or a trusted
private flag vetoes admission. Passing `private=False` cannot override that
veto. The session context protects calls on the enclosing application in the
same execution context. A nested ordinary session cannot downgrade it.
Independent asynchronous tasks keep separate context. Newly created asyncio
tasks inherit the veto. When using a thread pool, use the bound handle and
finish work before closing the session. Bare calls submitted to a new host
thread or process need the host to propagate the flag explicitly.

The same identity check applies to host writes, direct core searches and
application requests. When several active aliases share one transcript ID,
a private flag on any alias covers all of them, regardless of catalog order.
A retained private ID stays blocked before its first message and after a key
rotates. A new ordinary ID on the rotated key can operate independently.
The check reads catalog identity metadata without loading transcripts.

### Lower-level calls and upgrade from 0.4.0

- Direct `SubjectMemory.record_session_summary`,
  `async_record_session_summary`, `prepare_live_turn` and `stream_live_turn`
  accept `incognito=True`. Preference extraction also accepts that flag.
  Private live streams stop before delivering events to a model or trace sink.
  Summary admission is checked again after a model response so a revocation
  during an await can stop publication.
- For compatibility, legacy direct core searches, `HostKit` and live preparation
  with an incognito key can still read local keyword results without recording
  recall evidence. Searches with an embedding provider or supplements return
  no results. Use the application session when all recall must be disabled.
- The SDK checks privacy before queue submission. This does not erase work
  submitted by ordinary sessions or data written by older SDK versions.
  Review existing daily summaries when upgrading.
- Sessionless administration, raw workspace files, host-owned databases,
  backups, provider retention and host logging stay under the caller's
  control. A scope is a control for SDK calls, not a sandbox for arbitrary
  file access or a permanent registration of the session ID. Reapply host
  policy on every request.

## Add personal instructions

A host that intentionally shares a workspace can bind a private turn to a [verified personal USER.md](personal_profiles.md). Keep identity resolution, session authorization and the catalog in the trusted host.

## Store a private conversation in memory

Use a fresh session ID and an incognito key. Pass the key on every transcript operation so the catalog can distinguish private and durable conversations even if two IDs collide.

```python
from uuid import uuid4

from memory_remains import SessionState
from memory_remains.session_catalog import MemorySessionCatalog

catalog = MemorySessionCatalog("sessions.sqlite")
state = SessionState.new(
    session_key=f"agent:main:dashboard:incognito-{uuid4().hex}",
    session_id=uuid4().hex,
)
catalog.upsert_session(state.session_key, state.entry)
catalog.append_message(
    state.session_id,
    {"role": "user", "content": "What did we discuss?"},
    session_key=state.session_key,
)
```

The catalog routes this conversation to process-local SQLite. A second handle in the same process can read it with the same catalog path, agent and key. A new process starts without its entries. Short keys such as `dashboard:incognito-demo` resolve under the catalog's agent before storage selection.

## Keep private turns out of durable runners

`HostSessionRunner.open()` checks the incoming flag, canonical key, catalog and any supplied visibility context before opening the workspace. The managed runner applies the same check. Either a private key or an `incognito=True` flag in the incoming or stored session vetoes durable admission. A reused ordinary key and ID cannot override a private request. The runner rechecks permissions after preparing the prompt. The catalog checks both current and retained records in the same transaction as host metadata, transcript and control writes.

A flag alone cannot move an ordinary chat to volatile storage or erase its earlier history. Use a private key for catalog writes. If the host changes modes, start a new conversation. Treat a rejected admission as a request to select the correct identity.

## Child session ownership

When supplying trusted catalog rows, keep `childOwnerSessionKeys` current. The SDK treats this list as the host's ownership decision. A parent omitted from the list cannot regain child access through older `spawnedBy`, `parentSessionKey` or `ownerSessionKey` fields. Omit the list for legacy rows that still use those relationships. A scoped grant or a broader visibility policy can independently allow access.

An empty list grants no child access for search, status or send. For transcript history alone, the SDK follows [OpenClaw's protocol v4 compatibility rule](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/tools/sessions-access.ts#L367-L381) and checks older relationship fields when the list is empty. To revoke history access too, remove obsolete relationships when publishing an empty list. The SDK checks the transcript ID and any required child relationship again before returning history.

When using a catalog-backed visibility context, the SDK rechecks returned child keys against the current catalog entry. Removing an owner list makes the older relationship fields relevant again. An absent, expired or unrelated parent cannot reuse the prior list's authority. A row with a different key or agent cannot prove ownership of the requested child. An independent host lookup without a bound catalog remains responsible for returning current ownership data.

## Search and maintenance

When search finds archived transcripts, the SDK resolves their identities before checking current conversation visibility and child ownership. If a private destination becomes shared during archive lookup, private recall withholds session hits. With the `configured` corpus, authorized workspace notes can still appear.

With `SessionVisibilityContext.from_catalog()`, the SDK also checks each archive against the catalog snapshot used for visibility. A change to its session key, transcript ID or path during lookup withholds that archive from the current results. A scoped grant authorizes only its expected transcript ID. Live and archived generations can share a session key. When supplying independent readers, ensure the archive inventory and session metadata refer to the same catalog state.

With [HostKit](host_kit.md), pass the session on every call. Authorized local keyword search hits remain available when there is no embedding provider. A private search contributes no recall counts, query hashes, recorded or skipped recall events, or Dreaming jobs. This covers legacy tracking with `dreaming_enabled=True` and automatic Dreaming with `dreaming=True`. If the catalog privacy check fails, the search skips recall recording. An application calling the search tool directly must supply its trusted `agent_session_key`. For a retained conversation, include its ID in `MemorySearchToolContext.requester_session_id` as well.

Private sessions skip automatic and forced flushes. Resetting one preserves its private flag and skips the session note. Session-bound dispatch refuses curated write tools such as `append_daily_note`. Direct administrative use of a workspace outside the private context has no session information. Review provider, callback and application logging separately.

An independent visibility reader can veto recording even when the workspace catalog permits it. The search checks privacy again when its queued recall worker starts. Serialize external permission changes with your own requests when you need a transaction across separate systems. An earlier authorized write remains committed when a later operation is denied.

These safeguards describe SDK host behavior. The [pinned OpenClaw search tool](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.ts#L448-L478) submits surfaced primary hits when Dreaming is enabled. That code alone does not establish how a Gateway chooses a private session's store.

## Deletion and session-derived recall

When a host submits a memory hit derived from a conversation to `record_short_term_recalls`, supply its `sessionOrigin` and the same `origins` ledger used for Forget. This also applies to daily signals and grounded candidates. A declared origin requires a nonblank string `agentId` and `sessionId`. If either is invalid or the ledger is missing, the SDK skips that hit before updating any entry or emitting a recorded or skipped event. Other eligible hits in the batch still count.

Earlier releases could record a supplied session origin as anonymous when the ledger was missing. Pass the ledger explicitly on direct calls. For search tools, `recall_origins` takes precedence over a matching store's `revision_fence.ledger`. Subject recall and Dreaming can also use the store's bound ledger. The SDK never chooses a database from a path alone. A queued search cannot acquire a new ledger while waiting. If its ledger changes, the worker skips its session-derived hits. An authorized search still returns its results.

An absent or null `sessionOrigin` still identifies an independent hit. Keep the original session metadata on conversation-derived hits. The SDK cannot reconstruct missing links from old anonymous entries. A source ledger failure stops publication. Direct callers receive the error and can retry with the same ledger.

The host chooses the database. Inside that database, Forget, ingestion and recall compare agent IDs after trimming surrounding whitespace and converting to lowercase. Session IDs and punctuation stay distinct. Use the same database mapping for each spelling of an agent ID. The SDK never searches another database to find a matching owner.

A deletion marker prevents a new recall entry and suppresses observer details for the forgotten source, including skipped hits. Paths outside the workspace are also omitted from recall events. These checks govern recording. A separately authorized search of a surviving shared note can still return it.

## Keep Active Memory prompts out of search

An Active Memory recall run can search permitted conversations. Its own prompt stays out of the session index. The SDK recognizes the [OpenClaw recall ID, key suffix and plugin owner](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/active-memory-recall-session.ts). Quoting a recall ID in an ordinary note or conversation has no effect.

Supply the same session catalog whenever you open the workspace, including with `reindex=False`. The SDK checks the recorded owner of the transcript window. Each archive has its own identity, so an earlier conversation stays visible when a later run reuses the ID. A missing historical owner supplies no evidence of a recall run. If reading the owner fails, session search cannot proceed. Memory-only search remains available.

When opening a low-level `SQLiteMemoryStore` directly, call `store.bind_session_catalog(workspace)` before searching an existing index. The workspace supplies the catalog or the standalone session directory. Without that metadata the store can recognize only recall IDs in paths or published archive owner records.

Search excludes old prompt rows before applying keyword, path and vector limits. A successful refresh of the affected session sources removes those rows from the index. A failed refresh leaves the prior publication intact with the same search filter. No transcript or archive is deleted.

A session with a matching recall alias stays excluded even if an ordinary alias points to the same transcript. Updating a session record cannot transfer an existing recall transcript to another plugin. When an ordinary archive changes owners, search withholds the previous publication until a refresh if the index recorded its original owner.

Use a distinct archive name for each new generation. For the same agent and archive name, `record_archive()` raises `ValueError` if an update would replace a known Active Memory ID or key with an ordinary owner, even when the file has already changed. This protects older indexes that lack owner records. If an earlier writer already erased the only evidence of recall ownership, the SDK cannot distinguish that archive from an ordinary one. Verify the original owners and archive contents before serving or rebuilding such an index.
