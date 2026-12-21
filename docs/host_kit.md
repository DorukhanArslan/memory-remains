# Connect an agent

Your application supplies the model, authenticates the sender and controls tool permissions. Use a separate workspace for each user. A workspace holds shared notes. A session identifies one conversation.

## Persist a conversation

Run the [two-turn example](../examples/host_session_lifecycle.py) from the checkout. A scripted model saves a preference, a decision and an event in one turn. It finds the decision on the next turn and reopens the transcript. No API key is required.

```sh
uv run --frozen python examples/host_session_lifecycle.py
```

Check `firstTurn.files` for the three paths and `immediateFollowup.actualHits` for the citation. Line numbers depend on the existing file content.

To connect your model, replace the scripted callbacks.

1. Open a `MemorySessionCatalog` from `memory_remains.session_catalog` in a separate SQLite file in the workspace. Pass it and a `SessionState` to `HostSessionRunner.open()`. Reuse the authorized session key and ID after a restart.
2. Call `outcome = await runner.run_turn(text, execute=callback, execute_flush=flush, sender_is_owner=is_owner)`. Determine ownership from the authenticated sender. Use the same `request_id` for retries of one request.
3. In the callback, send `turn.model_request()` to your provider through its adapter. Record each assistant message, including tool calls, with `turn.record_message()`. For each call, use `await turn.dispatch_async(call_id, name, arguments)`. Send the updated request back to the model until it replies.
4. Return a `HostModelResult` with token usage. Check `outcome.ready` and `outcome.failures` after the turn.

The short example omits maintenance. A due flush needs a separate `execute_flush` callback. Use its `turn.messages` to save durable facts to a daily note before compaction. Keep the maintenance reply out of the chat.

To resume interrupted work, check the caller's current permission to run the agent. Send the restart event to the original session with a stable request ID. A removed or replaced session cannot receive the event.

For [private chats](private_sessions.md), use an incognito key with the in-memory session catalog. `HostSessionRunner` rejects private keys and incognito flags from either the caller or the stored session.

Use [`ManagedHostSession`](../memory_remains/host/managed_session.py) to manage the catalog and index together. Searches read the last published index. New session messages normally appear after 30 seconds without writes or active turns. A five-minute background check finds missed updates.

## Manage your own conversation history

If your application already stores history, replace `call_my_llm` in the [HostKit example](../examples/quickstart.py) with your provider call.

| Stage | SDK call | Host action |
| --- | --- | --- |
| Open | `HostKit.open()` | Select the workspace and search mode. |
| Prepare | `kit.before_turn(state)` | Send the system prompt, user input and tool definitions to the model. |
| Execute | `kit.dispatcher(turn.session)` | Send each tool result back to the model. |
| Complete | `kit.after_turn()` | Deliver the reply. Supply the transcript, usage and actual model context limit. |
| Flush | `record.flush` | Run the requested maintenance turn. Pass its result or error to `complete()`. |
| Reset | `kit.on_new_session()` | Save the returned session state. An incognito reset returns `saved=None` and writes no session note. |

Complete a flush with the latest state of the session that requested it. The session ID and catalog key must still match. Short keys and their fully qualified forms are equivalent within the workspace agent. If the state belongs to another session, `complete()` raises `ValueError` and leaves the request open. Retry completion with the correct state without repeating writes that already succeeded.

See the [LangGraph guide](integrations/langgraph.md) or the [streaming example](../examples/live_streaming.py) for other model loops.

## Report unavailable transcript usage

If your adapter cannot read the history used for token estimation, pass `transcript_usage_available=False` to `kit.prepare_flush()` or `kit.after_turn()`. The same keyword works in `resolve_memory_flush_runtime_accounting()`. A new prompt alone cannot reach the threshold when earlier usage is unknown. A fresh positive token total or an independently verified transcript byte count can still trigger a checkpoint. Only supply a byte count for the current session and compaction cycle.

