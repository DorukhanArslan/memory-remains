# OpenClaw memory compatibility engineering

Start with the [December closeout](reviews/closeout.md), the [current 71 source reviews](reviews/README.md) and the [original assessment](STATUS.md). The accepted target is the [project reference](../equivalence/reference.json). The [other frozen sources](references.json) remain independent comparisons. The audit runs from this repository and writes under `.audit/` by default. The SDK does not import this package. Nothing here edits the accepted target or installs audit tooling in the SDK distribution.

The [SDK responsibility review at 168ac0b4](reviews/sdk-roles-168ac0b4/README.md) links each of the 3,565 measured Python definitions to a counterpart, an SDK extension or an open question. It is a historical supplement to the formal mapping register.

## Clean installation and primary comparison

Use a clean trusted Git checkout. Retain the full SDK history for the historical studies. Use Python 3.12.14, uv, Node 24 and npm. The initial source scans used Node 24.19.0. Native validation used the release runtime 24.22.1. Each run records its actual versions. Linux with SQLite FTS5 is the tested platform. File locks, symlinks, case sensitivity, Node permission flags, native providers and SQLite builds need platform-specific tests elsewhere.

```sh
uv sync --frozen
npm ci --ignore-scripts --prefix audit
npm ci --ignore-scripts --prefix audit/probes
uv run --frozen python -m audit check
uv run --frozen pytest -q audit/tests audit/history audit/automatic audit/surface audit/heartbeat
uv run --frozen python -m audit.history.check_cases
uv run --frozen python -m audit fetch --target pinned
uv run --frozen python -m audit compare --out .audit/primary
uv run --frozen python -m audit verify .audit/primary
```

The fetch command checks the Git commit, tree, tag object and official npm tarball integrity. It prints the source path. The first run needs GitHub and npm access unless the exact sources and archives are already available. Supply `--upstream /path/to/pin` and optionally `--archive /path/to/openclaw-2026.12.4.tgz`. Supplied release checkouts need the annotated tag object. Fetch the tag explicitly in a separate checkout if it is absent. Leave local work alone. Measured SDK inputs must be clean. A source tree changing during the run invalidates it.

## Full execution and retained evidence

```sh
uv run --frozen python -m audit full --out .audit/full
uv run --frozen python -m audit verify .audit/full
uv run --frozen python -m audit.archive --help
```

Use separate shell invocations for a nonzero comparison and its verification. The archived first full run returned **5** because 82 main inputs had no runnable export. Its primary comparison recorded 56 open differences. A successful integrity verification reports the original verdict unchanged. The full command compares all selected symbols for pin, stable and main, verifies the two release packages, and executes all scheduled paired inputs separately. Supply `--stable /path/to/stable --main /path/to/main` to use existing exact checkouts. The aliases `stable` and `main` are frozen. `latest` and `live-main` consult the network. A distinct trusted tag passed to `full --reference` adds a candidate to the frozen comparison.

To preserve a compact snapshot, run `uv run --frozen python -m audit.archive .audit/full --out .audit/snapshot`. Copy approved snapshots into a **new** dated directory under `audit/baseline/` during review. The initial review retained the [mapping manifest](baseline/initial/mappings.json.gz) and [evidence](baseline/initial/evidence.json.gz). Use `gzip -dc` or `audit.sources.read`. Keep the entire sealed run outside Git for incremental reuse, including `manifest.json`. Hashes detect accidental changes. Use trusted archives and trusted source repositories. Neither a digest nor a Node permission flag authenticates a contributor. Keep real profiles, tokens and provider credentials out of the runner.

### Separate release and state checks

The full command covers the portable 34-contract catalog and the independent byte-retention invariants. Recorded supplements are labelled as historical. These larger checks have their own dependencies and must be rerun when relevant. They include writes to synthetic workspaces and, in some cases, temporary test files in a disposable upstream checkout. Do not run these in the same checkout as a concurrent source verification.

| Check | Instructions | Interpretation |
|---|---|---|
| Project tests | `uv run --frozen pytest -q -rs --ignore=tests/equivalence` | Offline SDK checks. Inspect every skip. |
| Existing comparison and archived fixtures | [History](history/README.md) and [release configuration](../equivalence/targets/current/coverage.py) | Official package, release Node and installed frozen upstream dependencies. Retain raw observations, run all nine groups and inspect pytest collection. |
| Native OpenClaw suites | [Native checks](native/README.md) | Measures upstream's own assertions. |
| Loader and stateful recall | [Probe instructions](probes/README.md) | Verify the import strategy against original ESM imports. Record pre-projection values separately. |
| Search, SQLite and recovery | [Search](reviews/search.md), [provider restarts](provider/README.md) | Compare returned identities, order, calls and stored vectors. |
| Lifecycle and session isolation | [Lifecycle](reviews/lifecycle.md), [automatic sweeps](automatic/README.md), [privacy](privacy/README.md) | Inspect bytes, visibility, durable records and observer payloads. |
| Host integrations | [Bootstrap](reviews/host.md), [flush](flush/README.md), [heartbeat](heartbeat/README.md) | Fault injection and the real preflight runner with a controlled clock. |
| Evolution | [Three-reference history](evolution/README.md) | Reproduce Git attribution, deletion, snippet windows, retries and read-only migration selection. |

