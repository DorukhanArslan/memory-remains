# How much of the application layer can Active Memory replace?

**Historical application experiment.** The [SDK reference flow](active_memory.md) follows OpenClaw. This study used a separate application-owned archive and predates the built-in private session connection. The [live follow-up](#live-final-answers) found that model-initiated searches can recover missing facts. In the original offline replay, adding the optional OpenClaw hook to the current selector produced the same ordered planner excerpts on 48 of 48 questions and requested 46 offline helpers. Using the default hook with core retrieval alone missed the archive targets on this unannotated workload. No application responsibility was shown to be safely replaceable by the plugin.

The first refactor removed **36 net runtime lines**, leaving **798 net lines** relative to `11f348d` at that checkpoint. The [function-by-function audit](application-function-audit.md) removed **18 more**, leaving **780 net lines** at `f20ecb2`. Together the reductions saved 54 of the original 834 net lines (6.5%). Neither study establishes a minimum possible size.

## Accounting

| Comparison under `memory_remains/application/` | Insertions | Deletions | Net |
| --- | ---: | ---: | ---: |
| Before application improvements to the port baseline, `11f348d..3741b44` | 895 | 61 | 834 |
| Simplification, `3741b44..5d93c87` | 34 | 70 | −36 |
| Before application improvements to the simplified version, `11f348d..5d93c87` | 871 | 73 | 798 |

| What was shared | Net saving | Contract retained |
| --- | ---: | --- |
| [Ranking](../memory_remains/application/retrieval.py) | 23 | Both callers reach the same input checks, privacy gate and score calculation. The intermediate private forwarding method existed before this project and had grown by 23 lines. |
| [Archive authorization](../memory_remains/application/archive.py) | 8 | A shared predicate verifies text, access, visibility and retirement for encoder batches and final contributors. It retains the live check before resolver callbacks. |
| [Preference edits](../memory_remains/application/preferences.py) | 5 | Setting and clearing a field reuse the same active entry lookup. Ambiguous imported entries still fail before mutation. |

The totals count physical lines, including comments and blanks. Of the 70 deleted lines, 56 intersect the earlier additions and 14 predate them, using zero-context Git hunks per file. The 34 replacements include checks transferred to the ranking function. The reduction is a net change in the same code area. The [separate Active Memory port](active-memory-comparison.md) is excluded from this denominator. The refactor added no OpenClaw-specific call or dependency.

### Where the 798 lines were at the first checkpoint

These are net file changes relative to `11f348d`, grouped by primary purpose. A file can serve multiple purposes. These counts do not assign an independent removal cost to each behavior.

| Responsibility | Files under `memory_remains/application/` | Net lines | Why it matters |
| --- | --- | ---: | --- |
| Retirement and safe updates | `staging.py`, `provenance.py`, `native_records.py`, `sqlite_records.py` | 269 | A revoked source must stay blocked. A failed update must preserve unrelated records. |
| Archive selection and encoding | `archive.py`, `retrieval.py`, `records.py` | 272 | Both the encoder and the planner need authorized text. The helper still needs a search provider. |
| Preference edits | `preferences.py` | 133 | A correction or withdrawal must affect the right field and its history. |
| Turn counters | `stats.py` | 85 | The host reads activity totals without keeping raw event bodies. |
| Application and session entry points | `__init__.py`, `session.py` | 39 | Existing SDK callers need stable methods and session privacy checks. |

## Tests that remove behavior

[The experiment](../equivalence/active_ablation.py) restores the original SDK source in a temporary directory for every change. The 54 checks passed on the intact SDK. Each of the 18 changes caused one or more failures against the same test identities. See [per-change results](active-ablation.json) and the [additional negative cases](../tests/integration/test_archive_ablation_contract.py).

| Removed behavior | Failures per independent run |
| --- | --- |
| Batch retirement, staged retirement, rollback, removal of linked history | 4, 3, 3, 2 |
| Preference grants, legacy links, clearing a field, manual override | 2, 3, 1, 1 |
| Event counters and filtering of projected fields | 2, 1 |
| Privacy, complete ancestry, per-encoder grants, ancestor text validation, final veto | 1, 2, 5, 1, 3 |
| Encoder identity, keyword floor, chronological order | 1, 3, 2 |

The 79 Gedik checks visited 372 distinct added line numbers in function bodies. The denominator of 895 includes non-executable lines, interfaces and SDK paths other applications need. For example, Gedik calls the archive directly and does not exercise the session privacy wrapper. Lack of coverage in this application alone does not establish safe removal.

## What stayed the same

- The same 267 focused SDK tests passed on both versions, with a temporary Unix-socket PostgreSQL server, pgvector and local SQLite. The nine [new contracts](../tests/integration/test_application_reduction.py) passed against both SDKs. Independent review also checked the public API signatures.
- A [144-case callback trace](../equivalence/active_grant_trace.py) covered keyword and hybrid search, optional resolvers and varying withdrawal points during authorization, encoding and budgeting. The callback sequence, approved IDs and retained IDs had the same digest in both versions, `ddd24fe26764db51f4f0611a6398dbd7241fe07d1c2e9615ee4e5d20d990005f`.
- The full SDK run on the reduced tree recorded 12,265 passes, 12 failures and 57 skips. Eleven failure IDs matched the [previous record](application-evaluation.md#sdk-regression-evidence). The additional stale-reader assertion in `test_managed_on_search_publication.py:473` failed once in ten separate processes on **each** version. The complete 24-test module passed separately on each. The timing-sensitive failure remains unresolved.
- The Gedik comparison ran the original and reduced packages in separate processes. Ordered archive texts, per-case counts, routing and repeated-read results agreed across all four settings in both stores. The existing route missed three of 36 required facts, included older values on five questions and inserted nothing on 14 unrelated questions. These are prompt-input measurements. No live model was run.

## Live final answers

A separate Gedik experiment at `4768fc7` used the same DeepSeek model for planning, optional helper searches and answer review on 16 matched questions per language. The existing selector answered 18 of 24 answerable questions completely. Adding an on-demand search tool raised that to 22. The hybrid answered 23. The core provider with the helper always active answered all 24 but included unrelated details on four of eight absent-fact questions. In default escalation mode no Turkish question triggered the helper. The main model still searched on all 16 Turkish turns when given the tool. The original offline result measured only the automatic step.

The experiment captured 160 final replies and another 80 with explicit English response guidance. Playing back those model decisions reproduced all 831 request digests, tool results and final replies on the original and simplified SDKs. No second set of live calls was needed to check the SDK change. The new English guidance eliminated 37 wrong-language responses on the 80 English inputs. Aggregate factual completeness was unchanged.

The two core-provider settings still reproduced all 96 of their outcomes with `ApplicationMemory.recall_authorized` returning no matches. This path bypasses the 119-line function and its 14-line ancestry helper during final selection. It does not replace the public contract. Applying the same substitute to existing suites broke 15 of 21 SDK archive checks and 37 of 79 Gedik checks. The measured saving remains **36 net lines**. Gedik retains responsibility for customer scope and grounding. The plugin decides when to look up more context. Neither alone guarantees safe persistence or revocation.

## Reproduction

Use Python 3.12, the [isolated test setup](application-evaluation.md#reproduction) and synthetic fixtures. The SDK copies are pinned to `3741b44` and `5d93c87`. Use a clean Gedik `4701dfd` checkout for the optional line trace. Its local environment must include the hash-verified E5 assets. Start from the checkout containing this document.

```bash
python -B -m equivalence.active_ablation --gedik "$GEDIK_BASE" > "$OUT/ablation.json"
cmp "$OUT/ablation.json" docs/active-ablation.json
TRACE="$PWD/equivalence/active_grant_trace.py"
for SDK in "$SDK_BASE" "$SDK_REDUCED"; do
  (cd "$SDK" && PYTHONPATH=. python -B "$TRACE") > "$OUT/$(basename "$SDK").json"
done
cmp "$OUT/$(basename "$SDK_BASE").json" "$OUT/$(basename "$SDK_REDUCED").json"
git diff --numstat 11f348d 3741b44 -- memory_remains/application
git diff --numstat 3741b44 5d93c87 -- memory_remains/application
git diff --numstat 11f348d 5d93c87 -- memory_remains/application
python -B -m pytest -q tests/unit/test_{application_preferences,application_records,public_api}.py \
  tests/integration/test_{application_hybrid,application_memory,application_postgres,native_postgres,application_preferences_and_stats,authorized_archive,subject_staging,record_forget,private_lifecycle}.py
python -B -m pytest -q tests/integration/test_{application_reduction,archive_ablation_contract}.py
python -B -m pytest -q tests/unit/test_managed_on_search_publication.py
for i in {1..10}; do
  python -B -m pytest -q tests/unit/test_managed_on_search_publication.py::test_old_reader_keeps_actual_failure_notice_after_recovery_and_a_new_reader
done
ruff check . --no-cache
mypy --follow-imports=silent --check-untyped-defs memory_remains/application
python scripts/rename_project.py --check
```

Use the same test files with each package on the Python import path when verifying the new contracts against the older version. The [Active Memory profile](active_memory.md) and pinned plugin source files have not changed.