The default is `True`. Pass `transcript_events=()` for a readable empty history. In that case the new prompt contributes to the estimate. Omitting events or passing `None` uses the visible `transcript` for estimation as before. The flag affects estimation only. A request still uses the visible messages you supply. If you cannot verify their ownership, visibility or trust, defer maintenance until you can obtain the current session and its visible messages together.

Use positive whole numbers for model token limits and nonnegative whole numbers for token thresholds and byte counts. Validate these values in your adapter. Direct numeric helpers do not support strings, nulls or non-finite numbers. Set `timezone` to your host timezone and `flush_timezone` to the user's preference if available. The kit rechecks the target date when preparing the file.

## Recall missing context

Set `FeatureFlags(memory=False)` to withhold both `memory_search` and `memory_get` from the model. Earlier versions of HostKit still offered both tools and could return a file excerpt through `memory_get` with this setting. HostKit now omits both definitions and refuses calls to either tool. If you select tool names explicitly, leave both out of the list when disabled.

Your application can still call `kit.memory.search()`, `kit.memory.get()` and the store directly. The flag leaves workspace context, standing intents and curated writes under their own controls. To withhold the curated write tools too, set `curated_memory_writes=False`.

Use what the current turn already supplies. When an answer needs a missing detail about prior work, ask the model to use `memory_search` with the `corpus` field omitted. This searches the host's configured sources. The tool description mentions indexed session transcripts when ordinary searches include them. A host can index transcripts separately while limiting ordinary queries to memory files. Tool descriptions never grant access to additional sessions or files.

Use `memory_get` for the necessary lines of a known memory file. For session hits, use only the session tools the host offers. Search line numbers cannot locate an excerpt in session history. Keep the recall section in the system prompt when an adapter defers tool descriptions.

Request `corpus=all` when compiled wiki supplements are needed. If the wiki is optional, `not-registered` alone is informational. Report a top-level warning or action, `disabled=true` or `stale=true` to the user. A request for `corpus=wiki` alone can return a top-level warning when no wiki is registered.

## Limit search results

Use a positive integer in `maxResults` to cap the results returned by `memory_search`. `HostKit.dispatch()` checks `maxResults`, `max_results` and `limit` in that order. The first key present wins, even if its value is invalid. For example, `{"query": "cedar", "max_results": 2, "limit": 1}` requests at most two results.

If you use the registered search tool directly, call `tool.prepare_arguments(args)` before validating against `tool.parameters` and passing the prepared arguments to `tool.execute()`. The schema requires a positive integer when the count is present. Direct execution without schema validation accepts numeric text and treats `null` as an omitted count.

## Read results during indexing

With `memory_publication="on-search"`, a search can read the last published index while the host updates changed notes in the background. Check `stale`, `warning` and `action` even when the search returns hits. An empty result during an update can miss a newly saved note. Retry after publication. A failed update retains its own diagnostic until recovery. An older search can still carry the warning after a newer search has seen the updated index.

## Diagnose an unavailable search

If a storage bridge raises an exception with the exact code `SQLITE_READONLY_WORKER_SCOPE_CLOSED`, `memory_search` reports a closed storage scope. Reopen the memory store or restart the host. A second search in the same process can return the cached failure for up to one minute. This diagnostic alone does not trigger a store refresh or index rebuild.

The code belongs to the backend exception. Similar text in a provider message or a model-supplied `code` argument cannot select this diagnosis. Preserve the returned `warning` and `action` when presenting the failure. The same instructions appear in `debug`.

The default SDK identity gives Python operators recovery steps for missing SQLite support, a closed storage worker, session key migration and search timeouts for a specific agent. A host using `OPENCLAW_COMPAT_RUNTIME_IDENTITY` receives instructions for the OpenClaw runtime and Gateway. When registering a search tool directly, pass the host identity as `runtime_identity` to `create_memory_search_tool()`. Each tool renders cached failures for its own host. A search deadline allows an immediate retry.