The release command in [the existing workflow](../.github/workflows/) remains a separate gate. Follow its setup for the official package runtime. A passing project test that asserts a historical constant is weaker evidence for the current contract than a paired response. Never combine these different denominators.

## Architecture and evidence

1. [Sources](sources.py) resolves frozen or published identities. The source cache uses Git trees, parser and lock hashes and runtime versions. A missing or corrupt checksum triggers a rebuild. Inventory reads tracked regular files without executing project modules.
2. The [inventory](inventory.md) uses the TypeScript compiler and Python AST. Read its scope selectors, omissions and lexical call graph limitations before interpreting a count. [Structural comparisons](traits.md) expose parameters, constants, branches, side effects and error paths. A name hint stays unverified.
3. [Mappings](model.py) resolve [review anchors](reviews/), [manually reviewed links](links.json), [test links](test-pairs.md) and [probe contracts](probes/catalog.py). Each unbound production endpoint gets its own durable disposition. The [SDK surface](surface/README.md) is a separate export analysis. A declaration can appear in several contracts.
4. [Impact](impact.py) traverses imports in both versions, reverse consumers, direct callees and cycles. A dependency fingerprint includes raw file and dependency identities, reachable import components and direct caller bytes. Signature, body and normalized syntax hashes support triage. Removed plus added signatures with similar bodies remain rename candidates.
5. [Execution](engine.py) compares independent Python and TypeScript outputs on shared inputs. See [exact normalization and exclusions](probes/README.md). [Guards](guards.py) check preview, application and repetition against an independent retention requirement. A match with faulty upstream behavior can still violate this requirement.
6. [Reports](reports.py) produce Markdown, JSON and a local [dashboard template](dashboard.html). Open the generated `dashboard.html` in a browser. Keep the siblings for supplemental evidence links. No web server, analytics or external asset service is needed. Links to exact source revisions use GitHub.

### Status policy

| Status | Admission rule |
|---|---|
| VERIFIED_EQUIVALENT | Reserved for an explicit complete contract with justified coverage of all observable branches, failure and state boundaries, environmental assumptions and independent review. No initial award. |
| EQUIVALENT_WITHIN_TESTED_SCOPE | Every scheduled input for this contract produced a comparable equal output. Only the documented projection and cases are covered. |
| STATICALLY_MATCHED | Reviewed code implements the named responsibility under the recorded assumptions. Shared defects can qualify. |
| PARTIAL | Some responsibilities exist and a concrete missing path or semantic boundary is identified. |
| BEHAVIORAL_MISMATCH | A reachable difference is identified by a source trace or an executed pair. Inspect the method and raw evidence to tell them apart. |
| MISSING | Manual review found no implementation of the specified operation in the measured SDK. Related helpers can still exist. |
| INTENTIONAL_DEVIATION | An attributable existing decision covers the exact difference. A proposed exception cannot earn this status. |
| PYTHON_EXTENSION | SDK-specific behavior is identified and its product value is recorded independently of compatibility. |
| HOST_RESPONSIBILITY | A caller or host must supply the capability, context or policy. Integration remains to be tested. |
| OUT_OF_SCOPE | A documented exclusion outside the selected contract. Platform, vendor and verification declarations are also identified by inventory role. |
| UNVERIFIED | Evidence is absent, ambiguous, stale or too limited for the preceding classifications. |

Evidence progresses from syntax and graph hints through manual source inspection, single-runtime tests, paired helpers, generated boundary cases, production calls and stateful replays. Independent reproductions, controlled concurrency, interrupted writes and restart tests have different failure models. Check each method. Do not infer a production observation from a helper. Source reviews can reference separately executed measurements. Record branches reached, excluded classes and reproduction constraints in each review and adapter description. Severity follows expected user impact. P0 covers destructive loss and comparable critical risks. P1 covers serious retrieval, privacy and durability failures. P2 covers bounded differences or incomplete integrations. P3 covers low-impact or diagnostic issues. Severity does not imply likelihood or a decision to adopt.

### Reading the files and metrics

