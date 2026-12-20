# Validation log

Measurements below refer to the [frozen revisions](../STATUS.md). Validation runs with different scopes overlap. None of the totals should be added. The official SDK workspace and accepted reference were unchanged.

## Primary tooling

| Exercise | Observed result |
|---|---|
| `python -m audit fetch --target pinned` | Downloaded an isolated checkout and verified the published annotated tag, commit, tree and release archive. |
| Full run `2026-12-19T221718Z-d51d9a60-ba32dcf0` | Both official tarballs matched integrity. Fresh pin observations matched the preceding run. Primary had 284 matches and 56 open observations. Exit 5 recorded 82 missing-module errors on main. |
| Verify | Recomputed manifest hashes, mapping coverage, primary and candidate classifications and case transitions. Original incomplete verdict preserved. |
| Incremental run `2026-12-19T221818Z-d51d9a60-ba32dcf0` | Used the automatically acquired checkout and the preceding sealed run. All 340 primary results reused. Fifteen deletion checks executed afresh. Primary verdict OPEN_FINDINGS, exit 0. |
| Stable upgrade `2026-12-19T221841Z-d51d9a60-ba32dcf0` | Primary results reused, stable replayed from scratch. Exit 1 identified 24 changed discrepancies against the original register. Verification preserved CANDIDATE_DIFFERENCE. |
| [Mutation in a separate checkout](mutation.json) | A one-case adapter change kept both product fingerprints equal and changed the tooling fingerprint. No reuse. All 34 contracts scheduled. Exactly one new mismatch, 283 unchanged matches and 56 prior differences. Exit 1. |
| Negative fixtures | Controlled threshold, default, weight, alias, SQL, prompt, error, signature, call, transitive import, cycle, deletion, relocation, runtime, fixture and normalization changes. Corrupt cache, invalid deviation, duplicate IDs, failed and unavailable oracle, changed pinned input, altered oracle projection and missing test bindings detected. |
| Clean checkout | A local validation commit `a233530014337993ff46a296ac2736279bf935fd` included the then-current audit files over the same product. uv 0.9.18, Python 3.12.14, Node 24.22.1 and both npm lockfiles installed from scratch. 103 tooling tests and 303 subtests passed. All 92 release IDs collected without drift. The PR command returned OPEN_FINDINGS with the same counts, zero changed production units and zero stale or unresolved anchors. Integrity verification passed and Git stayed clean. This temporary commit is outside the delivery branch. |

The final repository run of `python -m pytest -q audit` passed 106 tests and 303 subtests, including the added historical archive checks. Ruff checks and formatting, project naming, the registered 92-case selection and local Markdown link checks passed. All staged files and final generated report sets were scanned, including decompressed JSON. Historical technical inputs remain encoded. The synthetic paths in the archived discovery cases are part of the fixtures.

GitHub Actions itself was not dispatched. The read-only [workflow](../../.github/workflows/audit-memory.yml) passed local actionlint. It uses the project's existing pinned actions. Remote runner availability, network behavior, summaries, upload and retention have not been observed on GitHub. The first full run used Node 24.19.0 and uv 0.12.19. The independent PR check used the workflow runtime. Their source pairs agree.

## Independent tests

The offline command used `uv run --frozen --with coverage==7.13.4 coverage run --branch --source memory_remains -m pytest -q -rs --ignore=tests/equivalence`. The [per-file branch summary](coverage.json) preserves the measured revision, execution counts and missing branch counts. There were 3,809 passing and 51 skipped tests. The source-dependent checks are exercised in the focused release paths and a separate constants check. Two live service tests require optional credentials and opt-in. No external model or billing account was used.

The separate run of `tests/equivalence/test_current_target.py` and `tests/integration/test_extracted_upstream_constants.py` passed 16 cases with `OPENCLAW_ORACLE_REPO` set to the pin. The former exercises harness semantics, including mocks. The constants test reads the actual reference. A source match for a version string or a fragment of a prompt cannot establish full compatibility.

The official 54 observations were executed using the pinned production source, package and runtime. The initial broad invocation was interrupted during a slow repeated run. The retained measurement uses explicit Vitest projects, a separate execution of the release modules and a catalog check. The [release capture](../history/release.json) records 92 passes across all 37 expected modules and nine groups. The independent JUnit check matched all names and parameters, with no skips, failures or missing cases. The release group ran in 34 minutes and 40 seconds. No claim of an uninterrupted default full run is made. See [historical evidence](../history/README.md). The [native test record](../native/results.json) has 687 passing, one Bun-only skip, zero failures and 146 files outside the selected suite. That suite exercises 61 of 207 test files.

The independent historical verifier reproduced six captures byte for byte. It returned 1 because some SDK results differ from the native implementation. The [archive verification](../history/verification.json) retains the per-group identities and outcomes. An independent lifecycle run reproduced both sides and every comparison. Independent guarded workspace and privacy runs reproduced the recorded data. Hashes demonstrate repeatability within the tested boundary.

## Dashboard

Headless Chromium loaded the generated file's HTML content directly. The host browser policy restricted direct file navigation in this environment. The checks used no server, network calls or assets. Desktop and mobile screenshots were visually inspected at 1420 by 920 and 390 by 880. Checks covered search, filtering for an open case, the two P0 rows, the 76 unlinked responsibilities, sorting, pagination, version and input changes, symbol details and supplemental evidence links. No script errors appeared. Small screens retain horizontal scrolling within wide tables. A browser was not opened for the user.

The [optional browser check](../tests/browser.py) requires the Playwright Python package and Chromium in a separate test environment. With a system Chromium installation and the repository as working directory, run the following command using a new screenshot path.

```sh
python -m audit.tests.browser .audit/full --out .audit/screens --chromium /usr/bin/chromium
```

[The recorded view totals](browser.json) show the view sizes and JavaScript errors. Screenshots are derived outputs outside Git. For the full outcome see [the frozen run](initial/evidence.json.gz).
