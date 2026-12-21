# Upstream test crosswalk

[Reviewed bindings](test-pairs.json) connect individual upstream test definitions to existing Python test definitions. The source baseline is [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) and [the merged SDK](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd). These are test design observations. Runtime results belong in separate execution evidence.

## Reading the evidence

The unit is one syntactically identified upstream test definition, including an entire parameter table when a single `it.each` owns it. Discovery recognizes literal test, suite and describe calls plus Python test methods and functions. Conditional execution, parametrization, fixture skips and generated tests can change runner counts. The full inventory retains callbacks and declarations outside the selected denominator. See [inventory.md](inventory.md) for scope rules.

The initial sample prioritizes tool contracts, retrieval, session visibility, storage, provider failure, recall, promotion, deletion, reminders, bootstrap and flush. It contains 122 definitions from the core extension tree and 20 from host integration. Selection was based on impact and comparable observables. Extrapolating its distribution to unaudited tests would be unsound.

| Disposition | Definitions | Interpretation |
| --- | ---: | --- |
| partial | 121 | At least one common behavior was examined. The rationale identifies a missing input, assertion, operation, ordering, environment or boundary. Some rows link paired probes that cover only part of the contract. |
| python-only | 10 | Python asserts the main observable independently. No invocation of the upstream owner is established by this binding. |
| paired | 7 | A shared-input harness compares the central observable on both implementations. See each reason for differences in scope. This label alone confers no passing result. |
| missing | 4 | No corresponding SDK test was found for this specific capability. The empty Python list is deliberate. |
| stale | 0 | Reserved for a directly evidenced conflict with current upstream behavior. A weaker assertion alone belongs in partial. |
| unresolved | See run | Generated in the run's `tests.json` for all other selected test definitions. No match or absence has been established. |

The 142 reviewed definitions include 138 with at least one counterpart and 141 distinct Python test functions in total. Count bindings, reviewed gaps, paired harnesses and runtime outcomes separately. The number of reviewed definitions here has no relationship to the legacy 128-condition assessment.

## Material blind spots

* [Tool schema](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.test.ts#L77) tests combine `limit`, snake-case aliases, explicit camel-case values and invalid caps. [Factory assertions](../tests/unit/test_search_factory.py#L39) omit the alternative cap. Checking the description against its own generated definition also fails to protect the instruction against repeated recall.
* [Hybrid overlap](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/hybrid.test.ts#L372) uses higher keyword than vector confidence. [The parity fixture](../tests/parity/test_search_algorithms.py#L22) reverses this relationship. It cannot catch a missing cap on keyword credit. Another [metadata assertion](../tests/unit/test_hybrid_scoring.py#L46) uses identical snippet text, so either snippet source would pass that check.
* [Session tests](../tests/integration/test_session_visibility_source.py#L17) compare visible paths for private anchors, shared aliases and reset archives. A deleted archive belonging to another conversation and a peer with an identical stem under explicitly allowed inter-agent access require separate replay.
* [Media discovery](../tests/unit/test_storage_boundaries.py#L82) lists an image under a configured extra root. It never observes provider input bytes, audio embeddings, index state or public retrieval. The [native case](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory/index.test.ts#L850) does. A separate [CJK comparison](../tests/integration/test_cjk_retrieval_source.py#L27) contrasts the optional upstream tokenizer with Python's default mode.
* [Promotion scoring](../tests/unit/test_promotion_ranking_options.py#L180) tests inclusion at a boundary derived by Python itself. A changed score formula can leave this test green. [Dangling signal repair](../tests/unit/test_short_term_repair_versions.py#L64) contains a constant true branch and a dead alternate expectation. Preserve the historical record and replay the unrelated-signal case before revising expectations.
* [Workspace integration](../tests/integration/test_bootstrap_workspace_source.py#L117) deliberately checks the visibility of truncated private entries separately on both owners. The equal-output loop excludes this security difference. Preserve filtering before truncation.

## Reproduce the focused check

Run the following from the repository root with the project's development environment. An offline sample run on Python 3.12.14 with the native checkout variable unset produced 200 passes and 13 skips across pytest parameters. Each skip explicitly required the native checkout. These counts are independent of the release suite, which can run the same tests with pinned Node and the prepared oracle. A test that skips after making Python assertions still counts as skipped.

```sh
python - <<'PY'
import json
from pathlib import Path
import subprocess
import sys

pairs = json.loads(Path("audit/test-pairs.json").read_text())
ids = sorted({target.replace("#", "::") for row in pairs for target in row["python"]})
subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", *ids], check=True)
PY
```

The [release case index](history/release-cases.json) includes all 13 oracle-dependent cases in this selection. Twelve invoke both runtimes within one test. The interrupted-promotion test runs separate SDK and OpenClaw parameters against the same expectations. Only its OpenClaw parameter skipped offline. Check both parameters before treating a successful recovery as corroborated.

For native replay set `OPENCLAW_ORACLE_REPO` to an isolated prepared checkout matching [the lock](../equivalence/reference.json) and put its release Node first on PATH. Integration probes temporarily install a test module in the source tree. Run serially with respect to source identity checks. Keep the result, including skipped and failed cases, with its runtime and revision information.

## Maintaining bindings

1. Read the upstream setup, trigger, assertions and teardown. Find the corresponding Python production boundary and inspect assertions directly. Search hits alone are insufficient.
2. Copy keys from the compressed inventories into [test-pairs.json](test-pairs.json). Keep one upstream ID per entry and list every necessary Python ID. Use an empty list only for a reviewed missing case.
3. Explain exact overlap and any residual gap in `reason`. For paired coverage name the tested projection and the environmental requirement. Record newly observed behavioral differences separately as findings.
4. Run the audit tests and `python -m audit compare`. Inspect the resulting `tests.json`, especially unresolved definitions. Reinspect moved cases, edited expectations, fixture changes and changed callers on both sides. A surviving identifier cannot certify a surviving assertion.
5. Review unresolved privacy, recovery, background publication, dynamic provider and optional backend cases first. Route remaining families in module order, recording exclusions and prerequisites explicitly. Regenerate the measurement table when the accepted source or reviewed sample changes.
