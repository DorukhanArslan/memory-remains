# Active Memory

Active Memory decides which memories to put in front of the model before it replies. The search provider still owns storage, permissions, indexing and deletion. This optional Python port follows the [OpenClaw v2026.12.4 plugin](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/active-memory). The [source manifest](../equivalence/active_memory.json) tracks the release independently of the built-in memory core.

The reference path uses one session runner. OpenClaw calls the plugin before building the main prompt. A normal search by the main model never launches this plugin. The host need not rank the results, combine separate recall routes or predict whether the user needs memory. The [verification record](active-memory-comparison.md) distinguishes direct comparisons from local security tests.

## Try it offline

Run `python -m examples.active_memory` from the repository. The [example](../examples/active_memory.py) uses a temporary workspace and an offline helper. No provider credentials are needed.

| User message | Decision with the example note | Context for this reply |
| --- | --- | --- |
| Help me with boarding | Strong trigger | Aisle preference with the source line |
| What did we decide last time? | Ask the helper | A short summary after a successful read |
| Hello | No recall intent | The release's message explaining that deep recall was skipped |

Create one plugin per authorized workspace. Both `HostSessionRunner` and `ManagedHostSessionRunner` accept this call. The example restricts the main model to the two read tools.

```python
from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig
from memory_remains.host import RuntimePromptInput

plugin = ActiveMemory(
    runner.kit,
    config=ActiveMemoryConfig(agents=("main",)),
    recall_agent=helper,
)
outcome = await runner.run_turn(
    message,
    execute=execute,
    active_memory=plugin,
    prompt_context=RuntimePromptInput(offered_tool_names=["memory_search", "memory_get"]),
)
```

The callback passed as `execute` sends `turn.model_request()` to the main model. The prefix appears in the current model projection. The original user message remains in the conversation. For an application that builds its own requests, call `await plugin.prepare_turn(message, session=session, history=prior_messages)` and use `result.prepend_context` just for this request. Supply authorized history without the current message. Use one path per turn to prevent duplicate context.

The main model follows the [memory-core tool instructions](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts). It can search for missing facts, read only the necessary lines of a memory file and use supplied context directly when sufficient. Session hits are snippets. Never pass transcript paths to `memory_get`. An explicit tool list limits both the model request and actual turn dispatch. The host keeps control of the model connection.

## Two steps before a reply

1. An eligible, enrolled chat can use a keyword lookup. A trusted note such as `Choose an aisle seat. <!-- trigger: boarding -->` in `MEMORY.md` can match without running a model. The selector checks all required project keys, scores the trigger against the latest message and keeps up to three matches at or above 0.65. The citation block has a budget of 1,800 UTF-16 units before escaping.
2. The configured mode decides whether to ask a helper for more context. It gets a separate search string, a bounded conversation query, instructions and the names of permitted tools. The default summary limit is 220 UTF-16 units. A reply without a usable tool result cannot become a summary. Evidence of a read alone cannot prove that every word of a generated summary is correct.

| Setting | Local trigger | Helper |
| --- | --- | --- |
| No plugin, no enrolled agent, or `enabled=False` | No | No |
| `mode="escalate"` (default) | Yes | Only for recognized recall intent without a strong match |
| `mode="always"` | Yes | Every eligible turn, including a strong match |
| `mode="off"` | Yes | Never |

The table describes ordinary direct chats with both read tools. A host can separately authorize private transcript recall as described below. The package never discovers a model or opens a model connection on its own. An eligible deep request without a helper yields the release's unavailable notice. For trigger-only operation use `mode="off"`.

## Private conversations

