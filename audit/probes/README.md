# Source probes

The [catalog](catalog.py) names an entry point on each side and the observed behavior. The [fixtures](fixtures.py) supply shared JSON inputs. They contain no expected upstream outputs. The [Node runner](oracle.cjs) executes the actual TypeScript implementation. The [Python adapter](python_side.py) calls the installed SDK from this checkout. See [findings](findings.md) for the initial observations and [triage](triage.json) for the proposed work.

## Run from the repository root

Use the project Python environment, Node 24 and a trusted OpenClaw checkout. The main audit commands verify source identity and preserve a manifest. Supply an existing matching checkout with `--upstream` or let the CLI obtain it. Select a fresh output directory for each run.

```sh
uv sync --frozen
npm ci --ignore-scripts --prefix audit
npm ci --ignore-scripts --prefix audit/probes
uv run --frozen python -m unittest audit.tests.test_probes
uv run --frozen python -m audit compare --out .audit/current
uv run --frozen python -m audit verify .audit/current
```

A full run also executes the same inputs against the other locked revisions. Source removal can leave it incomplete. Inspect the per-case errors in the candidate observation files.

```sh
uv run --frozen python -m audit full --out .audit/full-review
```

For a focused diagnosis, set `OPENCLAW_SOURCE` to a local checkout and use the following. This example verifies the lock and exits nonzero on any mismatch, including an existing open finding. The normal CLI identifies previously seen differences separately.

```sh
uv run --frozen python - <<'PY'
import json
import os
from pathlib import Path
from audit.probes import run
from audit.sources import PIN, verify

source = Path(os.environ["OPENCLAW_SOURCE"]).resolve()
verify(source, PIN)
rows = run(source, ["search-arguments", "recall-prompt"])
print(json.dumps(rows, indent=2, allow_nan=False))
raise SystemExit(int(any(row["status"] != "MATCH" for row in rows)))
PY
```

## Compare host identities

The standard audit continues to measure SDK defaults. To repeat the comparison for a host configured with `OPENCLAW_COMPAT_RUNTIME_IDENTITY`, use the verified source above and call `run(source, openclaw_compat=True)`. The flag configures the production search diagnostic helper and standing intent store. Rows from those contracts include `runtimeIdentity`. Both runs use identical inputs, upstream code and equality checks, including the nested debug fields and exact expiry in milliseconds.