## Close a watched index

For keyword-only workspaces, `ManagedSQLiteMemoryStore` can watch external note edits with `memory_publication="on-search"`. The default `"on-write"` policy starts no watcher.

Call `store.close()` before opening another owner. It waits for admitted writes, including a settled rename or deletion received while another publication was running. Several changes can share a single follow-up scan. Closing cancels events still waiting for the watcher’s debounce timer. A failed write can leave the previous index in place.

To confirm a specific edit, capture `versions = store.memory_watcher.capture_versions([path])` just after the edit. Before closing, call `store.wait_for_memory_watches(versions, timeout=10)` and check for a returned `status` of `"completed"`. The wait observes an existing publication. A timeout or a refused or failed job leaves the edit unconfirmed. [Shutdown tests](../tests/unit/test_managed_watch_close.py)

If SQLite rejects a full-text query expression, the SDK can retry with normalized literal terms on the same read snapshot. The retry keeps the source filter and result limit. Literal body matches contribute zero BM25 confidence. Filename hits remain eligible even if the body query fails. The SDK logs a diagnostic without the query text. Cancellation, storage errors and corruption are handled separately from expression failures.

In a filename query that combines ASCII words with Unicode substrings, repeated identical ASCII words receive one BM25 weight. If a long substring expression exceeds SQLite's depth limit, combined search can still return body matches. The next search runs normally. A direct call to `search_path_candidates` propagates any depth error left after path recovery.

## Workspace context

Send the system prompt that the SDK prepares for each turn. It selects files by session type and applies size limits. A direct chat can use `AGENTS.md` for instructions, `SOUL.md` for tone, `IDENTITY.md` for the agent's identity, `USER.md` for preferences and `MEMORY.md` for decisions. Use `memory_search` to find [daily notes](usage.md#choose-where-to-write) and other details on demand.

