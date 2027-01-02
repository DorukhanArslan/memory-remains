# Active Memory verification record

## Follow the OpenClaw flow

For the current development checkout, use [one runner and one before-prompt hook](active_memory.md#try-it-offline). The release reference is [v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). Its [registered plugin](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/active-memory/index.ts#L223-L619) handles recall before the main model sees the request. The [core tool contract](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L133-L169) tells the main model when to search. A failed main search never triggers a second helper phase.

| Step | Release behavior | SDK check |
| --- | --- | --- |
| Prepare the prompt | The enrolled agent checks triggers and decides whether to call a helper. | [22 hook cases](../tests/integration/test_active_hook_source.py) check ordering, queries, permissions and context. |
| Search private history | The host setting enables a provider capability scoped to the current private conversation and agent. | [9 more hook cases](../tests/integration/test_active_conversations.py) compare the scope and allowed tools. Local tests actually read the session index. |
| Ask the main model | The model can search, then read relevant memory-file lines if needed. | [48 prompt cases, 8 definitions and 10 argument cases](../tests/integration/test_memory_tool_contract_source.py) compare the original TypeScript outputs. [Real dispatch tests](../tests/integration/test_host_tool_authority.py) cover hits, misses and withheld tools. |
| Deliver the result | Host permissions and plugin lifetime constrain delivery. | Python also checks the live source, any shared aliases and catalog changes before releasing context. [Managed sessions](../tests/integration/test_managed_active_memory.py) use the same plugin and perform a single search on first use. A timed-out helper cannot start its pending read after initialization. |

**What changed since the first port.** The managed runner was missing the optional hook. Private conversation recall required a custom provider even though the SDK already had the session search. A tool hidden by an explicit turn selection could still execute. The changes connect those existing pieces and enforce the selection at dispatch. Neither model is started by the SDK. The host supplies both adapters.

**Size.** From `f15d96e` through `fbb9436`, nine runtime files gained 230 lines and lost 67, a net increase of 163 including comments and blank lines. The application package has no changes in this comparison. The [earlier reduction](active-ablation.md) remains 36 of 834 net lines. Its remaining 798 lines include the separate application-owned archive and retirement guarantees. A private OpenClaw session catalog cannot authorize arbitrary shared database records.

**How to repeat.** Run the [single verification command](active_memory.md#track-changes) on a clean pinned checkout. The comparisons execute the original TypeScript functions and registered hook with a controlled manager and helper. Python uses a real local index with deterministic callbacks. The evidence covers the listed cases. It cannot establish end-user answer quality, provider latency or equivalence to the entire OpenClaw product.

**Later upstream.** The separate [January 2 snapshot](https://github.com/openclaw/openclaw/tree/c6d62aae527f699134bac91a8ed71c1af74c69ec/extensions/active-memory) changed 18 of 20 tracked files and added `api.ts`. The [hook](https://github.com/openclaw/openclaw/blob/c6d62aae527f699134bac91a8ed71c1af74c69ec/extensions/active-memory/index.ts#L217-L605) still runs before the prompt. Changes include passing the sender ID, logging a trigger timeout and revising the citation configuration in the core tool contract. These are later source changes. Only the pinned release was executed in this comparison.

### Verification on January 2, 2027

The local run used checkout `c7e6900`, Python 3.12, Node 24.22.1, a disposable PostgreSQL server with pgvector and synthetic fixtures. The two SDK suites overlap. Do not add their totals.

| Check | Result |
| --- | --- |
| Source manifest | All 20 files matched the pinned commit. |
| `python -m equivalence.active_memory /path/to/openclaw --verify` | 244 passed, zero skipped. Includes local SDK tests and paired TypeScript probes. |
| SDK suite without an OpenClaw checkout in the environment | 12,304 passed, 11 failed, 59 skipped. Both additional skips were new source probes that passed in the paired run. |
| Failing modules on `f15d96e` and this checkout | 107 passed and the same 11 failed on each. No new failing test IDs. |
| Without the plugin | The two runners produced identical requests before and after across five tool selections each. |
| Unmodified demonstration app | 79 tests passed against this SDK. |

The [existing failures](application-evaluation.md#sdk-regression-evidence) cover one partial append, four diagnostic assertions, one path-dependent scope fingerprint and five SQLite keyword cases. The four diagnostic tests mistook the macOS path `/private/tmp` for fixture content. All 52 tests in that module passed on both versions when using a temporary directory under the home folder. The earlier intermittent managed-reader failure did not recur in the final suite. No change here claims to fix it.

## Original port measurements

The reference is OpenClaw `v2026.12.4` at `ba32dcf00fb71074f3e8bac94d14c1cb009430a0`. The SDK change starts at `80b4816`. Commit `12ce0e6` adds the hook and its local checks. Commit `3366a07` adds the source comparison. The [usage guide](active_memory.md) describes the public API, scope and deliberate differences. The [manifest](../equivalence/active_memory.json) records source digests and fingerprints of the eight output groups.

### What changed in the original port

| Area | Before | After |
| --- | --- | --- |
| Ordinary SDK chat | No automatic trigger selection | Unchanged unless the caller passes the plugin |
| Enrolled chat | Host had to build its own trigger policy | The runner prepares transient context before the main model |
| Deep lookup | Host model and tools | Optional scoped helper, independent evidence checks, deadline and circuit breaker |
| Gedik | Authorized archive and live-turn preparation | Same application route and selections |
| SDK Python runtime | `80b4816` | 2,221 insertions, 6 deletions, 2,215 net |
| Tests and comparison harness | `80b4816` | 1,985 insertions, 1 deletion, 1,984 net |

Line counts include comments and whitespace. The 834 earlier net lines in the application layer remain in place. The plugin still needs a search provider, a trustworthy account boundary and durable retirement of source records. The [earlier comparison](application-integration.md) measures those separately. The Gedik server delta from `40fad82` to `4701dfd` remains 234 insertions and 359 deletions across `app/`, saving 125 lines.

### Where the new runtime lines went

| Responsibility | Python files | Net lines |
| --- | --- | ---: |
| Configuration, eligibility, intent, query and prompt construction | [config](../memory_remains/active_memory/config.py), [policy](../memory_remains/active_memory/policy.py), [release literals](../memory_remains/active_memory/_policy_literals.py) | 923 |
| Candidate selection and live file checks | [trigger](../memory_remains/active_memory/trigger.py), [sources](../memory_remains/active_memory/sources.py) | 332 |
| Helper calls, evidence, timeouts and reusable state | [recall](../memory_remains/active_memory/recall.py), [result](../memory_remains/active_memory/result.py), [state](../memory_remains/active_memory/state.py) | 469 |
| Orchestration, public exports and runner integration | [runtime](../memory_remains/active_memory/runtime.py), [exports](../memory_remains/active_memory/__init__.py), [host](../memory_remains/host/lifecycle.py) | 491 |

Only 32 net lines changed in the existing runner. All other runtime additions live in the optional package. The 1,984 net verification lines include 1,881 under tests and 103 under equivalence.

### Original results

| Check | Result | Scope |
| --- | --- | --- |
| New local tests | 122 passed | Configuration, policy, triggers, state, routing, tracker and host safety |
| Direct release comparison | 3 passed | Two new probes and the existing default profile probe, including 22 registered hook fixtures |
| Gedik focused suite | 79 passed | Archive retirement, input selection, privacy, controls, customer and weekly memory |
| Gedik selection replay | 22 plus 6 matched | Same ordered excerpts from SQLite and native PostgreSQL as the recorded reference |
| SDK full run | 12,254 passed, 11 failed, 57 skipped | See the [recorded pre-existing failures](application-evaluation.md#sdk-regression-evidence) |

The full run had exactly the 11 previously recorded failure IDs. The 57 skips include the two new release probes, which passed in the separate pinned run along with the existing default profile check.

The comparison with the TypeScript plugin injects an offline helper response. The live host tests use real local files and tools. No customer data, external models or production databases were used. The Gedik replay exercises the existing route with the plugin disabled. The original 16 of 17 required records, 15 of 16 complete positives, two stale extras and zero of six negative insertions were unchanged. These are selection metrics. They say nothing about live model answers.

Independent review reproduced stale index results, cache reuse across providers or session resets, short session aliases bypassing destination checks, clearing state during a read and cancellation before the main model. All 13 review cases passed after the changes. The SDK suite includes checks for those boundaries, image-only messages, internal events and replacement of cached files. Additional checks confirmed the packaged example, Ruff, mypy and project naming.

### Reproduce the original comparison

Use Python 3.12.7, Node 24.22.1 and the local [release comparison setup](active_memory.md#track-changes). For the full run use the [four-process SDK procedure](application-evaluation.md#reproduction) with case-sensitive temporary storage and a disposable PostgreSQL instance with pgvector. Run the three pinned source checks separately. From the SDK checkout in Bash run the following.

```bash
python -B -m pytest -q -p no:cacheprovider tests/unit/test_active_{config,policy,state,reference}.py \
  tests/integration/test_active_{memory,trigger}.py
python -m examples.active_memory
ruff check . --no-cache
mypy --follow-imports=silent --check-untyped-defs memory_remains/active_memory
python scripts/rename_project.py --check
uv build --offline --wheel --out-dir "$(mktemp -d)"
git diff --numstat 80b4816 3366a07 -- memory_remains tests equivalence
```

For Gedik use `4701dfde99c5f7083e52f753a6b20bf58a7e6cce` and point its environment at this SDK checkout. Use the synthetic data, local E5 files and disposable database in the [application setup](application-integration.md#repeat-the-checks). Keep external network access disabled. Export the 22 synthetic input labels for the decision-only check.

```bash
python -B -m pytest -q -p no:cacheprovider tests/test_{archive_retirement,memory_ingress,private_chat,memory_controls,customer_memory,weekly_memory}.py
python -B -m scripts.verify_application_memory
git diff --numstat 40fad82 4701dfd -- app
export CASES_FILE="$(mktemp)"
python -B -c 'import json; from scripts.memory_native_benchmark import CASES; print(json.dumps([[c.query, bool(c.expected)] for c in CASES]))' > "$CASES_FILE"
```

### Separate upstream drift check

The snapshot at `d46356b1e7d338af318b57cfaaf000ffbcc2324c` was inspected separately on 2027-01-01 UTC. Ten of the eleven tracked file hashes changed. The pinned release and Python agreed on 204 of the snapshot's 204 messages. The snapshot differed on 20 new positives across German, Portuguese and Italian. Both releases skipped the helper for all 16 positive and six negative Turkish messages in default escalation mode with no strong trigger. Running the helper on every eligible turn would remove this decision filter and add work even on unrelated messages.

From the SDK root, run the two trusted revisions in a temporary directory. The comparison reads the literal test cases from the later checkout and calls the original TypeScript decision function. It never checks out a branch or changes the plugin.

```bash
python - "$OPENCLAW_ORACLE_REPO" "$CASES_FILE" <<'PY'
import json, re, subprocess, sys, tempfile
from pathlib import Path
from memory_remains.active_memory.policy import resolve_recall_escalation_decision as decide
checkout, application = sys.argv[1:]
pin = "ba32dcf00fb71074f3e8bac94d14c1cb009430a0"
later = "d46356b1e7d338af318b57cfaaf000ffbcc2324c"

def source(rev, file):
    return subprocess.check_output(["git", "-C", checkout, "show",
        f"{rev}:extensions/active-memory/{file}.ts"], text=True)

rows = re.findall(r"it\.each\(\[(.*?)\]\)\(", source(later, "escalation.test"), re.S)
questions = [json.loads(s.strip().removesuffix(",")) for block in rows
             for s in block.splitlines() if s.strip()]
cases = json.loads(Path(application).read_text())
messages = questions + [q for q, _ in cases]
with tempfile.TemporaryDirectory() as folder:
    for rev in (pin, later):
        module = Path(folder) / "decide.mts"
        module.write_text(source(rev, "escalation"))
        script = """
import fs from "node:fs";
import {resolveRecallEscalationDecision as decide} from "./decide.mts";
const rows = JSON.parse(fs.readFileSync(0,"utf8"));
console.log(JSON.stringify(rows.map(message => decide({
  mode:"escalate", message, hasStrongLaneOneHit:false
}))));
"""
        decisions = json.loads(subprocess.check_output(
            ["node", "--input-type=module", "-e", script], input=json.dumps(messages),
            text=True, cwd=folder))
        split = len(questions)
        print(rev[:8], "upstream matches", sum(decide(q) == v for q, v in
              zip(questions, decisions[:split], strict=True)), "of", split)
        for positive in (True,False):
            chosen = [v for (_, p), v in zip(cases, decisions[split:], strict=True) if p == positive]
            print("expected memory", positive, "calls", chosen.count("recall"), "of", len(chosen))
PY
```

### Application messages through the Python hook

With an empty temporary workspace and a counting helper, `escalate` and `off` made zero helper calls. The `always` setting made 16 calls on positive messages and six on unrelated messages. This isolates invocation cost from retrieval quality. Repeat with the same synthetic input file from the previous step.

```bash
python - "$CASES_FILE" <<'PY'
from pathlib import Path
import asyncio, json, tempfile, sys
from memory_remains.active_memory import ActiveMemoryConfig, ActiveMemory
from memory_remains.host import SessionState, HostKit
from memory_remains import MemoryConfig, FeatureFlags

data = json.loads(Path(sys.argv[1]).read_text())
session = SessionState.new(session_key="agent:main:main", session_id="test")


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = MemoryConfig(root, flags=FeatureFlags(vector_search=False), session_search=False)
        with HostKit.open(root, config=config, seed_bootstrap=False) as kit:
            for mode in ("escalate", "always", "off"):
                calls = []

                async def counted(request):
                    calls.append(positive)
                    return "NONE"

                plugin = ActiveMemory(
                    kit,
                    config=ActiveMemoryConfig(agents=("main",), mode=mode),
                    recall_agent=counted,
                )
                for message, positive in data:
                    result = await plugin.prepare_turn(message, session=session)
                    assert not result.matched_ids and result.status in (
                        "no_relevant_memory",
                        "skipped",
                    ), result
                print(
                    mode,
                    "helper invocations for expected matches",
                    calls.count(True),
                    "for negative controls",
                    calls.count(False),
                )


asyncio.run(main())
PY
```
