# Preflight compaction and file flush admission

The [raw replay](observations.json) contains **199 observations, 172 matches and 27 differences** at OpenClaw v2026.12.4 and SDK d51d9a6. All 144 ordinary rows matched. The other rows isolate host settings, unavailable transcripts, recovery policy and invalid inputs. Multiple probes of the same cause can differ. These totals are neither a defect count nor an estimate of system-wide equivalence.

| Comparison | Matched | Different |
| --- | ---: | ---: |
| Reserve cap | 18 | 6 |
| Compaction threshold | 10 | 6 |
| Positive projection and fresh token gate | 26 | 3 |
| Snapshot freshness and fork policy | 17 | 0 |
| Prompt estimate | 8 | 0 |
| Normalized usage projection | 6 | 0 |
| Local and UTC clock text | 11 | 0 |
| Projection with no transcript store | 0 | 3 |
| Runtime admission and planned path | 76 | 9 |

The [existing integration matrix](../../tests/integration/test_flush_trigger_boundaries.py) uses a 128,000-token model, a fixed plugin plan, an empty next prompt and a controlled transcript snapshot. It covers byte and token cutoffs, ownership and repeated cycles. The [core probes](../probes/fixtures.py) separately compare five plan inputs and five cycle records. Neither set follows admission across small windows with the real file plugin or measures prompt projection across the threshold. This supplement has its own denominator. Keep its observations separate from those suites.

## Executed boundary

The [native driver](replay.mjs) imports the pinned TypeScript directly with the checkout's tsx loader. It registers the real memory-core file plan resolver in an empty in-process registry and fixes only the clock supplied to the resolver. For each runtime input the driver calls [runMemoryFlushIfNeeded](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/agent-runner-memory.ts#L494-L625) with an explicit model window and the OpenClaw harness. The driver observes a skipped result or interrupts at the first memory_flushing phase. This precedes workspace preparation, writes and model execution. It checks the actual window passed to the resolver and records the planned path even when skipped. The [SDK driver](replay.py) passes the same configuration to the file plan builder and the same entry and prompt to [runtime accounting](../../memory_remains/memory_flush.py#L539-L624). The measured pair is admission and planned path. It leaves the actual write, expiry of mutation authority, tool-owned plans and post-write maintenance open.

