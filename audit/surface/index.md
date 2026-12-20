# SDK declaration index

See [scope and role definitions](./README.md) and [reviewed families](./reviews.json). The [JSON index](index.json) includes signatures, class fields and all selected import paths.

This pass resolves 891 distinct declarations. 575 are production units out of 3334 in the canonical package.

| Role | Declarations | Production units |
| --- | ---: | ---: |
| adapter | 31 | 23 |
| contract | 38 | 4 |
| extension | 26 | 20 |
| host | 103 | 91 |
| unresolved | 693 | 437 |

| Path origin | Paths |
| --- | ---: |
| guide | 6 |
| member | 391 |
| module | 307 |
| package | 274 |
| root | 36 |

Unresolved paths and extraction warnings total 0. Changed review files total 0. Absent targets total 0.

## Package root

| Export | Source | Role |
| --- | --- | --- |
| `CurationError` | [`CurationError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L161-L165) | extension [E01](./README.md#e01) |
| `EmbeddingProvider` | [`EmbeddingProvider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L7-L20) | adapter [A02](./README.md#a02) |
| `FeatureFlags` | [`FeatureFlags`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/flags.py#L6-L42) | contract [C01](./README.md#c01) |
| `FlushOutcome` | [`FlushOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L177-L185) | contract [C02](./README.md#c02) |
| `FlushRequest` | [`FlushRequest`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L188-L454) | host [H02](./README.md#h02) |
| `HeartbeatOutcome` | [`HeartbeatOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L49-L61) | contract [C02](./README.md#c02) |
| `HeartbeatRun` | [`HeartbeatRun`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L84-L259) | host [H04](./README.md#h04) |
| `HeartbeatScheduler` | [`HeartbeatScheduler`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L40-L324) | host [H04](./README.md#h04) |
| `HistoryReplayContext` | [`HistoryReplayContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_replay.py#L50-L76) | contract [C02](./README.md#c02) |
| `HostKit` | [`HostKit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L228-L1256) | host [H02](./README.md#h02) |
| `HostModelResult` | [`HostModelResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L114-L119) | contract [C02](./README.md#c02) |
| `HostSessionRunner` | [`HostSessionRunner`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L656-L1622) | host [H03](./README.md#h03) |
| `HostTurnFailure` | [`HostTurnFailure`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L105-L111) | contract [C02](./README.md#c02) |
| `HostTurnOutcome` | [`HostTurnOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L122-L141) | contract [C02](./README.md#c02) |
| `HostTurn` | [`HostTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L247-L559) | host [H03](./README.md#h03) |
| `MEMORY_CORE_WORKSPACE_LAYOUT` | [`MEMORY_CORE_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L207-L207) | contract [C01](./README.md#c01) |
| `MEMORY_REMAINS_WORKSPACE_LAYOUT` | [`MEMORY_REMAINS_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L206-L206) | contract [C01](./README.md#c01) |
| `MemoryConfig` | [`MemoryConfig`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/config.py#L25-L69) | contract [C01](./README.md#c01) |
| `MemoryToolError` | [`MemoryToolError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L46-L57) | contract [C01](./README.md#c01) |
| `MemoryToolInputError` | [`MemoryToolInputError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L60-L68) | contract [C01](./README.md#c01) |
| `Memory` | [`Memory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L83-L302) | host [H01](./README.md#h01) |
| `NewSession` | [`NewSession`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L214-L225) | contract [C02](./README.md#c02) |
| `OPENCLAW_COMPAT_LAYOUT` | [`OPENCLAW_COMPAT_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L190-L204) | contract [C01](./README.md#c01) |
| `OpenAICompatibleEmbeddingProvider` | [`OpenAICompatibleEmbeddingProvider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L6-L66) | adapter [A02](./README.md#a02) |
| `ResetTurn` | [`ResetTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L161-L211) | contract [C02](./README.md#c02) |
| `RuntimePromptInput` | [`RuntimePromptInput`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_prompt.py#L74-L107) | contract [C02](./README.md#c02) |
| `SessionState` | [`SessionState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L44-L156) | contract [C02](./README.md#c02) |
| `ToolCallRepair` | [`ToolCallRepair`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/tool_calls.py#L36-L45) | contract [C02](./README.md#c02) |
| `TurnContext` | [`TurnContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L122-L141) | contract [C02](./README.md#c02) |
| `TurnRecord` | [`TurnRecord`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L144-L158) | contract [C02](./README.md#c02) |
| `TurnState` | [`TurnState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/turn.py#L22-L101) | contract [C02](./README.md#c02) |
| `TurnUsage` | [`TurnUsage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L32-L41) | contract [C02](./README.md#c02) |
| `UnsafeMemoryPathError` | [`UnsafeMemoryPathError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_paths.py#L32-L33) | contract [C01](./README.md#c01) |
| `WorkspaceLayout` | [`WorkspaceLayout`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L90-L176) | contract [C01](./README.md#c01) |
| `WorkspaceStateMigrationRequiredError` | [`WorkspaceStateMigrationRequiredError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L191-L191) | contract [C01](./README.md#c01) |
| `__version__` | [`__version__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/__init__.py#L48-L48) | contract [C01](./README.md#c01) |

## memory_remains/__init__.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`__version__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/__init__.py#L48-L48) | binding | contract [C01](./README.md#c01) |

## memory_remains/_heartbeat_constants.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`CRON_JOB_SCRATCH_MAX_BYTES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L26-L26) | binding | unresolved |
| [`DEFAULT_HEARTBEAT_ACK_MAX_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L25-L25) | binding | unresolved |
| [`DEFAULT_HEARTBEAT_EVERY`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L24-L24) | binding | unresolved |
| [`HEARTBEAT_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L12-L12) | binding | unresolved |
| [`HEARTBEAT_RESPONSE_TOOL_FALLBACK_INSTRUCTIONS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L14-L14) | binding | unresolved |
| [`HEARTBEAT_RESPONSE_TOOL_INSTRUCTIONS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L13-L13) | binding | unresolved |
| [`HEARTBEAT_RESPONSE_TOOL_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L15-L15) | binding | unresolved |
| [`HEARTBEAT_SKIP_EMPTY_SCRATCH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L80-L80) | binding | unresolved |
| [`HEARTBEAT_SKIP_NO_PENDING_EVENT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L27-L27) | binding | unresolved |
| [`HEARTBEAT_TOKEN`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L8-L8) | binding | unresolved |
| [`LEGACY_HEARTBEAT_FILENAME`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L37-L37) | binding | unresolved |
| [`SILENT_REPLY_TOKEN`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_heartbeat_constants.py#L9-L9) | binding | unresolved |

## memory_remains/_memory_flush_constants.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_AGENT_COMPACTION_RESERVE_TOKENS_FLOOR`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L11-L11) | binding | unresolved |
| [`DEFAULT_MEMORY_FLUSH_FORCE_TRANSCRIPT_BYTES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L10-L10) | binding | unresolved |
| [`DEFAULT_MEMORY_FLUSH_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L24-L24) | binding | unresolved |
| [`DEFAULT_MEMORY_FLUSH_SOFT_TOKENS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L9-L9) | binding | unresolved |
| [`DEFAULT_MEMORY_FLUSH_SYSTEM_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L25-L25) | binding | unresolved |
| [`MAX_COMPACTION_RESERVE_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L12-L12) | binding | unresolved |
| [`MAX_FLUSH_ERROR_LENGTH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L14-L14) | binding | unresolved |
| [`MAX_FLUSH_FAILURES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L13-L13) | binding | unresolved |
| [`MEMORY_FLUSH_APPEND_ONLY_HINT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L17-L17) | binding | unresolved |
| [`MEMORY_FLUSH_READ_ONLY_HINT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L18-L18) | binding | unresolved |
| [`MEMORY_FLUSH_REQUIRED_HINTS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L19-L23) | binding | unresolved |
| [`MEMORY_FLUSH_TARGET_HINT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L16-L16) | binding | unresolved |
| [`SESSION_TOTAL_TOKENS_VERSION`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L15-L15) | binding | unresolved |
| [`SILENT_REPLY_TOKEN`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_memory_flush_constants.py#L8-L8) | binding | unresolved |

## memory_remains/_transcript_repair_constants.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_MISSING_TOOL_RESULT_TEXT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_transcript_repair_constants.py#L9-L13) | binding | unresolved |
| [`SYNTHETIC_MISSING_TOOL_RESULT_DETAIL_KEY`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/_transcript_repair_constants.py#L8-L8) | binding | unresolved |

## memory_remains/adapters/langgraph.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`has_tool_calls`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L72-L78) | function | adapter [A01](./README.md#a01) |
| [`repair_tool_calls`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L117-L152) | function | adapter [A01](./README.md#a01) |
| [`tool_messages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L81-L114) | function | adapter [A01](./README.md#a01) |
| [`transcript_rows`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L38-L54) | function | adapter [A01](./README.md#a01) |
| [`turn_usage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L57-L69) | function | adapter [A01](./README.md#a01) |

## memory_remains/attempt_preflight.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`AttemptPromptPreflightAttempt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L108-L119) | class | unresolved |
| [`AttemptPromptPreflightState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L89-L97) | class | unresolved |
| [`CompactionSessionReplay`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L163-L193) | class | unresolved |
| [`CompactionSessionReplay.estimate_server_compaction_tokens_after`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L183-L193) | method | unresolved |
| [`CompactionSessionReplay.preserve_window`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L171-L181) | method | unresolved |
| [`ContextEngineInfo`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L100-L105) | class | unresolved |
| [`DEFAULT_CONTEXT_TOKENS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L33-L33) | binding | unresolved |
| [`MidTurnPrecheckOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L394-L399) | class | unresolved |
| [`PreflightRecovery`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L47-L74) | class | unresolved |
| [`PreflightRecovery.to_dict`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L63-L74) | method | unresolved |
| [`handle_attempt_mid_turn_precheck`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L402-L495) | function | unresolved |
| [`prepare_attempt_prompt_preflight`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L235-L388) | function | unresolved |
| [`resolve_attempt_compaction_replay_enabled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L137-L160) | function | unresolved |
| [`resolve_attempt_stream_auth_profile_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L122-L131) | function | unresolved |
| [`resolve_compaction_session_replay`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/attempt_preflight.py#L196-L229) | function | unresolved |

## memory_remains/automation.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`AutomationJob`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L112-L228) | class | unresolved |
| [`AutomationJob.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L183-L228) | method | unresolved |
| [`AutomationJob.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L144-L181) | method | unresolved |
| [`AutomationStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L501-L531) | class | unresolved |
| [`AutomationStore.list_jobs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L519-L519) | method | unresolved |
| [`AutomationStore.save_jobs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L521-L531) | method | unresolved |
| [`FileAutomationStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L546-L1233) | class | unresolved |
| [`FileAutomationStore.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L569-L581) | constructor | unresolved |
| [`FileAutomationStore.claim_heartbeat_task`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L902-L904) | method | unresolved |
| [`FileAutomationStore.claim_session_job`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L906-L922) | method | unresolved |
| [`FileAutomationStore.complete_claimed_job`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L1011-L1013) | method | unresolved |
| [`FileAutomationStore.complete_session_job`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L977-L1009) | method | unresolved |
| [`FileAutomationStore.delete_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L773-L800) | method | unresolved |
| [`FileAutomationStore.delete_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L843-L862) | method | unresolved |
| [`FileAutomationStore.enroll_heartbeat_monitor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L640-L660) | method | unresolved |
| [`FileAutomationStore.ensure_heartbeat_monitor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L662-L688) | method | unresolved |
| [`FileAutomationStore.heartbeat_ownership_enabled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L631-L638) | method | unresolved |
| [`FileAutomationStore.list_jobs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L894-L896) | method | unresolved |
| [`FileAutomationStore.list_session_job_runs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L1015-L1025) | method | unresolved |
| [`FileAutomationStore.maintain_job_history`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L1027-L1046) | method | unresolved |
| [`FileAutomationStore.read_heartbeat_monitor_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L715-L720) | method | unresolved |
| [`FileAutomationStore.read_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L748-L752) | method | unresolved |
| [`FileAutomationStore.read_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L802-L807) | method | unresolved |
| [`FileAutomationStore.remove_heartbeat_monitor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L722-L746) | method | unresolved |
| [`FileAutomationStore.save_jobs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L1148-L1233) | method | unresolved |
| [`FileAutomationStore.skipped_job_rows`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L898-L900) | method | unresolved |
| [`FileAutomationStore.write_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L754-L771) | method | unresolved |
| [`FileAutomationStore.write_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L809-L841) | method | unresolved |
| [`SkippedAutomationJobRow`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L534-L543) | class | unresolved |
| [`SkippedAutomationJobRow.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L542-L543) | method | unresolved |
| [`admission_time_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L351-L359) | function | unresolved |
| [`assert_automation_jobs_can_persist`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L286-L296) | function | unresolved |
| [`compute_job_next_run_at_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L318-L348) | function | unresolved |
| [`due_automation_jobs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L414-L422) | function | unresolved |
| [`error_backoff_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L440-L443) | function | unresolved |
| [`has_running_job`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L369-L385) | function | unresolved |
| [`heartbeat_scheduled_tasks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L425-L437) | function | unresolved |
| [`heartbeat_task_declaration_key`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L398-L411) | function | unresolved |
| [`is_heartbeat_task_job`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L388-L395) | function | unresolved |
| [`is_job_due`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L362-L366) | function | unresolved |
| [`record_automation_job_run`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation.py#L446-L491) | function | unresolved |

## memory_remains/automation_reply.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`resolve_automation_reply`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/automation_reply.py#L44-L73) | function | unresolved |

## memory_remains/bootstrap/_bootstrap_constants.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`AGENTS_POLICY_DIGEST_MAX_LINE_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L18-L18) | binding | unresolved |
| [`AGENTS_POLICY_DIGEST_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L15-L15) | binding | unresolved |
| [`AGENTS_POLICY_HEAD_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L16-L16) | binding | unresolved |
| [`AGENTS_POLICY_TAIL_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L17-L17) | binding | unresolved |
| [`BOOTSTRAP_HEAD_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L12-L12) | binding | unresolved |
| [`BOOTSTRAP_TAIL_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L13-L13) | binding | unresolved |
| [`DEFAULT_BOOTSTRAP_MAX_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L8-L8) | binding | unresolved |
| [`DEFAULT_BOOTSTRAP_NEAR_LIMIT_RATIO`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L19-L19) | binding | unresolved |
| [`DEFAULT_BOOTSTRAP_PROMPT_WARNING_MAX_FILES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L20-L20) | binding | unresolved |
| [`DEFAULT_BOOTSTRAP_PROMPT_WARNING_SIGNATURE_HISTORY_MAX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L21-L21) | binding | unresolved |
| [`DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L9-L9) | binding | unresolved |
| [`MIN_BOOTSTRAP_FILE_BUDGET_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L11-L11) | binding | unresolved |
| [`MIN_BOOTSTRAP_TRIMMED_CONTENT_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L14-L14) | binding | unresolved |
| [`USER_BOOTSTRAP_MAX_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/_bootstrap_constants.py#L10-L10) | binding | unresolved |

## memory_remains/bootstrap/budget.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`BootstrapAnalyzedFile`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L488-L496) | class | unresolved |
| [`BootstrapAnalyzedFile.to_openclaw_report`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L494-L496) | method | unresolved |
| [`BootstrapBudgetAnalysis`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L509-L532) | class | unresolved |
| [`BootstrapBudgetAnalysis.to_openclaw_report`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L523-L532) | method | unresolved |
| [`BootstrapContextFilesResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L376-L379) | class | unresolved |
| [`BootstrapInjectionStat`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L470-L485) | class | unresolved |
| [`BootstrapInjectionStat.to_openclaw_report`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L479-L485) | method | unresolved |
| [`BootstrapPromptWarning`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L535-L540) | class | unresolved |
| [`ContextFile`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L90-L96) | class | unresolved |
| [`TrimBootstrapResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L99-L104) | class | unresolved |
| [`analyze_bootstrap_budget`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L602-L663) | function | unresolved |
| [`build_bootstrap_context_files`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L396-L464) | function | unresolved |
| [`build_bootstrap_injection_stats`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L548-L586) | function | unresolved |
| [`build_bootstrap_prompt_warning`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L739-L761) | function | unresolved |
| [`build_bootstrap_prompt_warning_notice`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L764-L768) | function | unresolved |
| [`clamp_to_budget`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L351-L359) | function | unresolved |
| [`format_bootstrap_truncation_warning_lines`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L703-L720) | function | unresolved |
| [`resolve_bootstrap_char_limit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L362-L373) | function | unresolved |
| [`trim_bootstrap_content`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/budget.py#L271-L348) | function | unresolved |

## memory_remains/bootstrap/classification.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`UnsupportedBootstrapMemoryRuntimeError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/classification.py#L24-L25) | class | unresolved |
| [`classify_workspace_memory_paths`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/classification.py#L65-L102) | function | unresolved |

## memory_remains/bootstrap/context.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`WorkspaceContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/context.py#L74-L123) | class | unresolved |
| [`WorkspaceContext.prompt_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/context.py#L111-L123) | method | unresolved |
| [`build_workspace_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/context.py#L134-L305) | function | unresolved |

## memory_remains/bootstrap/files.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`BootstrapFileRead`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L149-L155) | class | unresolved |
| [`ContextInjectionDecision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L490-L494) | class | unresolved |
| [`MAX_WORKSPACE_BOOTSTRAP_FILE_BYTES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L28-L28) | binding | unresolved |
| [`WorkspaceBootstrapFile`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L51-L71) | class | unresolved |
| [`WorkspaceBootstrapFile.with_origin`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L68-L71) | method | unresolved |
| [`apply_context_mode_filter`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L374-L385) | function | unresolved |
| [`filter_bootstrap_files`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L420-L461) | function | unresolved |
| [`filter_bootstrap_files_for_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L321-L347) | function | unresolved |
| [`filter_completed_bootstrap_file`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L350-L371) | function | unresolved |
| [`filter_root_memory_bootstrap_files`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L295-L318) | function | unresolved |
| [`load_workspace_bootstrap_files`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L245-L284) | function | unresolved |
| [`read_workspace_bootstrap_file`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L164-L228) | function | unresolved |
| [`resolve_bootstrap_mode`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L469-L487) | function | unresolved |
| [`resolve_context_injection`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/files.py#L497-L528) | function | unresolved |

## memory_remains/bootstrap/layout.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L208-L208) | binding | contract [C01](./README.md#c01) |
| [`EXTENDED_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L210-L263) | binding | extension [E02](./README.md#e02) |
| [`GENERATED_WORKSPACE_BOOTSTRAP_FILENAMES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L60-L65) | binding | unresolved |
| [`MEMORY_CORE_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L207-L207) | binding | contract [C01](./README.md#c01) |
| [`MEMORY_REMAINS_WORKSPACE_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L206-L206) | binding | contract [C01](./README.md#c01) |
| [`OPENCLAW_COMPAT_LAYOUT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L190-L204) | binding | contract [C01](./README.md#c01) |
| [`PROACTIVE_PREFERENCES_FILENAME`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L49-L49) | binding | extension [E02](./README.md#e02) |
| [`WORKSPACE_BOOTSTRAP_FILENAMES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L52-L59) | binding | unresolved |
| [`WorkspaceLayout`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L90-L176) | class | contract [C01](./README.md#c01) |
| [`WorkspaceLayout.can_read`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L166-L172) | method | unresolved |
| [`WorkspaceLayout.can_write`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L174-L176) | method | unresolved |
| [`WorkspaceLayout.is_expected_absent`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L162-L164) | method | unresolved |
| [`WorkspaceLayout.render_priority`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L150-L155) | method | unresolved |
| [`WorkspaceLayout.seed_order`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L157-L160) | method | unresolved |

## memory_remains/bootstrap/lifecycle.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`LegacyWorkspaceStateMigration`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L668-L680) | class | unresolved |
| [`WorkspaceBootstrapSeedConflictError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L97-L98) | class | unresolved |
| [`WorkspaceInitResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L75-L94) | class | unresolved |
| [`WorkspaceSetupState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L49-L72) | class | unresolved |
| [`WorkspaceSetupState.has_marker`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L57-L59) | method | unresolved |
| [`WorkspaceSetupState.setup_completed`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L61-L64) | method | unresolved |
| [`WorkspaceSetupState.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L66-L72) | method | unresolved |
| [`WorkspaceStateMigrationError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L664-L665) | class | unresolved |
| [`WorkspaceStateMigrationRequiredError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L191-L191) | binding | contract [C01](./README.md#c01) |
| [`assert_no_unmigrated_workspace_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L194-L209) | function | unresolved |
| [`bootstrap_status`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L344-L350) | function | unresolved |
| [`has_workspace_user_content_evidence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L381-L396) | function | unresolved |
| [`initialize_agent_workspace`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L480-L658) | function | unresolved |
| [`is_workspace_setup_completed`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L331-L333) | function | unresolved |
| [`migrate_legacy_workspace_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L752-L818) | function | unresolved |
| [`read_stored_workspace_setup_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L263-L270) | function | unresolved |
| [`read_workspace_setup_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L318-L328) | function | unresolved |
| [`strip_template_front_matter`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L101-L108) | function | unresolved |
| [`workspace_profile_looks_configured`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/lifecycle.py#L410-L431) | function | unresolved |

## memory_remains/bootstrap/render.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`build_bootstrap_prompt_section_lines`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L248-L263) | function | unresolved |
| [`render_bootstrap_prompt_sections`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L266-L280) | function | unresolved |
| [`render_project_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L172-L178) | function | unresolved |
| [`render_workspace_files_injected`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L188-L189) | function | unresolved |
| [`render_workspace_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L192-L207) | function | unresolved |
| [`sort_context_files`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/render.py#L92-L117) | function | unresolved |

## memory_remains/bootstrap/startup.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`BARE_SESSION_RESET_PROMPT_BASE`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L290-L298) | binding | unresolved |
| [`BareSessionResetPromptState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L355-L361) | class | unresolved |
| [`build_bare_session_reset_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L332-L352) | function | unresolved |
| [`build_startup_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L226-L284) | function | unresolved |
| [`format_session_reset_transcript_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L400-L404) | function | unresolved |
| [`resolve_bare_session_reset_prompt_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L364-L397) | function | unresolved |
| [`should_apply_startup_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/startup.py#L83-L91) | function | unresolved |

## memory_remains/bootstrap/tools_md.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ToolsMdMigrationFinding`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L362-L383) | class | unresolved |
| [`ToolsMdMigrationFinding.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L374-L383) | method | unresolved |
| [`ToolsMdMigrationResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L323-L334) | class | unresolved |
| [`merge_tools_md_into_agents_md`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L144-L157) | function | unresolved |
| [`migrate_tools_md`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L454-L512) | function | unresolved |
| [`should_merge_tools_md`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L59-L65) | function | unresolved |
| [`tools_md_migration_findings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/tools_md.py#L401-L451) | function | unresolved |

## memory_remains/cache_ttl.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`CacheTtlContextTransform`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L266-L322) | class | unresolved |
| [`CacheTtlContextTransform.__call__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L297-L314) | method | unresolved |
| [`CacheTtlContextTransform.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L276-L295) | constructor | unresolved |
| [`CacheTtlContextTransform.record_cache_touch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L319-L322) | method | unresolved |
| [`CacheTtlProviderHook`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L22-L22) | binding | unresolved |
| [`append_attempt_cache_ttl_if_needed`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L195-L241) | function | unresolved |
| [`install_cache_ttl_context_transform`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L325-L369) | function | unresolved |
| [`is_anthropic_family_cache_ttl_eligible`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L60-L68) | function | unresolved |
| [`is_anthropic_model_ref`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L41-L42) | function | unresolved |
| [`is_cache_ttl_eligible_provider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L78-L116) | function | unresolved |
| [`is_google_prompt_cache_eligible`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L71-L75) | function | unresolved |
| [`read_last_cache_ttl_timestamp`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L132-L162) | function | unresolved |
| [`resolve_attempt_cache_ttl_settings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L244-L263) | function | unresolved |
| [`should_append_attempt_cache_ttl`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/cache_ttl.py#L177-L192) | function | unresolved |

## memory_remains/client.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`Memory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L83-L302) | class | host [H01](./README.md#h01) |
| [`Memory.__enter__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L159-L160) | method | host [H01](./README.md#h01) |
| [`Memory.__exit__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L162-L163) | method | host [H01](./README.md#h01) |
| [`Memory.close`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L154-L157) | method | host [H01](./README.md#h01) |
| [`Memory.curator`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L230-L283) | method | extension [E01](./README.md#e01) |
| [`Memory.from_workspace`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L92-L141) | method | host [H01](./README.md#h01) |
| [`Memory.get`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L214-L228) | method | unresolved |
| [`Memory.search`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L165-L212) | method | unresolved |

## memory_remains/config.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryConfig`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/config.py#L25-L69) | class | contract [C01](./README.md#c01) |
| [`MemoryConfig.effective_flags`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/config.py#L54-L61) | method | contract [C01](./README.md#c01) |
| [`MemoryConfig.resolved_store_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/config.py#L63-L69) | method | contract [C01](./README.md#c01) |

## memory_remains/consolidation/artifact_provenance.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryArtifactProvenance`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L26-L34) | class | unresolved |
| [`MemoryArtifactProvenanceStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L70-L286) | class | unresolved |
| [`MemoryArtifactProvenanceStore.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L73-L77) | constructor | unresolved |
| [`MemoryArtifactProvenanceStore.clear`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L225-L250) | method | unresolved |
| [`MemoryArtifactProvenanceStore.list`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L265-L286) | method | unresolved |
| [`MemoryArtifactProvenanceStore.read`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L252-L263) | method | unresolved |
| [`MemoryArtifactProvenanceStore.record_write`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifact_provenance.py#L131-L223) | method | unresolved |

## memory_remains/consolidation/artifacts.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`append_consolidation_skipped_summary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifacts.py#L229-L238) | function | unresolved |
| [`append_consolidation_summary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifacts.py#L204-L226) | function | unresolved |
| [`read_memory_preimages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifacts.py#L37-L43) | function | unresolved |
| [`read_recent_dream_diary_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifacts.py#L141-L149) | function | unresolved |
| [`store_memory_preimage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/artifacts.py#L46-L87) | function | unresolved |

## memory_remains/consolidation/audit.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ShortTermAuditIssue`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L24-L31) | class | unresolved |
| [`ShortTermAuditSummary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L34-L59) | class | unresolved |
| [`ShortTermAuditSummary.as_dict`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L51-L59) | method | unresolved |
| [`ShortTermRepairResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L62-L82) | class | unresolved |
| [`ShortTermRepairResult.as_dict`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L73-L82) | method | unresolved |
| [`audit_short_term_promotion_artifacts`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L85-L164) | function | unresolved |
| [`repair_short_term_promotion_artifacts`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/audit.py#L167-L206) | function | unresolved |

## memory_remains/consolidation/concepts.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MAX_CONCEPT_TAGS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/concepts.py#L14-L14) | binding | unresolved |
| [`derive_concept_tags`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/concepts.py#L279-L299) | function | unresolved |

## memory_remains/consolidation/daily_ingestion.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`build_daily_ingestion_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/daily_ingestion.py#L366-L395) | function | unresolved |
| [`ingest_daily_memory_signals`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/daily_ingestion.py#L585-L629) | function | unresolved |
| [`normalize_memory_day`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/daily_ingestion.py#L98-L103) | function | unresolved |
| [`seed_historical_daily_memory_signals`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/daily_ingestion.py#L647-L727) | function | unresolved |

## memory_remains/consolidation/dream_narrative.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`append_narrative_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dream_narrative.py#L72-L105) | function | unresolved |

## memory_remains/consolidation/dreaming.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DREAMING_PHASES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dreaming.py#L75-L75) | binding | unresolved |
| [`DREAMS_FILE_NAME`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dreaming.py#L76-L76) | binding | unresolved |
| [`DreamingIngestion`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dreaming.py#L108-L126) | class | unresolved |
| [`DreamingSweepResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dreaming.py#L129-L145) | class | unresolved |
| [`run_dreaming_sweep`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/dreaming.py#L223-L401) | function | unresolved |

## memory_remains/consolidation/file_lock.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`FileLockError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L27-L34) | class | unresolved |
| [`FileLockError.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L32-L34) | constructor | unresolved |
| [`FileLockOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L45-L54) | class | unresolved |
| [`FileLockStaleError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L41-L42) | class | unresolved |
| [`FileLockTimeoutError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L37-L38) | class | unresolved |
| [`resolve_memory_promotion_lock_target`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L291-L300) | function | unresolved |
| [`with_file_lock`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/file_lock.py#L224-L288) | function | unresolved |

## memory_remains/consolidation/forget.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryForgetReport`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L225-L254) | class | unresolved |
| [`MemoryForgetReport.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L241-L254) | method | unresolved |
| [`MemorySessionTarget`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L119-L132) | class | unresolved |
| [`SessionArchive`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L110-L116) | class | unresolved |
| [`SessionInstance`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L95-L107) | class | unresolved |
| [`forget_memory_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L652-L714) | function | unresolved |
| [`resolve_memory_session_targets`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/forget.py#L139-L219) | function | unresolved |

## memory_remains/consolidation/host_events.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`build_recall_recorded_event`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/host_events.py#L128-L145) | function | unresolved |
| [`build_recall_skipped_event`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/host_events.py#L148-L167) | function | unresolved |

## memory_remains/consolidation/light_phase.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`LightDreamingOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/light_phase.py#L37-L52) | class | unresolved |

## memory_remains/consolidation/llm_consolidation.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`CONSOLIDATION_SYSTEM_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L63-L74) | binding | unresolved |
| [`ConsolidationModel`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L96-L96) | binding | unresolved |
| [`ConsolidationRequest`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L80-L87) | class | unresolved |
| [`DeepConsolidation`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L718-L736) | class | unresolved |
| [`DeepConsolidation.active`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L730-L732) | method | unresolved |
| [`DeepConsolidation.log`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L734-L736) | method | unresolved |
| [`LlmConsolidationOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L610-L618) | class | unresolved |
| [`LlmConsolidationOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L621-L628) | class | unresolved |
| [`MemoryConsolidationPlan`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L110-L112) | class | unresolved |
| [`MemoryConsolidationResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L115-L121) | class | unresolved |
| [`apply_memory_consolidation_plan`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L421-L512) | function | unresolved |
| [`consolidate_memory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L518-L604) | function | unresolved |
| [`run_llm_consolidation`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/llm_consolidation.py#L631-L689) | function | unresolved |

## memory_remains/consolidation/managed_dreaming.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DreamingWorkspace`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/managed_dreaming.py#L38-L46) | class | unresolved |
| [`ManagedDreamingOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/managed_dreaming.py#L49-L61) | class | unresolved |
| [`run_managed_dreaming_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/managed_dreaming.py#L135-L239) | function | unresolved |

## memory_remains/consolidation/markers.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MEMORY_CORE_PROMOTION_MARKER_PREFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/markers.py#L32-L32) | binding | unresolved |
| [`MEMORY_REMAINS_PROMOTION_MARKER_PREFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/markers.py#L31-L31) | binding | unresolved |
| [`OPENCLAW_PROMOTION_MARKER_PREFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/markers.py#L33-L33) | binding | unresolved |
| [`extract_promotion_markers`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/markers.py#L65-L82) | function | unresolved |
| [`format_promotion_marker`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/markers.py#L53-L57) | function | unresolved |

## memory_remains/consolidation/origins.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`IndexRevisionFence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L464-L546) | class | unresolved |
| [`IndexRevisionFence.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L482-L484) | constructor | unresolved |
| [`IndexRevisionFence.assert_unchanged`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L505-L509) | method | unresolved |
| [`IndexRevisionFence.assert_unchanged_in`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L511-L517) | method | unresolved |
| [`IndexRevisionFence.bump`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L540-L541) | method | unresolved |
| [`IndexRevisionFence.bump_in`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L543-L546) | method | unresolved |
| [`IndexRevisionFence.database_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L491-L493) | method | unresolved |
| [`IndexRevisionFence.ledger`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L486-L489) | method | unresolved |
| [`IndexRevisionFence.publication_guard`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L519-L538) | method | unresolved |
| [`IndexRevisionFence.read`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L501-L503) | method | unresolved |
| [`IndexRevisionFence.same_database`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L495-L499) | method | unresolved |
| [`MemoryEntryOrigin`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L68-L77) | class | unresolved |
| [`MemoryEntryOriginLedger`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L104-L461) | class | unresolved |
| [`MemoryEntryOriginLedger.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L107-L114) | constructor | unresolved |
| [`MemoryEntryOriginLedger.assert_index_revision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L422-L428) | method | unresolved |
| [`MemoryEntryOriginLedger.bump_index_revision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L415-L420) | method | unresolved |
| [`MemoryEntryOriginLedger.database_path`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L118-L119) | method | unresolved |
| [`MemoryEntryOriginLedger.delete`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L239-L272) | method | unresolved |
| [`MemoryEntryOriginLedger.guard_session_publication`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L276-L290) | method | unresolved |
| [`MemoryEntryOriginLedger.index_revision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L404-L413) | method | unresolved |
| [`MemoryEntryOriginLedger.indexed_promotion_keys`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L436-L461) | method | unresolved |
| [`MemoryEntryOriginLedger.list`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L143-L161) | method | unresolved |
| [`MemoryEntryOriginLedger.list_session_tombstones`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L292-L313) | method | unresolved |
| [`MemoryEntryOriginLedger.record`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L187-L237) | method | unresolved |
| [`MemoryEntryOriginLedger.record_session_tombstones`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L315-L353) | method | unresolved |
| [`MemoryEntryOriginLedger.record_session_tombstones_if_lineage_current`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L355-L402) | method | unresolved |
| [`MemoryEntryOriginLedger.revision_fence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L430-L432) | method | unresolved |
| [`MemoryIndexRevisionConflictError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L54-L55) | class | unresolved |
| [`MemorySessionTombstone`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L58-L65) | class | unresolved |
| [`prune_memory_entry_origins`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L611-L644) | function | unresolved |
| [`reserve_memory_entry_origins`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/origins.py#L556-L608) | function | unresolved |

## memory_remains/consolidation/policy.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_DEEP_DREAMING_ENABLED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L16-L16) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_LIMIT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L17-L17) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_MAX_AGE_DAYS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L23-L23) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_MAX_PROMOTED_SNIPPET_TOKENS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L24-L24) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_MIN_RECALL_COUNT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L20-L20) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_MIN_SCORE`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L18-L18) | binding | unresolved |
| [`DEFAULT_DEEP_DREAMING_MIN_UNIQUE_QUERIES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L21-L21) | binding | unresolved |
| [`DEFAULT_RECENCY_HALF_LIFE_DAYS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L22-L22) | binding | unresolved |
| [`DeepDreamingPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L30-L55) | class | unresolved |
| [`DeepDreamingPolicy.as_dict`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L44-L55) | method | unresolved |
| [`resolve_deep_dreaming_policy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/policy.py#L58-L104) | function | unresolved |

## memory_remains/consolidation/promotion.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryPromotionRun`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L279-L315) | class | unresolved |
| [`PROMOTION_COMPONENT_WEIGHTS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L122-L129) | binding | unresolved |
| [`PromotionCandidate`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L141-L234) | class | unresolved |
| [`PromotionCandidate.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L207-L234) | method | unresolved |
| [`PromotionCandidate.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L169-L205) | method | unresolved |
| [`PromotionEvaluation`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L237-L265) | class | unresolved |
| [`PromotionRejection`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L1253-L1262) | class | unresolved |
| [`PromotionWriteOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L268-L276) | class | unresolved |
| [`ReindexableStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L133-L138) | class | unresolved |
| [`ReindexableStore.count_chunks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L138-L138) | method | unresolved |
| [`ReindexableStore.reindex`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L136-L136) | method | unresolved |
| [`build_promotion_applied_event`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L1265-L1312) | function | unresolved |
| [`evaluate_short_term_promotion_candidates`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L845-L948) | function | unresolved |
| [`format_memory_dreaming_day`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L951-L963) | function | unresolved |
| [`is_promotion_origin_blocked`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L548-L550) | function | unresolved |
| [`rank_short_term_promotion_candidates`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L792-L842) | function | unresolved |
| [`run_short_term_promotion`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/promotion.py#L318-L511) | function | unresolved |

## memory_remains/consolidation/recall.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`is_contaminated_dreaming_snippet`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L613-L651) | function | unresolved |
| [`record_short_term_phase_signals`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L554-L588) | function | unresolved |
| [`record_short_term_recalls`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L221-L490) | function | unresolved |
| [`undecorate_search_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L591-L610) | function | unresolved |

## memory_remains/consolidation/rem_phase.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`RemDreamingOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/rem_phase.py#L27-L41) | class | unresolved |

## memory_remains/consolidation/session_ingestion.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`SessionAdmissionPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L75-L81) | class | unresolved |
| [`SessionCorpusEntry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L55-L72) | class | unresolved |
| [`SessionIngestionSource`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L84-L94) | class | unresolved |
| [`append_session_corpus_lines`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L621-L645) | function | unresolved |
| [`collect_session_ingestion_batches`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L664-L785) | function | unresolved |
| [`ingest_session_transcript_signals`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L788-L839) | function | unresolved |
| [`read_session_ingestion_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L581-L586) | function | unresolved |
| [`resolve_admission_policy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L255-L271) | function | unresolved |
| [`scan_session_ingestion_source`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L375-L505) | function | unresolved |
| [`session_exclusion_reason`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L277-L310) | function | unresolved |
| [`write_session_ingestion_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_ingestion.py#L589-L590) | function | unresolved |

## memory_remains/consolidation/session_repair.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`audit_dreaming_artifacts`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_repair.py#L30-L61) | function | unresolved |
| [`repair_dreaming_artifacts`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/session_repair.py#L64-L95) | function | unresolved |

## memory_remains/consolidation/store.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryWorkspaceLockHeldError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L172-L180) | class | unresolved |
| [`MemoryWorkspaceLockHeldError.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L177-L180) | constructor | unresolved |
| [`SHORT_TERM_LOCK_RELATIVE_PATH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L45-L45) | binding | unresolved |
| [`SHORT_TERM_LOCK_STALE_MS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L50-L50) | binding | unresolved |
| [`SHORT_TERM_PHASE_SIGNAL_RELATIVE_PATH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L44-L44) | binding | unresolved |
| [`SHORT_TERM_RECALL_MAX_ENTRIES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L52-L52) | binding | unresolved |
| [`SHORT_TERM_RECALL_MAX_SNIPPET_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L53-L53) | binding | unresolved |
| [`SHORT_TERM_STORE_RELATIVE_PATH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L43-L43) | binding | unresolved |
| [`ShortTermLockResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L57-L69) | class | unresolved |
| [`acquire_short_term_promotion_lock`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L94-L98) | function | unresolved |
| [`memory_workspace_lock`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/store.py#L206-L234) | function | unresolved |

## memory_remains/curation.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`CurationError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L161-L165) | class | extension [E01](./README.md#e01) |
| [`MemoryCurator`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L785-L1228) | class | extension [E01](./README.md#e01) |
| [`MemoryCurator.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L796-L827) | constructor | extension [E01](./README.md#e01) |
| [`MemoryCurator.add_memory_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L977-L985) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.append_daily_note`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1045-L1063) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.available_operations`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L831-L835) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.dispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L861-L904) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.remove_memory_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1002-L1011) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.replace_memory_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L987-L1000) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.set_proactive_preferences`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1031-L1043) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.today`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1065-L1068) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.tool_definitions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L837-L859) | method | extension [E01](./README.md#e01) |
| [`MemoryCurator.upsert_user_directive`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1015-L1029) | method | extension [E01](./README.md#e01) |

## memory_remains/current_time.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_TIME_FORMAT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L33-L33) | binding | unresolved |
| [`TimeFormat`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L30-L30) | binding | unresolved |
| [`append_cron_style_current_time_line`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L239-L268) | function | unresolved |
| [`format_current_time_line`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L194-L205) | function | unresolved |
| [`format_user_time`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L177-L191) | function | unresolved |
| [`resolve_cron_style_now`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L208-L227) | function | unresolved |
| [`resolve_date_timestamp_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L108-L113) | function | unresolved |
| [`resolve_time_format`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L36-L45) | function | unresolved |
| [`resolve_user_timezone`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L64-L83) | function | unresolved |
| [`utc_and_local_instants`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/current_time.py#L116-L127) | function | unresolved |

## memory_remains/embeddings/base.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`EmbeddingProvider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L7-L20) | class | adapter [A02](./README.md#a02) |
| [`EmbeddingProvider.embed_documents`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L19-L20) | method | adapter [A02](./README.md#a02) |
| [`EmbeddingProvider.embed_query`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L16-L17) | method | adapter [A02](./README.md#a02) |
| [`FakeEmbeddingProvider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L23-L39) | class | adapter [A02](./README.md#a02) |
| [`FakeEmbeddingProvider.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L27-L28) | constructor | adapter [A02](./README.md#a02) |
| [`FakeEmbeddingProvider.embed_documents`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L38-L39) | method | adapter [A02](./README.md#a02) |
| [`FakeEmbeddingProvider.embed_query`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L35-L36) | method | adapter [A02](./README.md#a02) |

## memory_remains/embeddings/openai_compatible.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`OpenAICompatibleEmbeddingProvider`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L6-L66) | class | adapter [A02](./README.md#a02) |
| [`OpenAICompatibleEmbeddingProvider.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L11-L30) | constructor | adapter [A02](./README.md#a02) |
| [`OpenAICompatibleEmbeddingProvider.cache_key_data`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L32-L39) | method | adapter [A02](./README.md#a02) |
| [`OpenAICompatibleEmbeddingProvider.embed_documents`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L65-L66) | method | adapter [A02](./README.md#a02) |
| [`OpenAICompatibleEmbeddingProvider.embed_query`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/openai_compatible.py#L62-L63) | method | adapter [A02](./README.md#a02) |

## memory_remains/flags.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`FeatureFlags`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/flags.py#L6-L42) | class | contract [C01](./README.md#c01) |

## memory_remains/heartbeat.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HEARTBEAT_TRANSCRIPT_PROMPT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L89-L89) | binding | unresolved |
| [`HeartbeatPreflight`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L797-L810) | class | unresolved |
| [`HeartbeatReplyDecision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L637-L656) | class | unresolved |
| [`HeartbeatReplyDecision.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L653-L656) | method | unresolved |
| [`HeartbeatScheduledTask`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L756-L763) | class | unresolved |
| [`HeartbeatStripResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L276-L286) | class | unresolved |
| [`HeartbeatTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L905-L924) | class | unresolved |
| [`build_heartbeat_run_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L864-L896) | function | unresolved |
| [`decide_automation_heartbeat_reply`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L659-L689) | function | unresolved |
| [`decide_heartbeat_reply`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L692-L733) | function | unresolved |
| [`is_heartbeat_acknowledgement_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L597-L603) | function | unresolved |
| [`is_heartbeat_content_effectively_empty`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L248-L268) | function | unresolved |
| [`is_heartbeat_user_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L1058-L1098) | function | unresolved |
| [`is_silent_reply_payload_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L584-L594) | function | unresolved |
| [`is_silent_reply_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L491-L496) | function | unresolved |
| [`normalize_inbound_text_newlines`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L899-L902) | function | unresolved |
| [`parse_duration_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L131-L163) | function | unresolved |
| [`prepare_heartbeat_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L927-L1002) | function | unresolved |
| [`resolve_heartbeat_interval_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L166-L186) | function | unresolved |
| [`resolve_heartbeat_preflight`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L821-L851) | function | unresolved |
| [`resolve_heartbeat_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L199-L201) | function | unresolved |
| [`resolve_heartbeat_prompt_for_response_tool`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L204-L220) | function | unresolved |
| [`resolve_heartbeat_wake_flags`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L782-L794) | function | unresolved |
| [`resolve_message_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L1031-L1050) | function | unresolved |
| [`strip_heartbeat_token`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat.py#L387-L426) | function | unresolved |

## memory_remains/heartbeat_migration.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HEARTBEAT_MIGRATION_ARCHIVE_PARTS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L130-L130) | binding | unresolved |
| [`HeartbeatMigrationFinding`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L364-L388) | class | unresolved |
| [`HeartbeatMigrationFinding.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L379-L388) | method | unresolved |
| [`HeartbeatMigrationResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L348-L361) | class | unresolved |
| [`LegacyHeartbeatTask`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L154-L163) | class | unresolved |
| [`LegacyHeartbeatTask.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L162-L163) | method | unresolved |
| [`LegacyHeartbeatTaskDocument`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L166-L185) | class | unresolved |
| [`LegacyHeartbeatTaskDocument.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L179-L185) | method | unresolved |
| [`analyze_legacy_heartbeat_tasks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L234-L313) | function | unresolved |
| [`heartbeat_md_migration_findings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L678-L744) | function | unresolved |
| [`heartbeat_migration_archive_dir`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L528-L533) | function | unresolved |
| [`heartbeat_task_migration_findings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L1009-L1060) | function | unresolved |
| [`migrate_heartbeat_md`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L774-L999) | function | unresolved |
| [`migrate_heartbeat_tasks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L1136-L1274) | function | unresolved |
| [`migrate_session_heartbeat_tasks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_migration.py#L1278-L1292) | function | unresolved |

## memory_remains/heartbeat_scratch.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HeartbeatMonitorEnrollmentConflictError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L39-L40) | class | unresolved |
| [`HeartbeatMonitorOwner`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L156-L166) | class | unresolved |
| [`HeartbeatMonitorScratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L169-L177) | class | unresolved |
| [`HeartbeatMonitorScratch.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L176-L177) | method | unresolved |
| [`HeartbeatScratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L68-L82) | class | unresolved |
| [`HeartbeatScratch.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L77-L82) | method | unresolved |
| [`HeartbeatScratchState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L85-L134) | class | unresolved |
| [`HeartbeatScratchState.content`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L96-L98) | method | unresolved |
| [`HeartbeatScratchState.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L106-L126) | method | unresolved |
| [`HeartbeatScratchState.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L100-L104) | method | unresolved |
| [`HeartbeatScratchState.to_row`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L128-L134) | method | unresolved |
| [`HeartbeatScratchStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L235-L254) | class | unresolved |
| [`HeartbeatScratchStore.delete_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L254-L254) | method | unresolved |
| [`HeartbeatScratchStore.read_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L242-L242) | method | unresolved |
| [`HeartbeatScratchStore.write_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L244-L252) | method | unresolved |
| [`HeartbeatScratchTooLargeError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L35-L36) | class | unresolved |
| [`HeartbeatScratchWrite`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L137-L153) | class | unresolved |
| [`HeartbeatScratchWrite.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L146-L153) | method | unresolved |
| [`OwnedHeartbeatScratchStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L257-L290) | class | unresolved |
| [`OwnedHeartbeatScratchStore.delete_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L288-L290) | method | unresolved |
| [`OwnedHeartbeatScratchStore.enroll_heartbeat_monitor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L270-L273) | method | unresolved |
| [`OwnedHeartbeatScratchStore.heartbeat_ownership_enabled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L265-L266) | method | unresolved |
| [`OwnedHeartbeatScratchStore.read_heartbeat_monitor_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L268-L268) | method | unresolved |
| [`OwnedHeartbeatScratchStore.read_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L280-L280) | method | unresolved |
| [`OwnedHeartbeatScratchStore.remove_heartbeat_monitor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L275-L278) | method | unresolved |
| [`OwnedHeartbeatScratchStore.write_job_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L282-L286) | method | unresolved |
| [`apply_heartbeat_scratch_delete`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L222-L232) | function | unresolved |
| [`apply_heartbeat_scratch_write`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L180-L219) | function | unresolved |
| [`assert_heartbeat_scratch_content`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L49-L57) | function | unresolved |
| [`hash_heartbeat_scratch_source`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L60-L65) | function | unresolved |
| [`resolve_heartbeat_store_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/heartbeat_scratch.py#L293-L304) | function | unresolved |

## memory_remains/history_replay.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HistoryReplayContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_replay.py#L50-L76) | class | contract [C02](./README.md#c02) |
| [`HistoryReplayPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_replay.py#L79-L95) | class | unresolved |
| [`resolve_history_replay_policy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_replay.py#L98-L112) | function | unresolved |

## memory_remains/history_stream_inputs.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ReplayToolCallSanitizeReport`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_stream_inputs.py#L32-L37) | class | unresolved |
| [`sanitize_replay_tool_call_inputs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_stream_inputs.py#L180-L229) | function | unresolved |

## memory_remains/history_validation.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`merge_consecutive_user_messages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L203-L205) | function | unresolved |
| [`sanitize_anthropic_replay_tool_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L226-L264) | function | unresolved |
| [`sanitize_google_turn_ordering`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L216-L223) | function | unresolved |
| [`strip_trailing_assistant_prefill_turns`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L267-L276) | function | unresolved |
| [`validate_anthropic_turns`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L208-L213) | function | unresolved |
| [`validate_gemini_turns`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/history_validation.py#L198-L200) | function | unresolved |

## memory_remains/host/flush.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`FlushOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L177-L185) | class | contract [C02](./README.md#c02) |
| [`FlushRequest`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L188-L454) | class | host [H02](./README.md#h02) |
| [`FlushRequest.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L198-L250) | constructor | host [H02](./README.md#h02) |
| [`FlushRequest.complete`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L393-L454) | method | host [H02](./README.md#h02) |
| [`FlushRequest.dispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L264-L284) | method | host [H02](./README.md#h02) |
| [`FlushRequest.execution_session_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L256-L258) | method | host [H02](./README.md#h02) |
| [`FlushRequest.execution_session_key`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L260-L262) | method | host [H02](./README.md#h02) |
| [`FlushRequest.run_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/flush.py#L252-L254) | method | host [H02](./README.md#h02) |

## memory_remains/host/heartbeat_run.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HeartbeatDispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L64-L73) | class | contract [C02](./README.md#c02) |
| [`HeartbeatOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L49-L61) | class | contract [C02](./README.md#c02) |
| [`HeartbeatRun`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L84-L259) | class | host [H04](./README.md#h04) |
| [`HeartbeatRun.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L87-L118) | constructor | host [H04](./README.md#h04) |
| [`HeartbeatRun.complete`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L154-L175) | method | host [H04](./README.md#h04) |
| [`HeartbeatRun.dispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L177-L230) | method | host [H04](./README.md#h04) |
| [`HeartbeatRun.write_scratch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L120-L143) | method | host [H04](./README.md#h04) |
| [`ScheduledHeartbeatWake`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L28-L46) | class | contract [C02](./README.md#c02) |
| [`ScheduledHeartbeatWake.reason`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L34-L36) | method | host [H04](./README.md#h04) |
| [`ScheduledHeartbeatWake.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_run.py#L38-L46) | method | adapter [A03](./README.md#a03) |

## memory_remains/host/heartbeat_scheduler.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HeartbeatScheduler`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L40-L324) | class | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.__enter__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L177-L178) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.__exit__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L180-L181) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L47-L91) | constructor | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.cancel`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L144-L146) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.close`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L168-L175) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.schedule`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L108-L136) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L93-L96) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.set_enabled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L138-L142) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.setup`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L102-L106) | method | host [H04](./README.md#h04) |
| [`HeartbeatScheduler.start`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L157-L166) | method | host [H04](./README.md#h04) |

## memory_remains/host/kit.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_CONTEXT_WINDOW_TOKENS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L110-L110) | binding | unresolved |
| [`HostKit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L228-L1256) | class | host [H02](./README.md#h02) |
| [`HostKit.__enter__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L377-L378) | method | host [H02](./README.md#h02) |
| [`HostKit.__exit__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L380-L381) | method | host [H02](./README.md#h02) |
| [`HostKit.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L239-L337) | constructor | host [H02](./README.md#h02) |
| [`HostKit.after_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L667-L716) | method | host [H02](./README.md#h02) |
| [`HostKit.agent_activity`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L954-L961) | method | host [H04](./README.md#h04) |
| [`HostKit.before_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L562-L648) | method | host [H02](./README.md#h02) |
| [`HostKit.close`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L373-L375) | method | host [H02](./README.md#h02) |
| [`HostKit.curator`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L387-L390) | method | extension [E01](./README.md#e01) |
| [`HostKit.dispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L457-L498) | method | host [H02](./README.md#h02) |
| [`HostKit.dispatcher`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L500-L521) | method | host [H02](./README.md#h02) |
| [`HostKit.ensure`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L406-L420) | method | host [H02](./README.md#h02) |
| [`HostKit.heartbeat_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L975-L1017) | method | host [H02](./README.md#h02) |
| [`HostKit.heartbeat_scheduler`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L963-L973) | method | host [H04](./README.md#h04) |
| [`HostKit.heartbeat_task_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L1019-L1040) | method | host [H02](./README.md#h02) |
| [`HostKit.matching_reminders`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L443-L455) | method | host [H02](./README.md#h02) |
| [`HostKit.memory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L383-L385) | method | host [H02](./README.md#h02) |
| [`HostKit.on_new_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L873-L952) | method | host [H02](./README.md#h02) |
| [`HostKit.open`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L339-L371) | method | host [H02](./README.md#h02) |
| [`HostKit.prepare_flush`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L718-L818) | method | host [H02](./README.md#h02) |
| [`HostKit.repair_tool_calls`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L650-L665) | method | host [H02](./README.md#h02) |
| [`HostKit.request_flush`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L820-L871) | method | extension [E04](./README.md#e04) |
| [`HostKit.run_heartbeat_task`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L1042-L1082) | method | host [H02](./README.md#h02) |
| [`HostKit.tools`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L422-L432) | method | host [H02](./README.md#h02) |
| [`MINIMAL_PROMPT_KINDS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L107-L107) | binding | unresolved |
| [`NewSession`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L214-L225) | class | contract [C02](./README.md#c02) |
| [`ResetTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L161-L211) | class | contract [C02](./README.md#c02) |
| [`ResetTurn.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L185-L211) | method | adapter [A03](./README.md#a03) |
| [`ResetTurn.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L176-L183) | method | adapter [A03](./README.md#a03) |
| [`TurnContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L122-L141) | class | contract [C02](./README.md#c02) |
| [`TurnRecord`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L144-L158) | class | contract [C02](./README.md#c02) |

## memory_remains/host/lifecycle.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`FlushModelExecutor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L602-L653) | class | host [H03](./README.md#h03) |
| [`FlushModelExecutor.__call__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L637-L653) | method | host [H03](./README.md#h03) |
| [`FlushModelExecutor.selection_for`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L628-L635) | method | host [H03](./README.md#h03) |
| [`FlushModelRoute`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L572-L577) | class | contract [C02](./README.md#c02) |
| [`FlushModelSelection`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L580-L585) | class | contract [C02](./README.md#c02) |
| [`FlushModelUnavailable`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L588-L589) | class | contract [C02](./README.md#c02) |
| [`HostModelResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L114-L119) | class | contract [C02](./README.md#c02) |
| [`HostSessionRunner`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L656-L1622) | class | host [H03](./README.md#h03) |
| [`HostSessionRunner.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L664-L710) | constructor | host [H03](./README.md#h03) |
| [`HostSessionRunner.acknowledge_memory_publication`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L958-L1051) | method | host [H03](./README.md#h03) |
| [`HostSessionRunner.open`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L712-L734) | method | host [H03](./README.md#h03) |
| [`HostSessionRunner.run_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L1053-L1148) | method | host [H03](./README.md#h03) |
| [`HostTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L247-L559) | class | host [H03](./README.md#h03) |
| [`HostTurn.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L257-L311) | constructor | host [H03](./README.md#h03) |
| [`HostTurn.cancelled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L318-L320) | method | host [H03](./README.md#h03) |
| [`HostTurn.dispatch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L533-L534) | method | host [H03](./README.md#h03) |
| [`HostTurn.dispatch_async`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L536-L547) | method | host [H03](./README.md#h03) |
| [`HostTurn.messages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L313-L316) | method | host [H03](./README.md#h03) |
| [`HostTurn.model_prompt`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L322-L325) | method | host [H03](./README.md#h03) |
| [`HostTurn.model_request`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L327-L341) | method | host [H03](./README.md#h03) |
| [`HostTurn.record_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L388-L413) | method | host [H03](./README.md#h03) |
| [`HostTurn.responses_compaction_tracker`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L374-L386) | method | host [H03](./README.md#h03) |
| [`HostTurn.responses_input`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L367-L372) | method | host [H03](./README.md#h03) |
| [`HostTurnFailure`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L105-L111) | class | contract [C02](./README.md#c02) |
| [`HostTurnOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L122-L141) | class | contract [C02](./README.md#c02) |
| [`HostTurnOutcome.ready`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L138-L141) | method | host [H03](./README.md#h03) |

## memory_remains/host/managed_session.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ManagedHostSession`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L57-L350) | class | host [H03](./README.md#h03) |
| [`ManagedHostSession.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L60-L86) | constructor | host [H03](./README.md#h03) |
| [`ManagedHostSession.aclose`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L327-L350) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.catalog`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L131-L133) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.close`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L295-L302) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.controller`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L139-L141) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.kit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L127-L129) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.maintenance_status`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L147-L151) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.open`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L88-L125) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.publication_status`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L213-L243) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.reindex`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L252-L269) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.runner`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L168-L171) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.store`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L135-L137) | method | host [H03](./README.md#h03) |
| [`ManagedHostSession.synchronize`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/managed_session.py#L281-L293) | method | host [H03](./README.md#h03) |

## memory_remains/host/provider_overflow.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ProviderSummaryRequest`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/provider_overflow.py#L56-L62) | class | contract [C02](./README.md#c02) |
| [`ProviderTurnExecutor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/provider_overflow.py#L194-L569) | class | host [H03](./README.md#h03) |
| [`ProviderTurnExecutor.__call__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/provider_overflow.py#L421-L569) | method | host [H03](./README.md#h03) |
| [`ProviderTurnExecutor.preflight`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/provider_overflow.py#L255-L278) | method | host [H03](./README.md#h03) |
| [`ProviderTurnExecutor.prepare_admission`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/provider_overflow.py#L280-L324) | method | host [H03](./README.md#h03) |

## memory_remains/host/session.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`SessionState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L44-L156) | class | contract [C02](./README.md#c02) |
| [`SessionState.after_compaction`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L84-L108) | method | host [H02](./README.md#h02) |
| [`SessionState.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L121-L156) | method | adapter [A03](./README.md#a03) |
| [`SessionState.new`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L74-L82) | method | host [H02](./README.md#h02) |
| [`SessionState.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L110-L119) | method | adapter [A03](./README.md#a03) |
| [`TurnUsage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L32-L41) | class | contract [C02](./README.md#c02) |

## memory_remains/host/tool_calls.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ToolCallRepair`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/tool_calls.py#L36-L45) | class | contract [C02](./README.md#c02) |

## memory_remains/host/turn.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`TurnState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/turn.py#L22-L101) | class | contract [C02](./README.md#c02) |
| [`TurnState.from_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/turn.py#L53-L62) | method | host [H02](./README.md#h02) |
| [`TurnState.from_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/turn.py#L73-L101) | method | adapter [A03](./README.md#a03) |
| [`TurnState.to_json`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/turn.py#L64-L71) | method | adapter [A03](./README.md#a03) |

## memory_remains/index/chunking.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryChunk`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/chunking.py#L36-L51) | class | unresolved |
| [`MemoryChunk.with_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/chunking.py#L49-L51) | method | unresolved |
| [`chunk_markdown`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/chunking.py#L104-L233) | function | unresolved |
| [`curated_markdown_entry_kind`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/chunking.py#L54-L58) | function | unresolved |

## memory_remains/index/cjk_chars.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`utf16_length`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/cjk_chars.py#L61-L63) | function | unresolved |

## memory_remains/index/fts.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`bm25_rank_to_score`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/fts.py#L97-L103) | function | unresolved |
| [`build_fts_query`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/fts.py#L75-L77) | function | unresolved |

## memory_remains/index/hybrid.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`HYBRID_METADATA_MISSING`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L31-L31) | binding | unresolved |
| [`HybridKeywordResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L54-L70) | class | unresolved |
| [`HybridResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L73-L126) | class | unresolved |
| [`HybridResult.id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L98-L103) | method | unresolved |
| [`HybridResult.to_payload`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L105-L126) | method | unresolved |
| [`HybridVectorResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L37-L51) | class | unresolved |
| [`apply_importance_multiplier`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L218-L222) | function | unresolved |
| [`apply_project_ranking`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L225-L236) | function | unresolved |
| [`merge_hybrid_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L244-L471) | function | unresolved |
| [`score_exact_path_tie_for_temporal_decay`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L239-L241) | function | unresolved |
| [`select_hybrid_search_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L478-L519) | function | unresolved |

## memory_remains/index/mmr.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`mmr_rerank`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/mmr.py#L74-L125) | function | unresolved |
| [`tokenize`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/mmr.py#L19-L35) | function | unresolved |

## memory_remains/index/sqlite_store.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`SQLiteMemoryStore.reindex`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/sqlite_store.py#L871-L898) | method | unresolved |

## memory_remains/index/temporal_decay.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`calculate_temporal_decay_multiplier`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/temporal_decay.py#L30-L36) | function | unresolved |

## memory_remains/index/vector.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`cosine_similarity`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/vector.py#L11-L30) | function | unresolved |

## memory_remains/live/__init__.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`IDENTITY_FILE_ORDER`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L45-L45) | binding | unresolved |
| [`IdentityLoadError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L94-L95) | class | unresolved |
| [`JsonlTraceSink`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L339-L385) | class | adapter [A04](./README.md#a04) |
| [`JsonlTraceSink.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L350-L355) | constructor | adapter [A04](./README.md#a04) |
| [`JsonlTraceSink.for_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L357-L370) | method | adapter [A04](./README.md#a04) |
| [`JsonlTraceSink.record`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L372-L385) | method | adapter [A04](./README.md#a04) |
| [`LIVE_TURN_COMPLETED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L66-L66) | binding | unresolved |
| [`LIVE_TURN_FAILED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L67-L67) | binding | unresolved |
| [`LIVE_TURN_STARTED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L60-L60) | binding | unresolved |
| [`LiveIdentity`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L98-L198) | class | unresolved |
| [`LiveIdentity.from_dir`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L121-L181) | method | unresolved |
| [`LiveIdentity.to_prompt_section`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L183-L198) | method | unresolved |
| [`LiveIdentityStore`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L201-L272) | class | unresolved |
| [`LiveIdentityStore.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L225-L251) | constructor | unresolved |
| [`LiveIdentityStore.load`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L253-L256) | method | unresolved |
| [`LiveIdentityStore.reload`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L258-L272) | method | unresolved |
| [`LiveSDKConfig`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L329-L336) | class | unresolved |
| [`LiveTurnContext`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L275-L292) | class | unresolved |
| [`LiveTurnEvent`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L304-L308) | class | unresolved |
| [`LiveTurnEventType`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L72-L85) | binding | unresolved |
| [`MEMORY_RECALL_COMPLETED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L61-L61) | binding | unresolved |
| [`NON_INJECTED_WORKSPACE_FILES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L51-L51) | binding | unresolved |
| [`PROMPT_ASSEMBLED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L62-L62) | binding | unresolved |
| [`PROVIDER_EVENT`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L64-L64) | binding | unresolved |
| [`PreparedLiveTurn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L295-L301) | class | unresolved |
| [`RETIRED_WORKSPACE_FILES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L53-L53) | binding | unresolved |
| [`SENTENCE`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L65-L65) | binding | unresolved |
| [`SESSION_SUMMARY_COMPLETED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L69-L69) | binding | unresolved |
| [`SESSION_SUMMARY_FAILED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L71-L71) | binding | unresolved |
| [`SESSION_SUMMARY_SKIPPED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L70-L70) | binding | unresolved |
| [`SESSION_SUMMARY_STARTED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L68-L68) | binding | unresolved |
| [`SentenceBoundaryPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L87-L87) | binding | unresolved |
| [`SessionSummaryResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L311-L321) | class | unresolved |
| [`SessionSummarySkipReason`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L90-L90) | binding | unresolved |
| [`SubjectMemory`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L388-L785) | class | host [H05](./README.md#h05) |
| [`SubjectMemory.__enter__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L446-L447) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.__exit__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L449-L450) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L389-L391) | constructor | host [H05](./README.md#h05) |
| [`SubjectMemory.async_record_session_summary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L654-L689) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.close`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L442-L444) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.open`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L393-L440) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.prepare_live_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L452-L497) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.record_session_summary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L613-L652) | method | host [H05](./README.md#h05) |
| [`SubjectMemory.stream_live_turn`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L499-L611) | method | adapter [A04](./README.md#a04) |
| [`SubjectPathBuilder`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L91-L91) | binding | unresolved |
| [`TEXT_DELTA`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L63-L63) | binding | unresolved |
| [`TraceSink`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L324-L326) | class | adapter [A04](./README.md#a04) |
| [`TraceSink.record`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L325-L326) | method | adapter [A04](./README.md#a04) |
| [`UnknownIdentityFilePolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L86-L86) | binding | unresolved |

## memory_remains/live/consolidation.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`SubjectConsolidation`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L51-L172) | class | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.audit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L157-L160) | method | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.dream`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L130-L155) | method | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.enabled`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L64-L69) | method | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.promote`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L94-L128) | method | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.record_recalls`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L71-L92) | method | extension [E03](./README.md#e03) |
| [`SubjectConsolidation.repair`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L162-L165) | method | extension [E03](./README.md#e03) |
| [`SubjectPromotionDisabledError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L47-L48) | class | extension [E03](./README.md#e03) |

## memory_remains/memory_budget.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`DEFAULT_MEMORY_FILE_MAX_CHARS`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_budget.py#L38-L38) | binding | unresolved |

## memory_remains/memory_flush.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryFlushFailureOutcome`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L111-L121) | class | unresolved |
| [`MemoryFlushPlan`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L98-L108) | class | unresolved |
| [`MemoryFlushRuntimeAccounting`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L135-L149) | class | unresolved |
| [`MemoryFlushTriggerDecision`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L124-L132) | class | unresolved |
| [`UnsafeMemoryFlushTargetError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L95-L95) | binding | unresolved |
| [`append_current_time_line`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L184-L191) | function | unresolved |
| [`build_memory_flush_plan`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L215-L278) | function | unresolved |
| [`build_memory_flush_plan_from_config`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L281-L310) | function | unresolved |
| [`ensure_memory_flush_safety_hints`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L171-L181) | function | unresolved |
| [`ensure_memory_flush_target_file`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L803-L855) | function | unresolved |
| [`ensure_no_reply_hint`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L162-L168) | function | unresolved |
| [`explain_memory_flush_trigger`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L627-L698) | function | unresolved |
| [`followup_uses_cli_runtime`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L858-L881) | function | unresolved |
| [`has_already_flushed_for_current_compaction`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L397-L411) | function | unresolved |
| [`record_memory_flush_failure`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L767-L800) | function | unresolved |
| [`record_memory_flush_success`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L749-L764) | function | unresolved |
| [`resolve_compaction_threshold`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L316-L327) | function | unresolved |
| [`resolve_effective_compaction_reserve_tokens`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L201-L212) | function | unresolved |
| [`resolve_fresh_session_total_tokens`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L353-L370) | function | unresolved |
| [`resolve_memory_flush_runtime_accounting`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L539-L624) | function | unresolved |
| [`resolve_memory_flush_runtime_skip`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L433-L453) | function | unresolved |
| [`resolve_memory_flush_threshold`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L330-L348) | function | unresolved |
| [`should_force_memory_flush_by_transcript_size`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L414-L427) | function | unresolved |
| [`should_run_memory_flush`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L373-L390) | function | unresolved |
| [`should_run_memory_flush_trigger`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L701-L721) | function | unresolved |
| [`truncate_memory_flush_error_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L727-L746) | function | unresolved |
| [`validate_daily_memory_target`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_flush.py#L194-L195) | function | unresolved |

## memory_remains/memory_paths.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`UnsafeMemoryPathError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/memory_paths.py#L32-L33) | class | contract [C01](./README.md#c01) |

## memory_remains/model_prompt.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`RuntimePromptInput`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_prompt.py#L74-L107) | class | contract [C02](./README.md#c02) |

## memory_remains/model_tool_result.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ModelVisibleRedactionPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L33-L37) | class | unresolved |
| [`PreparedToolTextBlock`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L51-L54) | class | unresolved |
| [`SanitizedToolResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L124-L125) | class | unresolved |
| [`SanitizedToolResultList`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L128-L129) | class | unresolved |
| [`capture_model_visible_redaction_policy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L40-L48) | function | unresolved |
| [`copy_prepared_model_visible_tool_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L79-L90) | function | unresolved |
| [`is_prepared_model_visible_tool_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L57-L64) | function | unresolved |
| [`prepare_model_visible_tool_text_block`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L67-L76) | function | unresolved |
| [`prepare_session_tool_result`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L93-L121) | function | unresolved |
| [`sanitize_tool_args`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L243-L261) | function | unresolved |
| [`sanitize_tool_result`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/model_tool_result.py#L225-L240) | function | unresolved |

## memory_remains/replay_repair.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`AgentMessage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L24-L24) | binding | unresolved |
| [`ErroredAssistantResultPolicy`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L25-L25) | binding | unresolved |
| [`TOOL_CALL_BLOCK_TYPES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L40-L42) | binding | unresolved |
| [`ToolUseRepairReport`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L64-L76) | class | unresolved |
| [`is_synthetic_missing_tool_result`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L345-L365) | function | unresolved |
| [`repair_tool_use_result_pairing`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L204-L285) | function | unresolved |
| [`sanitize_tool_call_inputs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L135-L156) | function | unresolved |
| [`sanitize_tool_use_result_pairing`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L288-L303) | function | unresolved |
| [`sanitize_tool_use_result_pairing_for_model`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/replay_repair.py#L329-L342) | function | unresolved |

## memory_remains/responses_history.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`OPENAI_RESPONSES_ID_MAX_LENGTH`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L32-L32) | binding | unresolved |
| [`downgrade_openai_function_call_reasoning_pairs`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L167-L216) | function | unresolved |
| [`drop_stale_openai_reasoning`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L246-L290) | function | unresolved |
| [`normalize_openai_responses_function_call_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L76-L85) | function | unresolved |
| [`normalize_openai_responses_tool_call_ids`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L109-L143) | function | unresolved |
| [`should_normalize_openai_responses_tool_call_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L88-L93) | function | unresolved |
| [`split_openai_function_call_pairing`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/responses_history.py#L50-L55) | function | unresolved |

## memory_remains/runtime_identity.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`PROMOTION_MARKER_PREFIXES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/runtime_identity.py#L191-L195) | binding | unresolved |

## memory_remains/session_catalog.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemorySessionCatalog`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L357-L1629) | class | host [H03](./README.md#h03) |
| [`MemorySessionCatalog.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L366-L389) | constructor | host [H03](./README.md#h03) |
| [`MemorySessionCatalog.append_events`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1023-L1029) | method | unresolved |
| [`MemorySessionCatalog.append_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1066-L1241) | method | unresolved |
| [`MemorySessionCatalog.clear_heartbeat_task_timestamps`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L702-L730) | method | unresolved |
| [`MemorySessionCatalog.compare_and_patch_host_lifecycle`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L732-L785) | method | unresolved |
| [`MemorySessionCatalog.get_session_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L673-L688) | method | unresolved |
| [`MemorySessionCatalog.is_session_tombstoned`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1393-L1397) | method | unresolved |
| [`MemorySessionCatalog.list_participants`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1350-L1376) | method | unresolved |
| [`MemorySessionCatalog.list_transcript_instances`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1431-L1495) | method | unresolved |
| [`MemorySessionCatalog.load_session_metadata`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1587-L1629) | method | unresolved |
| [`MemorySessionCatalog.now_ms`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L698-L700) | method | unresolved |
| [`MemorySessionCatalog.read_anchor`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1243-L1269) | method | unresolved |
| [`MemorySessionCatalog.read_continuation`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1531-L1585) | method | unresolved |
| [`MemorySessionCatalog.read_reset_cutoff`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1525-L1529) | method | unresolved |
| [`MemorySessionCatalog.read_transcript`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1497-L1523) | method | unresolved |
| [`MemorySessionCatalog.record_archive`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1378-L1391) | method | unresolved |
| [`MemorySessionCatalog.record_participant`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1283-L1348) | method | unresolved |
| [`MemorySessionCatalog.remove_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1271-L1281) | method | unresolved |
| [`MemorySessionCatalog.replace_events`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1031-L1036) | method | unresolved |
| [`MemorySessionCatalog.retain_transcript`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L851-L880) | method | unresolved |
| [`MemorySessionCatalog.snapshot`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1410-L1429) | method | unresolved |
| [`MemorySessionCatalog.subscribe_transcript_changes`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L403-L429) | method | unresolved |
| [`MemorySessionCatalog.tombstone_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1399-L1408) | method | unresolved |
| [`MemorySessionCatalog.transcript_listener_diagnostics`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L431-L435) | method | unresolved |
| [`MemorySessionCatalog.transcript_listener_failure_count`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L437-L441) | method | unresolved |
| [`MemorySessionCatalog.upsert_session`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L787-L849) | method | unresolved |

## memory_remains/session_context.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`BRANCH_SUMMARY_PREFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L24-L26) | binding | unresolved |
| [`BRANCH_SUMMARY_SUFFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L27-L27) | binding | unresolved |
| [`COMPACTION_SUMMARY_PREFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L20-L22) | binding | unresolved |
| [`COMPACTION_SUMMARY_SUFFIX`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L23-L23) | binding | unresolved |
| [`SessionHistoryMessage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L31-L34) | class | unresolved |
| [`bash_execution_to_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L163-L175) | function | unresolved |
| [`build_session_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L125-L140) | function | unresolved |
| [`convert_to_llm`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L183-L218) | function | unresolved |
| [`create_branch_summary_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L60-L62) | function | unresolved |
| [`create_compaction_summary_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L65-L69) | function | unresolved |
| [`create_custom_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L72-L76) | function | unresolved |
| [`is_runtime_context_carrier`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L178-L180) | function | unresolved |
| [`is_session_history_prelude`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L37-L39) | function | unresolved |
| [`iterate_session_context_messages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L102-L122) | function | unresolved |
| [`project_session_entry_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context.py#L79-L99) | function | unresolved |

## memory_remains/session_context_window.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`ContextKind`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context_window.py#L10-L10) | binding | unresolved |
| [`iterate_session_context_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context_window.py#L64-L100) | function | unresolved |
| [`resolve_session_context_window`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context_window.py#L48-L61) | function | unresolved |
| [`select_reset_kept_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_context_window.py#L27-L45) | function | unresolved |

## memory_remains/session_transcript_append.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`SqliteTranscriptMutationConflictError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L46-L50) | class | unresolved |
| [`SqliteTranscriptMutationConflictError.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L49-L50) | constructor | unresolved |
| [`TranscriptTurnAdmissionConflictError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L37-L43) | class | unresolved |
| [`TranscriptTurnAdmissionConflictError.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L42-L43) | constructor | unresolved |
| [`can_forward_project_event`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L238-L261) | function | unresolved |
| [`message_idempotency_key`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L60-L62) | function | unresolved |
| [`messages_match_for_replay`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L187-L212) | function | unresolved |
| [`redact_message_for_storage`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L65-L169) | function | unresolved |
| [`resolve_message_append_parent`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L215-L235) | function | unresolved |
| [`timestamp_ms_to_iso`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_transcript_append.py#L53-L57) | function | unresolved |

## memory_remains/standing_intents.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`IntentAudience`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/standing_intents.py#L19-L48) | class | contract [C02](./README.md#c02) |
| [`IntentAudience.channel_scope`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/standing_intents.py#L42-L48) | method | unresolved |
| [`IntentAudience.sender_scope`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/standing_intents.py#L39-L40) | method | unresolved |

## memory_remains/tool_result_context_guard.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MID_TURN_PRECHECK_ERROR_MESSAGE`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L29-L31) | binding | unresolved |
| [`MidTurnPrecheckOptions`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L368-L380) | class | unresolved |
| [`MidTurnPrecheckRequest`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L39-L58) | class | unresolved |
| [`MidTurnPrecheckRequest.to_dict`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L50-L58) | method | unresolved |
| [`MidTurnPrecheckSignal`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L61-L66) | class | unresolved |
| [`MidTurnPrecheckSignal.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L64-L66) | constructor | unresolved |
| [`ToolResultContextGuard`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L396-L455) | class | unresolved |
| [`ToolResultContextGuard.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L399-L411) | constructor | unresolved |
| [`ToolResultContextGuard.transform_context`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L413-L455) | method | unresolved |
| [`enforce_tool_result_limit`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L337-L343) | function | unresolved |
| [`estimate_message_chars`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L151-L214) | function | unresolved |
| [`format_context_limit_truncation_notice`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L220-L224) | function | unresolved |
| [`get_tool_result_text`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L145-L148) | function | unresolved |
| [`has_new_tool_result_after_fence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L346-L348) | function | unresolved |
| [`is_mid_turn_precheck_assistant_error`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L73-L81) | function | unresolved |
| [`is_mid_turn_precheck_signal`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L69-L70) | function | unresolved |
| [`is_tool_result_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L104-L107) | function | unresolved |
| [`resolve_tool_result_context_max_chars`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L227-L230) | function | unresolved |
| [`to_mid_turn_precheck_request`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L351-L365) | function | unresolved |
| [`truncate_tool_result_to_chars`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_context_guard.py#L249-L334) | function | unresolved |

## memory_remains/tool_result_persistence.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`BoundedJsonBytes`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L46-L49) | class | unresolved |
| [`ToolResultSettlement`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L262-L265) | class | unresolved |
| [`bounded_json_utf8_bytes`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L59-L114) | function | unresolved |
| [`cap_tool_result_for_persistence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L249-L259) | function | unresolved |
| [`json_utf8_bytes_or_infinity`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L52-L56) | function | unresolved |
| [`normalize_persisted_tool_result_name`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L268-L282) | function | unresolved |
| [`redact_persisted_detail_string`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L125-L138) | function | unresolved |
| [`sanitize_tool_result_details_for_persistence`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L215-L246) | function | unresolved |
| [`settle_session_tool_result`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_persistence.py#L285-L322) | function | unresolved |

## memory_remains/tool_result_projection.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`CacheTtlPruningSettings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L534-L539) | class | unresolved |
| [`MessagesTruncationResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L851-L857) | class | unresolved |
| [`ToolResultPromptProjectionState`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L40-L51) | class | unresolved |
| [`clone_tool_result_prompt_projection_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L58-L68) | function | unresolved |
| [`create_tool_result_prompt_projection_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L54-L55) | function | unresolved |
| [`drop_thinking_blocks`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L681-L716) | function | unresolved |
| [`get_tool_result_projection_keys`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L203-L256) | function | unresolved |
| [`persist_tool_result_projections`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L142-L153) | function | unresolved |
| [`project_tool_result_branch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L473-L528) | function | unresolved |
| [`prune_expired_cache_ttl_tool_results`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L730-L845) | function | unresolved |
| [`reconcile_tool_result_prompt_projection_state`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L352-L372) | function | unresolved |
| [`record_tool_result_prompt_projection`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L81-L98) | function | unresolved |
| [`resolve_cache_ttl_pruning_settings`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L586-L617) | function | unresolved |
| [`restore_cache_ttl_tool_result_projections`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L308-L349) | function | unresolved |
| [`serialize_cache_ttl_tool_result_projections`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L101-L135) | function | unresolved |
| [`session_context_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L935-L943) | function | unresolved |
| [`truncate_oversized_tool_results_in_messages`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tool_result_projection.py#L877-L929) | function | unresolved |

## memory_remains/tools/common.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`MemoryToolError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L46-L57) | class | contract [C01](./README.md#c01) |
| [`MemoryToolError.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L51-L54) | constructor | contract [C01](./README.md#c01) |
| [`MemoryToolError.to_tool_error`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L56-L57) | method | contract [C01](./README.md#c01) |
| [`MemoryToolInputError`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/tools/common.py#L60-L68) | class | contract [C01](./README.md#c01) |

## memory_remains/transcript_rewrite.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`PreparedTranscriptRewrite`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L644-L647) | class | unresolved |
| [`TranscriptRewriteResult`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L650-L657) | class | unresolved |
| [`TranscriptSessionManager`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L97-L635) | class | unresolved |
| [`TranscriptSessionManager.__init__`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L100-L120) | constructor | unresolved |
| [`TranscriptSessionManager.append_compaction`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L397-L420) | method | unresolved |
| [`TranscriptSessionManager.append_custom_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L438-L441) | method | unresolved |
| [`TranscriptSessionManager.append_custom_message_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L447-L458) | method | unresolved |
| [`TranscriptSessionManager.append_label_change`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L460-L470) | method | unresolved |
| [`TranscriptSessionManager.append_leaf_control`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L536-L556) | method | unresolved |
| [`TranscriptSessionManager.append_message`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L392-L395) | method | unresolved |
| [`TranscriptSessionManager.append_model_change`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L433-L436) | method | unresolved |
| [`TranscriptSessionManager.append_reset_boundary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L422-L426) | method | unresolved |
| [`TranscriptSessionManager.append_session_info`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L443-L445) | method | unresolved |
| [`TranscriptSessionManager.append_thinking_level_change`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L428-L431) | method | unresolved |
| [`TranscriptSessionManager.branch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L479-L486) | method | unresolved |
| [`TranscriptSessionManager.branch_with_summary`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L494-L511) | method | unresolved |
| [`TranscriptSessionManager.from_active_branch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L122-L128) | method | unresolved |
| [`TranscriptSessionManager.get_append_mode`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L352-L353) | method | unresolved |
| [`TranscriptSessionManager.get_append_parent_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L349-L350) | method | unresolved |
| [`TranscriptSessionManager.get_branch`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L323-L337) | method | unresolved |
| [`TranscriptSessionManager.get_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L339-L344) | method | unresolved |
| [`TranscriptSessionManager.get_entry`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L355-L357) | method | unresolved |
| [`TranscriptSessionManager.get_label`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L359-L360) | method | unresolved |
| [`TranscriptSessionManager.get_leaf_id`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L346-L347) | method | unresolved |
| [`TranscriptSessionManager.get_persisted_entries`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L558-L608) | method | unresolved |
| [`TranscriptSessionManager.prepare_transcript_rewrite`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L612-L635) | method | unresolved |
| [`TranscriptSessionManager.reset_leaf`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L488-L492) | method | unresolved |
| [`UNDEFINED`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L28-L28) | binding | unresolved |
| [`rewrite_transcript_entries_in_session_manager`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/transcript_rewrite.py#L760-L829) | function | unresolved |

## memory_remains/unicode_letter_property.py

| Declaration | Kind | Role |
| --- | --- | --- |
| [`LETTER_PROPERTY_ALIASES`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/unicode_letter_property.py#L15-L17) | binding | unresolved |
| [`letter_property_class_body`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/unicode_letter_property.py#L47-L56) | function | unresolved |