Enable this only for a catalog and workspace dedicated to **one authenticated owner and one agent**. An agent ID alone cannot distinguish customers. Keep a shared application database behind its own authorization policy. The [application archive API](application_memory.md#search-an-approved-archive) is separate from this flow.

The product setting and the provider's ability to search sessions are separate checks in OpenClaw. Pass the same trusted decision to both when creating a new runner and plugin.

```python
from memory_remains.host import HostSessionRunner
from memory_remains.session_visibility import resolve_memory_search_source_policy

policy = resolve_memory_search_source_policy(remember_across_conversations=True)
runner = HostSessionRunner.open(root, session=session, catalog=catalog, source_policy=policy)
with runner.kit:
    plugin = ActiveMemory(
        runner.kit,
        config=ActiveMemoryConfig(agents=("main",)),
        recall_agent=helper,
        remember_across_conversations=True,
    )
    outcome = await runner.run_turn(
        message,
        execute=execute,
        active_memory=plugin,
        prompt_context=RuntimePromptInput(offered_tool_names=["memory_search", "memory_get"]),
    )
```

The host supplies the current direct session and its live catalog entry. The runner supplies a live authorization check. A standalone call must supply `is_current`. The SDK binds the helper's search to the current conversation and the same agent's private history. It excludes this conversation, shared chats and retired sources. Without ordinary enrollment, only private session search is available to the helper. An enrolled helper can use configured sources within its permissions. This setting leaves the main model's default search on memory files. A model cannot grant itself access by changing the search arguments.

The SDK rechecks live visibility and source content before delivering hits and publishing context. A stale host view cannot override the owner catalog. Transcript summaries bypass the cache. A managed search can initialize an empty index on the first read. The fast trigger check uses already published local metadata and never builds the index itself.

## Host responsibilities and safeguards

- **Authorization.** Bind the kit to one authenticated subject. Supply permissions, session metadata, project keys and tools from trusted code. Agent enrollment is empty by default. The runner uses the owner's direct workspace only for ordinary owner messages. It skips private browsing, runtime-only events, transferred input, helper sessions, image-only input and disabled tools. The standalone hook accepts `session_enabled`, `allowed_tools`, `channel_id`, `message_provider` and `is_current`. The latter must remain true from lookup to publication. Check permissions again if you delay sending the response.
- **Data sources.** The built-in adapter defaults to memory files in the workspace. The private conversation option above also uses the existing session index. It uses the existing SQLite index, including the local index of the PostgreSQL file adapter. Trusted automatic triggers come from `MEMORY.md` and `USER.md`. Removed, replaced or downgraded sources invalidate the context. A native SQL store without that trigger metadata needs a host provider. The SDK does not add a second search engine.
- **Other destinations.** A trusted `RecallProvider` supplies only read operations already scoped to the current destination. Supply `is_current` to use it. A group or channel also needs explicit chat-type permission. Never expose the owner's general workspace to a shared conversation. For a private transcript adapter, set `private_transcripts=True` on the provider and `remember_across_conversations=True` on the authorized direct or explicit turn. The host must enforce same-agent private transcript visibility and anchor the request to the current conversation. A transcript-only invocation without agent enrollment gets only `memory_search` with `corpus="sessions"`.
- **Helper.** Implement `async def helper(request: RecallRequest) -> str`. Send `request.prompt` and only the tools in `request.tools` to the helper model. Execute its reads through `await request.call_tool(name, arguments)`. Return plain text or `"NONE"`. The host selects and runs the model, applies its own transport deadlines and handles any fallback. Treat all returned text as data. Avoid forwarding credentials, private conversations or out-of-scope history. The pinned search cleanup may fall back to bounded original input.
- **Timeouts.** The trigger lookup reserves 50 ms of the 1,500 ms preflight budget. The helper defaults to 15 seconds with no extra setup grace. Three consecutive timeouts open the circuit for 60 seconds. The SDK closes tool access on cancellation and ignores late replies. It cannot force-stop a blocking host callback or background file read. Use cooperative async callbacks.
- **Reuse.** Cross-turn reuse requires an explicit `authority_fingerprint` covering access and data revisions plus a live `is_current` check. Change the fingerprint on updates, deletion or changes in audience. The local cache stores successful summaries for 15 seconds by default and rechecks source digests. The runner, external providers and private transcript lookups bypass it. For repeated dispatch of one authorized request, supply both `run_id` and `message_id` along with the revision and live check. Call `plugin.forget_run(run_id)` at agent end. Call `plugin.clear()` when retiring a workspace.

## What the baseline measures

The [verification record](active-memory-comparison.md) includes the measured code size, test runs and reproduction commands.

The [function checks](../tests/integration/test_active_memory_source.py) and [registered hook checks](../tests/integration/test_active_hook_source.py) compare the release directly with Python. The [default profile test](../tests/integration/test_optional_trigger_source.py) remains independent.

| Behavior | Release comparison |
| --- | ---: |
| Message decisions across three modes, with and without a strong match | 138 × 6 |
| History cleanup, queries and helper prompt digests | 21 |
| Session eligibility, destination and chat IDs | 19 |
| Trigger ordering and cited context | 8 |
| Result evidence, status and cache eligibility | 12 |
| Cache keys and prompt prefixes | 3 + 3 |
| Registered hook order, queries, tool permissions and exact final context | 22 |
| Private conversation settings, source scope, tool eligibility and context | 9 |
| Main model guidance with different tools and citation settings | 48 |
| Read tool definitions and descriptions | 8 |
| Argument normalization and aliases | 10 |

The registered OpenClaw hook runs with a synthetic memory manager and a fixed helper result. Python runs against a real local index and a deterministic helper. These comparisons measure routing and prompt inputs. They do not measure live answer accuracy, full product parity or latency. [Additional host tests](../tests/integration/test_active_memory.py) exercise cancellation, isolation, withdrawal of permission and deletion.

### Track changes

Use a clean checkout of the pinned release with the repository's [reference toolchain](../equivalence/reference.json) and its dependencies installed. Run these commands from the SDK root.

```sh
python -m equivalence.active_memory /path/to/openclaw --verify --report-dir /tmp/memory-check
```

The [comparison workflow](../.github/workflows/equivalence-december.yml) runs the same command for both manual modes. It records a JSON source report and a JUnit test report. A different revision or a changed reference file stops verification. The probes also validate the source tree and Node version. Missing dependencies must be installed in the OpenClaw checkout before running the suite.

To inspect a newer commit already present in that checkout, use `python -m equivalence.active_memory /path/to/openclaw origin/main`. This compares Git objects without switching branches. It checks 20 files, including the core integration points, and flags additional TypeScript modules under the plugin directory. Exit code 1 means a file changed, disappeared or appeared. The report alone cannot establish a behavior change. Review those changes and rerun the paired probes before updating the [manifest](../equivalence/active_memory.json).

A [previously measured upstream snapshot](https://github.com/openclaw/openclaw/tree/d46356b1e7d338af318b57cfaaf000ffbcc2324c/extensions/active-memory) changed ten tracked files. On its 204 escalation examples without a strong match, Python agreed with the pin on all 204 and with the later snapshot on 184. The 20 differences were new German, Italian and Portuguese matches. Neither upstream snapshot requested deep recall on the 16 positive Turkish application examples without a strong match. Those examples measured the decision to invoke the helper. The main model can still search.

### Port boundary

The Python hook owns the two-stage decision. It preserves the release's query modes, prompt styles, result filters and Unicode regular expressions using the existing QuickJS dependency. The [configuration adapter](../memory_remains/active_memory/config.py) reads upstream camelCase options with `ActiveMemoryConfig.from_mapping(...)`. Operational settings for the OpenClaw CLI, gateway, model discovery, debug transcripts, persistent toggles and status UI stay with the host. Python discards late helper output and never recovers partial summaries from disk. The local checks on file versions and reuse are deliberately stricter. Numeric fragment ordering follows ordinary ASCII line references. Custom identifiers containing other digit systems can sort differently.

See [OpenClaw's license](../LICENSE.openclaw).