The [review records](../reviews/flush.json) distinguish direct helper behavior from the host integration obligations. The helper comparisons invoke the actual [compaction threshold](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/packages/ai/src/utils/compaction-threshold.ts), [preflight gate](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/memory-flush.ts#L116-L136), fresh-token reader, fork policy, prompt estimator and transcript projector. The [SDK gate](../../memory_remains/memory_flush.py#L373-L396) additionally checks prior flush state. The paired gate inputs exclude previous flush markers to isolate the shared numeric decision. These checks do not execute blocking compaction or select provider-side thresholds.

## Boundary results

All 49 admission rows across 17 positive windows agreed for fresh, version-two usage and empty prompts. The table shows a subset. Zero thresholds disable the token gate. At positive thresholds the comparison is inclusive.

| Window | First tested total admitted | Neighboring total skipped |
| ---: | ---: | ---: |
| 1 | None | 1 |
| 2 | None | 1 |
| 3 | 1 | 0 |
| 10 | 4 | 3 |
| 64 | 24 | 23 |
| 257 | 97 | 96 |
| 2,048 | 768 | 767 |
| 8,000 | 3,000 | 2,999 |
| 80,000 | 56,000 | 55,999 |
| 133,334 | 109,333 | 109,332 |
| 200,000 | 166,000 | 165,999 |

The reserve is capped at one quarter of the context. The compaction calculation also limits the trigger to 85 percent of the window before applying any caller minimum. The file flush then subtracts the soft margin, capped at half the remaining window. The runtime rows test the resulting decision directly. Neither side receives the other side's computed threshold.

The prompt set includes blank text, trim boundaries, combining characters, surrogate pairs and ideographs. The usage examples compare projected counts after a supplied provider anchor, completion tokens and optional trailing messages, including image metadata. OpenClaw normalizes provider counters before accepting the supplied usage snapshot. Python consumes corresponding synthetic transcript events. Session history reconstruction and storage remain outside this usage projection.

## Differences and controls

### Recovery admission

In `runtime/recovery-small`, the model window is 128, recovery reduces it to 64 and the entry reports one token. OpenClaw starts the flush. The SDK automatic decision skips. In `runtime/recovery-at`, both admit at 24 tokens. [The native recovery hook](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/agent-runner-embedded-candidate.ts#L132-L158) forwards an explicit recovery budget. [The flush runner](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/agent-runner-memory.ts#L609-L618) treats its presence as an independent trigger.

The SDK accounting API accepts a context window and has no equivalent recovery indicator. The replay supplies the reduced window. An embedding host relying on this automatic gate alone can miss a checkpoint before recovery. Verify whether the host requests an explicit flush there, with the same session and once-per-turn guard. This comparison leaves that orchestration unverified.

### Host time zone

At 01:00 UTC on January 1, 2025, Honolulu was still on December 31. With an unknown, blank or missing zone, native admission plans `memory/2024-12-31.md`. The raw SDK config helper plans `memory/2025-01-01.md`. Both start. Supplying the host fallback via the SDK timezone resolver restores matching paths on all three inputs. [HostKit](../../memory_remains/host/kit.py#L296-L300) accepts this host setting and [passes the resolved zone into plan construction](../../memory_remains/host/kit.py#L1153-L1163). The adapted controls exercise the resolver directly.

All 11 clock rows agree with an explicit host fallback and a 24-hour display, including both sides of the New York spring gap and autumn fold, local date rollover and a fractional offset. Keep the host timezone and display preference explicit when interpreting this result. The tests do not cross midnight between admission and preparation.

### Malformed arguments

Malformed direct arguments exercise the numeric helpers outside their declared types. JavaScript coerces null and strings at some arithmetic and comparison boundaries. Python raises TypeError in those cases. Non-finite inputs to floor operations can propagate or clamp in JavaScript and raise ValueError or OverflowError in Python. In contrast, all supplied invalid projected token overrides fall back consistently through the positive-number guard. Separate raw helper robustness from the config and session validation actually applied by a host.

### Missing context and an empty transcript

The three `no-store` probes distinguish an unreadable native transcript from the SDK's default empty event sequence. No store path or active session actor was supplied. The driver set a runtime configuration snapshot. The native transcript reader then raised SessionTranscriptStorageUnavailableError in the isolated home without a session database. A different reader exception aborts the replay. See the noStoreDiagnostic field in the evidence. The [native estimator](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/agent-runner-memory-transcript-context.ts#L145-L194) returned no estimate. Its [projection](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/auto-reply/reply/memory-flush.ts#L21-L30) consequently gave zero for all three next prompts. Python treated the supplied empty sequence as a known zero-token context and added 23, 24 or 25 tokens. The two sides agree on the prompt estimate itself.

At a 64-token window, this changes admission at 24 and 25 tokens. The same distinction affects stale, unconfirmed and invalid totals, for five admission differences in addition to three projection differences. The invalid total belongs to the invalid-input group in the raw data. Combined with the 15 direct malformed numeric differences, three date differences and one recovery difference, this accounts for every observed discrepancy.

This is a host input boundary. Treating a failed read as an empty event list can initiate maintenance using the new prompt alone. Compare an actual empty store, a healthy nonempty store and a forced read failure independently before applying this result to deployed sessions. These observations do not establish any storage defect or lost data.

## Reproduce

Use a clean OpenClaw checkout at `ba32dcf00fb71074f3e8bac94d14c1cb009430a0` with its frozen pnpm development dependencies installed. Use the locked SDK environment, Python 3.12.14 and Node 24.22.1. On Linux the replay sets a private temporary home, an English 24-hour locale and a Honolulu host clock. It checks both source identities, the source pnpm lock and the selected runtime. It imports the checkout directly without adding a spec or editing tracked code.

```sh
python -m audit.flush.replay --reference "$UPSTREAM" --node "$(command -v node)" \
  --output .audit/flush/replay.json
```

The command returns 1 after writing evidence when there is any difference. An execution error raises an exception. Inspect the output file and trace before interpreting exit status. Driver hashes tie the observations to the replay implementation. A later SDK commit changes provenance even if its product tree remains the same.

The equality check preserves Boolean and numeric types and compares each projected field exactly. Non-finite values use a tagged object to survive strict JSON transport. Invalid low-level inputs retain the exception type and message. Compare the observed values separately when changing environment or checking a later SDK revision.

```sh
python - <<'PY'
import json
from pathlib import Path

baseline = json.loads(Path("audit/flush/observations.json").read_bytes())
run = json.loads(Path(".audit/flush/replay.json").read_bytes())
for field in ("reference", "pnpmLockSha256", "drivers", "hostTimezone", "locale",
              "pythonVersion", "noStoreDiagnostic", "observations"):
    assert baseline[field] == run[field], field
for field in ("tree", "comparisonTree"):
    assert baseline["sdk"][field] == run["sdk"][field], field
PY
```