The [behavior register](scope.json) keeps 338 individual responsibilities in 14 domains. The generated `scope.md` and the Scope view show reference IDs, relevant evidence files and follow-up work. A link can identify an adjacent branch or an integration boundary. No topic earns a claim of complete coverage by association.

`report.json` joins source identities, runtime and contract hashes, decision registry, reviews, observation classifications, change counts, module records and metrics. The tuple of run ID plus mapping ID identifies a record. Follow `mappings.json` endpoints into `upstream.json.gz` and `python.json.gz` by qualified ID, then use the symbol's file to read import edges, source and dependency hashes. Use `contracts` and `evidence` to find inputs in `observations.json`. Human review IDs key into `report.findings`. LINK IDs resolve in [links.json](links.json). `tests.json` is a definition-level crosswalk. `traits.json` never awards verification. The separate `missing.json`, `partial.json`, `python-extensions.json` and `unresolved.json` are views of the same manifest.

The report publishes each numerator, denominator, unit, evidence file and exclusion. Divide the first by the second only for a nonzero denominator. All measures are unweighted. Inventory dispositions use the selected callable population. Mapping coverage requires an explicit non-stale bilateral responsibility link. Unverified upstream counts units with no classified review or tested contract. Units with a limited review can still contain unverified branches. Contract coverage uses bound units. Complete sampled agreement counts contracts. Differential agreement counts inputs, including unavailable cases in the denominator. Status fractions use review, link and contract **records** excluding generated inventory placeholders. These records overlap. They cannot estimate a population defect rate. Branch coverage records Python coverage.py edges on the stated revision only. Test mapping counts definition links, including partial analogues, independently of execution. Adoption counts formal decisions among reviewed change groups. Changes outside that sample have no assumed adoption. Each upgrade projection uses the original mapping vocabulary, so new stable-only symbols need additional review.

### Outcomes and CI

| Exit | Meaning |
|---|---|
| 0 | Valid utility operation or completed observation set. `OPEN_FINDINGS` preserves known unresolved differences. The PR gate can return zero for an explicitly warned source review. |
| 1 | Changed discrepancy, independent safety regression or candidate divergence. Inspect the JSON result before attribution. |
| 2 | Invalid source identity, registry, frozen fixture, evidence or mapping. |
| 3 | Infrastructure or oracle execution failure. |
| 4 | Missing dependency, input or executable. |
| 5 | Incomplete candidate, skipped or missing evidence, inconsistent inputs or outstanding source review. |

`OPEN` requires the exact registered mismatch hash. `REGRESSION` is a new or changed discrepancy relative to that register, including a candidate-only change in a candidate file. `RECHECK_RESOLUTION` requires manual review. `NO_VERDICT` identifies incomparable version cases. `KNOWN_UNSAFE` remains actionable. Missing data has no favorable verdict. The approved historical masking difference lives in the separate release data. The decision registry never suppresses a comparison. The [SEARCH-007 decision](reviews/search-007.md) keeps the reviewed default worker guidance open and restores regression detection for the original provider diagnosis.

[GitHub Actions](../.github/workflows/audit-memory.yml) has read-only repository permissions. Pull requests validate contracts and collection, run tooling tests, inspect Python changes and execute the pinned catalog. Changed coverage or unreviewed product additions appear in `product-changes.json`. Broken anchors and new mismatches fail. A weekly job resolves new sources and statically compares candidates without running candidate code. A manual full audit accepts a trusted reference. It can fail while still producing useful evidence. Inspect the job summary and download the 30-day artifact before retention expires. Archive reviewed runs separately. Never auto-approve an upgrade from CI.

### Compare a pull request with its actual base

The workflow tests GitHub’s proposed merge and replays the **same pinned inputs** against a clean export of its first parent. GitHub may regenerate the merge after the base advances. With both event arguments, the checkout must have exactly two parents. The second must be the event head and the first must contain the event base in its history. The replay always uses the first parent. An unrelated base, an older checkout, an unavailable history or a different head stops the run. Without `--pr-head`, `--pr-base` must equal the first parent. To reproduce the pair from a local merge checkout with both parents available, choose a new output directory and run the following commands.

~~~sh
base=$(git rev-parse HEAD^1)
uv run --frozen python -m audit compare --gate --fresh --pr-base "$base" --out .audit/pair
uv run --frozen python -m audit verify .audit/pair
~~~

The original comparison remains in `result`, `classification` and `frozenGateExit`. The PR result is recorded separately in `pullRequest` and `pullRequestExit`. The [base replay](pr_gate.py) rejects missing cases, changed inputs, an unavailable oracle and mismatched reference observations. A newly changed discrepancy or a return to a historical mismatch after a repair fails the PR. The independent deletion controls also run in both SDK versions. A new unsafe result fails even if its text appeared in the old register.