For a focused comparison, pass `["search-unavailable", "intent-expiry"]` as the second argument to each call. Retain both results. The SDK intentionally gives Python recovery instructions and applies its own ISO calendar rules. See the [host settings](../../docs/host_kit.md#reminders-and-scheduled-jobs).

## Execution boundary

* Each run starts one short-lived Node process. TypeScript 5.9.3 transpiles complete selected source files into CommonJS for ES2023. A lazy loader follows real named imports through relative modules, plugin SDK facades and the OpenClaw package source tree. This avoids initializing unused gateway dependencies. Side-effect-only imports, eager module initialization order, bundler transformations and runtime gateway setup are outside this boundary. Unsupported imports used during evaluation, missing files and unexpected exceptions surface as errors. Verify new import paths against the source before relying on a new release.
* The runner exposes the private production helpers `resolveMemorySourceContract` and `parseExpiry` in memory. It leaves their bodies intact. The artifact path normalizer moved from `memory-artifact-provenance.ts` to `memory-artifact-path.ts`. The latter is used only if the old file is absent. No fallback calls an earlier revision. TypeScript input comes from the verified source checkout, never the Python port or handwritten expectations.
* The newer Forget path imports `markdown-it`. Its version and six dependencies are locked in [package-lock.json](package-lock.json). The loader checks the declared parser version and the presence of package versions and integrity strings in the upstream pnpm lock. Reconcile both locks when upgrading. The pinned December 4 probes need only the parent TypeScript installation. The Python SDK has no dependency on either npm package.
* The Node child receives UTC and a British English locale to align its 24-hour clock with the Python adapter. Flush inputs set the zone and time explicitly. The ranking generator has a private seed of 1204 and an explicit timestamp. The fixtures include Unicode escapes, fractional timestamps, invalid arguments, conflicting aliases, error branches, controlled malformed provider replies and deterministic ranking variations. They contain synthetic data only.
* The process receives no provider credentials. Node permissions restrict reads to the audit directory and the supplied checkout. They do not make untrusted code safe to execute. Run approved references in an isolated environment. Use static monitoring for unfamiliar commits.
* Missing executables, missing TypeScript or a missing checkout produce UNAVAILABLE for every requested case. Failed processes, malformed or incomplete replies, missing source, unresolved dependencies and unexpected Python failures produce ERROR. Only completed observations can produce MATCH or MISMATCH. Comparison status is independent of known findings and deviation approvals.

## Verify the loader against full imports

The [loader check](state/imports.py) repeats the pinned inputs under the release runtime with the original module graph. It compares the raw values from the isolated loader to the values returned through Node ESM and the upstream tsx dependency. The two paths use the same observation adapter. The ESM path appends the two private exports in memory through a Node load hook. No files are patched. The replay tests the import strategy for these inputs. It cannot detect a shared adapter mistake or establish agreement for an untested caller.

Use a clean trusted release checkout at `OPENCLAW_SOURCE`, with the release tag object present. Put Node 24.22.1 and pnpm 12.15.0 on PATH. The full imports execute regular upstream code with normal process permissions in a temporary home directory. This separate check needs the upstream dependencies in addition to the lightweight audit installation.

```sh
(cd "$OPENCLAW_SOURCE" && pnpm install --frozen-lockfile --ignore-scripts)
uv run --frozen python -m audit.probes.state.imports "$OPENCLAW_SOURCE"
```

The [recorded summary](state/imports.json) shows identical raw outputs on 340 inputs across 34 contracts. Pass `--raw` to retain both complete arrays. The check returns 0 on agreement, 1 on a loader difference and 2 on an execution failure. To verify a pinned CLI artifact against the recorded digest, replace the path in the example with the run directory.

```sh
uv run --frozen python - <<'PY'
import json
from pathlib import Path
from audit.probes.state.imports import digest

rows = json.loads(Path(".audit/current/observations.json").read_text())
check = json.loads(Path("audit/probes/state/imports.json").read_text())
raw = [{"id": r["id"], "value": r.get("raw", r)["upstream"]} for r in rows]
ok = all(r["status"] in {"MATCH", "MISMATCH"} for r in rows)
ok = ok and digest(raw) == check["nativeSha256"] == check["isolatedSha256"]
raise SystemExit(0 if ok else 1)
PY
```

## Observable values

The comparison is exact for JSON values. Arrays preserve order. Object keys compare by name and presence. Missing fields differ from explicit nulls, and booleans differ from numbers. JSON numbers compare numerically, with no tolerance. Strict JSON output excludes non-finite values. JSON cannot represent arbitrary object identity, JavaScript undefined properties, negative zero as a distinct identity or Map keys. These probes make no claim about those properties. Full result values are retained in `upstream` and `python`. For field projections, `raw` retains both pre-projection adapter results.

| Contract | Compared boundary | Outside this observation |
|---|---|---|
| Search arguments, definitions and recall instructions | Prepared arguments, model-visible name, description and parameters, ordered prompt lines | Tool registration, provider-specific wrappers and model compliance |
| Unavailable and corpus responses | Complete result including diagnostic text and nested metadata, ordered production-style corpus inputs | Clock expiry, late work and live provider failures |
| Citations and presentation | Citation policy and Map values in original order with full fields | Shared object identity between hits |
| Hybrid, keywords, FTS tokens and BM25 | Merged and selected ordered payloads including eligibility, complete keyword and token lists, finite rank scores | Candidate discovery, actual database queries, media, filesystem timestamps and remote index state |
| Chunks | Text, line and optional entry spans, with absent entry spans represented by null | Python record IDs and paths, upstream text hashes and embedding inputs. The adapter retains these in raw data |
| Embedding order | Real response parser against the Python OpenAI-compatible adapter with a synthetic HTTP 200 response. Two inputs, exact vectors or exception class/code and message | Network authentication and cache persistence |
| Embedding split | A deterministic request callback succeeds with the input values up to a two-item cap and throws the fixture error above it. Outputs, call lengths and completed sub-batches are compared | Timed retries and network availability |
| Session, taint and reset | Record-level attribution, message text, timestamp and reset cutoff | Archive discovery, malformed stream recovery and full authorization |
| Artifact paths | Normalized path or no tracked path. The latter maps from undefined or None to JSON null | Physical file access and permissions |
| Recall, contamination and grouping | Production predicates, claim hashes, promoted text and complete grouped entry metadata | Automatic scheduler, scoring in the live store and applied promotion |
| Dream policy | Nine common deep-policy fields listed in `GATES`. Full configuration passed through the selected plugin resolver upstream | Other phases, recovery, model settings and cron execution |
| Budget and Forget | Returned complete content, dropped dates or removal counts after array-to-set conversion for identity filters | Physical deletion, tombstones and fault recovery. See the [stateful deletion replay](../evolution/forget.py) |
| Flush | Plan and duplicate-cycle predicate. An unused Python `model=None` field is omitted from the public plan. A non-null value remains visible | Execution of a compaction turn, file writes, settlement and retry |
| Intent match and expiry | Production token matching and timestamp validation. Python creates an intent in a temporary SQLite store. Only expiration milliseconds or the validation message leave that adapter | Generated IDs, registration side effects on OpenClaw, audience selection, scheduling and delivery |

## Add a contract

1. Trace the production caller on both sides. Define the smallest observable behavior and exclusions. Add a stable key, primary targets and direct adapter dependencies in [catalog.py](catalog.py).
2. Give every input an English stable case ID and supply its JSON value in [fixtures.py](fixtures.py). Vary success, boundary and failure conditions. Keep raw technical Unicode escaped in source.
3. Use the default single-argument dispatch where possible. For other signatures, add only argument or result transport in [oracle.cjs](oracle.cjs) and [python_side.py](python_side.py). Execute the implementation being reviewed. Never synthesize the expected value in the adapter.
4. Document scope and representation changes here. Keep raw values before any projection. Add a mutation or failure test in [test_probes.py](../tests/test_probes.py).
5. Run the full CLI and inspect both outcomes. Record newly found differences with severity, decision and reproduction evidence. Updating the known-open fingerprint requires review. It cannot convert a mismatch to an agreement.

### Embedding response diagnostics

The pinned vector reader takes a caller-supplied context. Its frozen call uses `fixture`. The offline Python adapter must return the exact constant prefix `openai embeddings failed: `. The Python projection rejects any other prefix, substitutes the caller label, and retains both original values in `raw`. The complete diagnostic suffix and the machine-readable error code must match exactly. The tests check that changing a character, code or adapter label fails comparison. A live provider's model, credentials and account state are outside this comparison.

The initial observation files and mismatch hashes remain unchanged. A newly equal result still requires review. Invalid type, shape or order must fail before publication even when an upstream helper accepts a size that the local index cannot store.