With `context_injection="continuation-skip"`, a full bootstrap turn can let later turns skip workspace context. If any selected file has an `unreadable_reason`, the SDK withholds the new completion marker so a later turn can retry. This applies even when the [diagnostic](usage.md#diagnose-missing-bootstrap-instructions) falls outside the prompt budget. Missing files and files excluded by the host or session policy do not block completion. Previously saved completion markers remain in effect.

## Trust after explicit recall

`HostSessionRunner` carries file trust into later writes on the same turn. If `memory_get` reads a quarantined file, or `memory_search` returns a tracked file hit with untrusted provenance, subsequent tracked writes inherit that status. A later miss cannot clear it. The next user turn starts with its own trust state. Both tools keep their usual result format.

A session hit, a wiki supplement or a result filtered out by the search limit cannot establish file provenance. Search checks both the indexed provenance of each surfaced file and the current ledger. Either can mark the turn untrusted. A direct read checks the admitted file against the host's ledger. Changing a quarantined file outside the tracked writer does not remove its quarantine.

A file with no record remains readable. If an existing record cannot be decoded or validated, the tool withholds the result and returns a fixed diagnostic. It leaves the damaged record unchanged. Repair the ledger and retry. The next explicit read checks the repaired record even if the index has not been refreshed. Ordinary single-record reads and ordinary indexing remain permissive. Use `require_valid=True` for trust decisions.

Workspace listings reject unreadable JSON and invalid text in the selected workspace. Records in other workspaces stay isolated. Strict listings also check the record format, file address and session metadata. Daily ingestion, promotion and Forget use strict listings before publication. A damaged record blocks the operation until repaired. An observed file write cannot replace a damaged record, and cleanup preserves records owned by a later writer.

Strict reads, listings and cleanup leave missing databases and tables absent. An ordinary index read can still initialize the table in a shared catalog. A genuinely untracked note keeps its existing treatment.

Combined reads and searches include the ledger lookup in their existing time budget. A late lookup cannot mark the next write. A completed primary read can still carry its classification when only a supplement times out.

For direct `HostKit` calls, bind the same `TurnTrust.write_observer(...)` to reads and writes through `kit.dispatcher(session, write_provenance=observer)`. Create a fresh trust owner for each new user turn. This protection works with either Dreaming option and when both are off.

## Project memory

Pass trusted project IDs in `active_project_keys` when you open the kit. A tagged entry in `MEMORY.md` or `USER.md` reaches the prompt only when all its keys are active. Untagged entries remain visible.

On an owner's direct turn, the kit also reads trusted, indexed project facts from `MEMORY.md` and includes source lines in the request. If the index is unavailable or the read takes more than one second, the kit omits this section. For another sender, use `sender_is_owner=False` with the runner or `allow_project_recall=False` with `kit.before_turn()`.

## Checkpoint before overflow recovery

When an admitted request is rejected by the provider for context overflow, `ProviderTurnExecutor` can request one recovery checkpoint before compaction. Supply `execute_flush` on the runner to enable this path. It can run below the normal threshold. A prediction from the local budget check still uses the ordinary token and size thresholds. The callback can see `turn.flush_request.reason == "recovery"`. Token and size triggers keep their existing reasons. The runner rechecks session ownership, the compaction cycle and the recorded flush at recovery and before dispatch. Check the current daily note before retrying a write whose acknowledgement was lost.

If you own the model loop, call `kit.prepare_flush(state, context_window_tokens=model_limit, recovery_context_token_budget=budget, ...)` once per turn after the provider rejects the request and recovery has selected compaction. Both budgets are positive token counts. The smaller limit governs the plan. Omit the recovery budget for ordinary maintenance. Pass the current session, an authority check and the visible transcript and byte count from one readable snapshot. Defer maintenance when the store is unavailable. An empty sequence means a readable empty transcript. Set `timezone` to the host zone for missing or invalid user preferences and supply `flush_timezone` for a user override.

Persist the returned state, including any preparation failure. Complete each request and persist its updated session before summarizing. Cancellation or an uncertain write requires reconciliation before proceeding. After three ordinary failures the stored cycle suppresses further attempts. Inspect `failure.exhausted` to distinguish this case from a successful write. Private, heartbeat, CLI, read-only and disabled runs stay excluded. The SDK's file writer grants no permission for provider-owned tools.

## Reminders and scheduled jobs

**Message triggers.** Pass an authenticated `IntentAudience` from `memory_remains.standing_intents` to `HostSessionRunner.run_turn()`. People who share an agent can use `intent` to list and cancel all its reminders. Only the creator's messages trigger a new reminder by default. The runner adds each eligible reminder to the current request once. A stored reminder with an unknown creator or conflicting audience fields stays out of the prompt and keeps its remaining uses. Check its origin before restoring a damaged record.

With `HostKit`, pass the same audience to `before_turn()` and `dispatcher()`. Supply `user_text` and prepend `turn.prepend_context` to the current user message.

**Reminder deadlines.** Prefer an extended ISO timestamp with an explicit offset in `expiresAt`, such as `2030-01-02T05:00:00Z`. The SDK rejects impossible calendar dates, accepts compact ISO dates and treats a timestamp without an offset as UTC.

Hosts that select `identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY` on `HostKit.open()` use OpenClaw calendar rules for new reminders. The same option on `StandingIntentStore` is named `runtime_identity`. In this mode `2030-02-30T12:00:00Z` rolls forward to March 2 at noon UTC, and `20300102T05:00:00Z` is rejected. A date alone uses UTC midnight. A date with a time but no offset uses the process time zone, including daylight saving transitions. Use four-digit years and calendar timestamps. Locale-dependent legacy formats are outside this contract.

Both modes require a future deadline, default to 90 days when omitted and retain the stored instant across restarts and changes of identity.

**Legacy tasks.** An external timer can call `kit.run_heartbeat_task()` for an unconverted `heartbeat-task:*` job.

**Session jobs.** Reserve the due slot with `FileAutomationStore.claim_session_job()` from `memory_remains.automation`. Pass the terminal text, recorded result and turn status to `resolve_automation_reply()` in `memory_remains.automation_reply`. Check `skip_delivery` before sending. Call `store.complete_session_job()` with the claim, reply and confirmed delivery outcome.

Changing a job's title or description while it runs preserves the edit and consumes the scheduled occurrence when the receipt is saved. Pausing the job or explicitly rescheduling it keeps the new schedule in effect. A concurrent edit can make completion return `False` even when the receipt was saved. Check the run history before retrying a delivery.

## Run heartbeat checks

Use the current checkout. PyPI 0.2.0 requires an external timer. Run the [local demo](../examples/heartbeat_scheduler.py) with `uv run --frozen python examples/heartbeat_scheduler.py`. It needs no API key.

Choose one scheduler per target session. Supply synchronous `check` and `notify` functions and your application loop.

```python
from memory_remains import HostKit, SessionState

kit = HostKit.open("agent-memory")
session = SessionState.new(session_key="agent:main:main", session_id="owner")
checks = kit.heartbeat_scheduler(session, reply=check, send=notify)
checks.schedule(
    "calendar", "Check for meetings in the next hour.", every="30m",
    idle_only=True, active_hours={"start": "08:00", "end": "18:00", "timezone": "Europe/Istanbul"},
)
with checks:
    run_application()
```

The worker uses [OpenClaw’s scheduling rules](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/automation/cron-jobs/how-it-works.md#how-automations-work). Each check is an `agentTurn` job in `FileAutomationStore`.

| When | What happens |
| --- | --- |
| The target conversation is busy | The worker waits for it to finish, even with `idle_only=False`. |
| Another conversation or job on the same agent is busy | With `idle_only=True` (the default), the worker retries after 30, 60, 120, 240 and then 300 seconds. A restart preserves the retry. Other agents can run. |
| A recurring check falls outside `active_hours` | The worker skips that occurrence. The start is inclusive and the end is exclusive. Omit the window to run at any hour. |
| The app missed checks during downtime | The first overdue job runs after two minutes. The worker spaces additional jobs five seconds apart. Each job runs once. |

A temporary storage error after a check triggers one retry of the receipt write. Your reply and delivery callbacks run only once for that claim. If the worker stops before it can save a receipt, the next scan or scheduler startup can release the claim once storage is available and the worker is known to have stopped. Check the run history for an error with `deliveryStatus: unknown` before sending a replacement yourself. The scheduler skips the interrupted occurrence and keeps later checks eligible. A live worker or an older claim without enough ownership information stays reserved.

`HostSessionRunner` and managed sessions report work in the same process automatically. Wrap other turns in `with kit.agent_activity(session):`. For work in another service, pass a synchronous `is_agent_busy` function to `heartbeat_scheduler()`. It must return a boolean.

- **Reply.** Read `run.turn.message` in `check(run)`. Return `"NO_REPLY"` or `None` for silence. Direct delivery preserves `HEARTBEAT_OK` as text. Repeated alerts can reach `notify(text)` each time. Choose an authorized destination, set timeouts on external calls and raise an exception if delivery fails.
- **Manage.** Use `checks.set_enabled("calendar", False)` to pause or `checks.cancel("calendar")` to remove a job. Closing the worker waits for an active callback and keeps schedules. Read outcomes with `store.list_session_job_runs(agent_id, session_key, job_id)`.
- **First setup.** For the default owner session, `checks.setup()` creates a disabled [Proactive check](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/gateway/heartbeat.md#first-setup) once. Use `checks.set_enabled("Proactive check (main)", True)` to run it every 30 minutes. An empty checklist skips the model call. A missing checklist allows it.
- **Upgrade.** The main or dedicated heartbeat session converts saved SDK heartbeat tasks on startup. Jobs created by `retire_heartbeat()` run in their assigned session. The worker leaves unrelated automations to the host.
