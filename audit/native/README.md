# Native OpenClaw memory-core tests

The [recorded run](results.json) uses the actual [OpenClaw release](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) on Linux x64. It checks the reference's own tests. A passing native test supplies no Python assertion and contributes no paired observation to the [source comparisons](../probes/README.md).

| Batch | Files | Tests | Passed | Failed | Skipped or pending | Todo | Exit |
|---|---:|---:|---:|---:|---:|---:|---:|
| initial | 4 | 73 | 73 | 0 | 0 | 0 | 0 |
| primary | 32 | 336 | 336 | 0 | 0 | 0 | 0 |
| privacy | 15 | 169 | 169 | 0 | 0 | 0 | 0 |
| lifecycle-extra | 10 | 110 | 109 | 0 | 1 | 0 | 0 |
| Total | 61 | 688 | 687 | 0 | 1 | 0 | |

The run selected 61 of 207 tracked test files. The 146 unscheduled files are listed in `notRun`. Upstream emitted plugin SDK deprecation warnings during the run.

## Selection and boundaries

The selection starts with hybrid retrieval, the tool surface, Forget and short-term recording. The primary group adds ranking, embeddings, sessions, curation, Dreaming, standing intents and storage. The privacy group adds visibility, redaction, file watchers and local indexing. The ten additional files in `lifecycle-extra` cover consolidation, phase sweeps, repair, startup ordering, durable memory writes, session ingestion and backfill. The group draws only from files absent from the first three batches. [Vitest's extension database worker configuration](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/test/vitest/vitest.extension-database-workers.config.ts) selects this extension explicitly. The regular extension catch-all excludes it. The official config keeps file isolation, the forks pool and the extension setup. No source files, assertions or upstream fixtures were modified. Any mocks, fake timers and synthetic stores supplied by the tests remain in place.

The denominator is the set of tracked `*.test.ts` files under `extensions/memory-core/` in that commit. Files outside the extension, including the memory host SDK, are outside this count. Only tests in the recorded files enter the assertion counts. Unscheduled files have no observed status. The selection excludes the separate PostgreSQL and end-to-end lanes. No database connection or provider credential was supplied. Local fixtures may start workers and loopback services. Vitest ran with a temporary home, temporary state and scratch directories, UTC and an environment allowlist. This isolates host configuration without enforcing network isolation.

The [non-directory symlink case](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-memory-write.test.ts#L107) requires Bun on a non-Windows platform. Node skipped it. The evidence records it in the pending total and preserves its individual skipped status. Read-only parent and partial-write recovery tests ran as a non-root user. Running as root changes that file's case set.

## Regression checks to carry into paired tests

| Pinned native test | Observable condition |
|---|---|
| [Ranked prefixes](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-monotonicity.test.ts#L29) | Compare exact partial counts and order in both ordinary and project-aware searches. |
| [Session exclusions](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-session-exclusions.test.ts#L15) | Apply 33,000 path exclusions before limiting lexical and vector results. Preserve memory hits with the same path. |
| [Vector fallback](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-search-vector.test.ts#L588) | Check whether filtering hides valid neighbors beyond a capped KNN lookup. |
| [Batch splitting](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/manager-embedding-policy.test.ts#L499) | Use the numeric item cap from a provider. Compare the request trace in [embedding-split](../probes/findings.md#embedding-split-2-of-3-differ-p1). |
| [Recall evidence](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.citations.test.ts#L104) | Store only surfaced evidence and preserve its original text before adding citations. |
| [Cross-agent visibility](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-search-visibility.cross-agent.test.ts#L58) | Reject out-of-scope session keys returned from a shared store. |
| [Promotion gates](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/redaction-product-boundaries.test.ts#L31) | Keep contaminated and untrusted material out of durable memory. |
| [Intent concurrency](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/standing-intents.async.test.ts#L615) | Serialize matching within the transaction that spends the firing allowance. |
| [Interrupted rewrites](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-forget.test.ts#L191) | Preserve the original file when a rewrite fails. Check unrelated content separately in the [deletion review](../reviews/deletion.json). |
| [Project isolation](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-consolidation-projects.test.ts#L97) | Reject cross-project merges even when the individual group passes complete. |
| [Concurrent consolidation](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-consolidation.test.ts#L482) | Recheck the stored trust state after the model call. Discard a downgraded candidate. |
| [Checkpoint progress](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-phases.test.ts#L944) | Drain more than 80 unseen transcript messages across sweeps with an unchanged source file. |
| [Archive recovery](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/dreaming-repair.test.ts#L149) | Roll back interrupted pruning, then let nightly repair complete the operation. Compare [LIFE-002](../reviews/lifecycle.json). |
| [Content identity](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-ingestion.test.ts#L76) | Detect a changed backfill source even when its size and modification time match. |
| [Backfill and Forget](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-backfill.test.ts#L98) | Keep forgotten sessions out of a later backfill apply. |
| [Legacy rollback](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/session-backfill.test.ts#L570) | Handle previously staged entries that lack a rewind journal. |
| [In-place restoration](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/short-term-promotion-memory-write.test.ts#L149) | Recover the original bytes across short writes after the in-place write fails. |

## CI replay

Use a trusted non-root Linux runner with Python 3, Bash, Git, jq, Node 24.22.1 and pnpm 12.15.0. Use an isolated job without application secrets. Start at the audit repository root. Set `OPENCLAW_SOURCE` to an independent clean checkout at the pinned commit. The job installs the upstream frozen workspace with lifecycle scripts disabled. Keep the source checkout disposable. Vitest may use ignored dependency caches.

```bash
set -euo pipefail
manifest="$PWD/audit/native/results.json"
out="$(mktemp -d)"
node="$(command -v node)"
test "$(id -u)" -ne 0
test "$("$node" --version)" = v24.22.1
test "$(pnpm --version)" = 12.15.0
cd "$OPENCLAW_SOURCE"
test "$(git rev-parse HEAD)" = "$(jq -r '.reference.commit' "$manifest")"
test -z "$(git status --porcelain)"
pnpm install --frozen-lockfile --ignore-scripts
test -z "$(git status --porcelain)"
printf 'Reports in %s\n' "$out"
failed=0
for batch in $(jq -r '.batches[].id' "$manifest"); do
  mapfile -t files < <(jq -r --arg id "$batch" '.batches[] | select(.id == $id) | .files[].path' "$manifest")
  test "${#files[@]}" -gt 0
  home="$(mktemp -d "$out/home.XXXXXX")"
  mkdir -p "$home/tmp"
  report="$out/$batch.results.json"
  env -i HOME="$home" TMPDIR="$home/tmp" OPENCLAW_STATE_DIR="$home/state" \
    PATH="$(dirname "$node"):/usr/bin:/bin" CI=1 LANG=C.UTF-8 TZ=UTC \
    "$node" node_modules/vitest/vitest.mjs run \
      --config test/vitest/vitest.extension-database-workers.config.ts \
      --maxWorkers=2 --no-cache --no-passWithNoTests \
      --reporter=default --reporter=json --outputFile.json="$report" \
      "${files[@]}" || failed=1
  test -s "$report"
  jq -e --argjson count "${#files[@]}" '
    .success and .numFailedTests == 0 and .numTotalTests > 0 and
    (.testResults | length == $count)
  ' "$report" >/dev/null || failed=1
  diff -u <(printf '%s\n' "${files[@]}" | LC_ALL=C sort) \
    <(jq -r --arg base "$PWD/" '.testResults[].name | ltrimstr($base)' "$report" | LC_ALL=C sort)
  python3 - "$manifest" "$batch" "$report" <<'PYTHON' || failed=1
import hashlib
import json
from pathlib import Path
import sys

manifest, batch, report = sys.argv[1:]
expected = next(b for b in json.loads(Path(manifest).read_bytes())["batches"] if b["id"] == batch)
rows = []
for file in json.loads(Path(report).read_bytes())["testResults"]:
    path = str(Path(file["name"]).relative_to(Path.cwd()))
    for case in file["assertionResults"]:
        rows.append([path, case["fullName"], case["status"]])
encoded = json.dumps(sorted(rows), ensure_ascii=True, separators=(",", ":")).encode("ascii")
if hashlib.sha256(encoded).hexdigest() != expected["casesSha256"]:
    raise SystemExit(f"Review changed test names, counts or statuses in {batch}")
PYTHON
  test -z "$(git status --porcelain)"
done
exit "$failed"
```

Inspect failed, pending and unhandled errors before updating the evidence. Preserve the JSON reports as short-lived CI artifacts with restricted access if needed. They contain machine paths. The committed summary avoids those paths and transient timings. File-level counts come from each report's `testResults[].assertionResults`. Vitest also counts nested suites, so its suite count cannot serve as a file count. Each batch digest covers the sorted arrays of relative file path, full test title and observed status encoded with Python `json.dumps(rows, ensure_ascii=True, separators=(",", ":"))` and hashed with SHA-256. Compare results only at the recorded source identity. Any upgrade requires a new selection review and native run.