An existing unresolved discrepancy can be unchanged across the PR even when its current value differs from the original frozen value. In this case the case ID must already be registered, both observations must agree exactly on their full compared data, and the workflow annotates the historical failure. Review the two SDK outputs in `base-replay.json` and `observations.json`. The classification remains open for a product decision. The strict comparison without `--pr-base` and a full audit still return the original failing result. No command approves a deviation or edits frozen evidence.

## Maintenance, invalidation and upgrades

1. Run `uv run --frozen python -m audit discover`. Save exact identities and the previous sealed run. Resolve an official release with `fetch --target latest`. Pin the returned tag in subsequent commands so a moving release cannot change halfway through review. Check tag, tree, package integrity and the upstream package manager lock. Use a separate trusted installation for the native probes.
2. Use `diff --from pinned --to latest` for a static impact report on the new candidate, or `monitor` for current release and main together. The primary catalog still runs against the trusted reference. Examine the file and symbol changes, signature changes, possible moves, affected links, callers, dynamic imports and scheduled replays in the pair JSON. Compare Git history and version-specific changes separately. Removal is a decision point. Check retained data and host obligations before considering any cleanup.
3. Recheck both sources incrementally. The following uses the first completed run and a new directory per operation.

```sh
uv run --frozen python -m audit incremental --previous .audit/full --out .audit/recheck
uv run --frozen python -m audit upgrade --target latest --previous .audit/full --out .audit/new-release
uv run --frozen python -m audit verify .audit/new-release
```

4. The planner marks a contract eligible only when its dependencies permit it. Actual reuse is stricter. The **entire primary set** must have valid hashes, complete comparison results and identical measured source, reference tree, runtime, lock, tooling, normalizer, catalog and input identities. A failed candidate can never supply primary results. The deletion checks always replay. The candidate set runs from scratch. Uncertain dependencies, changed fixtures, environment changes and even possible formatting edits can trigger extra work. Use `--fresh` to force execution. Static reviews expire on measured source changes. The repeated work trades speed for avoiding a false claim of equivalence.
5. Review `versionCases` for newly diverging, newly aligned, changed and incomparable results. Check comments, SQL, migrations, prompts, defaults, aliases, validation and error paths. Read pre-projection values. Re-run state, release and concurrency checks for affected areas. If the oracle fails, inspect errors, versioned exports and dependency identity first. Keep the failure and generate a new run after repairing the adapter. Never substitute the previous output.
6. Preserve curated mapping IDs when files move. Update qualified endpoints and line anchors together. Represent splits and merges by listing all corresponding endpoints. Keep deleted identities in the previous snapshot. Require a reviewed disposition and a separate migration decision. [Mapping notes](mappings-notes.md) explain the initial sample. Add test analogues to [test-pairs.json](test-pairs.json) only after inspecting both assertions.
7. Add a contract in [catalog.py](probes/catalog.py), shared input in [fixtures.py](probes/fixtures.py), independent calls in [oracle.cjs](probes/oracle.cjs) and [python_side.py](probes/python_side.py), and tests for valid, malformed, unavailable and failure paths. Document any projection in the probe guide. Keep raw data. Lock a new case only after reviewing the observed input and pinned output. Preserve old IDs when adding harder cases. Keep exact open differences in [open.json](baseline/open.json) separate from [deviations](deviations.json).
8. Copy the review schema from an adjacent record. Include reproduction, affected tests, severity, confidence, remediation and remaining uncertainty. Validate with `check` and a fresh comparison. Start any proposed deviation as `PROPOSED` or `NEEDS_REVIEW`. Require an attributable decision for `APPROVED`, `REJECTED` or `SUPERSEDED`. Reassess affected mappings, inputs and revisions. Never decide that improved protection alone authorizes a deviation.
9. Assign adoption, retention, optional implementation or deferral per change. Implement approved product work separately. Re-run the full checks and retain both snapshots. A maintainer must explicitly approve a new reference, contracts, test mappings, decisions and frozen source, input, oracle and open-observation hashes as a coherent change. Moving the reference without its reviewed register fails. Preserve the old decisions and evidence. Resolve a prior finding only with new evidence or a documented decision.

If a run stops, inspect `progress.json`, the last completed stage and the captured error. Preserve the incomplete directory. Correct missing dependencies or invalid inputs. Resume into a new directory with the same exact source identities, using the last **sealed** run for `--previous`. Cached inventories are reusable. Unsealed observations are never a baseline. Use the [status record](STATUS.md) for pending manual work and unresolved decisions.
