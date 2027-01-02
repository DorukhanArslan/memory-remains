# Application memory engineering report

Measured on January 1, 2027. SDK baseline `08fd28846d842c487ad808df99745c024b8bf348` (0.4.0). Final code and examples `8e7148facb0a03b22f68644fee55de7383195428`, package tree `482eeffa7974aad03fef33d28e005ab079871ea4`. Follow-up commits contain documentation and measurements. The branch is local and unreleased.

**Both integrations matched the custom application's ordered prompt excerpts on 22 of 22 development cases.** Both passed 24 of 24 planner ingress tests. Neither achieved the 125-line saving. Neither passed the two application tests that patch a removed private selector. No live answer quality or production throughput was measured.

## Findings and scope

The original architecture explains the 0.4.0 record-search gap. `git diff --stat v0.3.0 v0.4.0 -- memory_remains` shows five new application files and a version change. The shared search engine did not change. At 0.4.0, setting an embedding provider on the application made zero document and zero query calls for external record retrieval. Core notes could be searched separately, even when every record was denied. The [source audit](application-openclaw.md) distinguishes the release pin, the prior main, both observed main revisions and the Python implementation for each change.

| Area | Outcome in the tested scope | What changed and where the limit lies |
| --- | --- | --- |
| Private sessions | Complete for session-aware application operations | Shared admission checks key aliases, catalog state and trusted flags before provider dispatch. Both summary methods now veto private writes. Administrative file access and host logs remain external. |
| Hybrid external search | Complete | Two candidate stores feed one authorization and ranking path. It reuses core provider identity, vector validation and hybrid merge. Hosts still own access and model choice. |
| Strict relevance | Complete | An opt-in selector stops lexical fallback. Focused overlap filtering is a separate SDK heuristic. One indirect paraphrase and two old values remain quality errors. |
| Source-aware Forget | Complete for registered derivatives, partial for automatic attribution | The new ID graph bridges to core session selectors, the curator and Forget. A reviewed daily publication can enter Dreaming. Arbitrary live summaries, independent copies and old anonymous outputs need explicit linkage or host cleanup. |
| Preference lifecycle | Complete for managed keys | New per-revision evidence, removal, reset and purge use the existing curator. Manual instructions remain untouched. |
| Incremental synchronization | Complete | Batch writes, exact retries, eviction, rebuilding and scoped persistent vector reuse work on both backends. Cold indexing can still load many pending texts. |
| PostgreSQL | Complete for application records and standard core notes, partial for the full workspace | Direct SQL, scoped GIN, exact pgvector search, migration, rollback and pooled worker checks ran on a real server. Session catalog ingestion, custom roots and every SQLite manager scoring adjustment are outside the native adapter. |

The direct scoring port is the PostgreSQL rank calibration. Other changes integrate existing core functionality or implement SDK-specific authorization, storage and lifecycle rules. The direct summary privacy gap was in an SDK addition. The Python port had deliberately excluded native PostgreSQL. The threshold behavior matched the pinned selector. The later removal of bundled Dreaming upstream did not remove it from this SDK. The TypeScript probes in [the comparison](application-openclaw.md#executed-comparisons) and [SQL plans](native_postgres.md#postgresql-ranking-and-measured-plans) cover individual functions.

## Application impact

| Result | A custom | B 0.4 records | C temporary files | D SQLite | E PostgreSQL |
| --- | ---: | ---: | ---: | ---: | ---: |
| Planner ingress / 24 | 24 | 13 | 24 | 24 | 24 |
| Relevant / 17 | 16 | 13 | 16 | 16 | 16 |
| Precision | 88.89% | 68.42% | 72.73% | 88.89% | 88.89% |
| Extras / negative questions with a hit | 2 / 0 | 6 / 1 | 6 / 1 | 2 / 0 | 2 / 0 |
| Matched trial first / repeat p50, ms | 60.86 / 65.21 | 73.31 / 74.66 | 126.64 / 123.56 | 71.90 / 58.47 | 77.41 / 69.81 |
| Repeat document inputs / query calls | 17 / 8 | 0 / 0 | 53 / 20 | 0 / 20 | 0 / 20 |
| Net lines in five application modules | 731 | 606 | 687 | 670 | 687 |
| Lines saved against A | 0 | 125 | 44 | 61 | 44 |

The five-arm trial used `c4e4421` for D and E. A later schema 3 run at `18321f4` measured repeat medians of 59.48 and 91.28 ms respectively. Historical A and C medians were 51.37 and 148.95 ms. The [Gedik report](gedik-evaluation.md) records each comparison separately, including p95, protocol bytes, model revision, application commits, source tree, per-test results, reruns and the local replay kit. The final code replicated the selections. Small sample sizes and shared machine load preclude a general speed ranking.

Neither adapter maps records to temporary Markdown files. The host still validates identity, permissions, corrections, consent and data suitable for embedding, binds its local E5 encoder and owns its transcript transaction. SQLite uses a disposable workspace for callbacks without a subject. The SQL integration keeps a separate archive transaction. The deployed application's own data model was not migrated. The code-size target remains open. Saving the remaining 64 or 81 lines would require reducing those integration responsibilities or replacing more of the profile and control layer. Removing access checks to meet the metric would change the experiment.

The strict cutoff alone did not change the unfocused results. Adding focus raised precision from 80.00% to 88.89% on D and 72.73% to 88.89% on E, with 16/17 relevant records throughout. Both new integrations required more query embeddings than A. Repeat document inputs fell from 53 to zero versus C. There is no measured currency saving. The encoder ran locally. The focus rule was adjusted with feedback from this suite. Validate it on held-out data.

## Storage and timing

The [raw measurements](application-benchmarks.json) come from [the offline benchmark](../scripts/benchmark_application.py) at `8e7148f`. One process per size and backend used macOS 26.5.1 on an Apple M2 Pro with 16 GiB, CPython 3.12.7, SQLite 3.45.3, PostgreSQL 16.2, pgvector 0.6.2 and psycopg 3.3.11. The deterministic 16-dimensional provider tests storage and callback counts. The separate Gedik trial used real 384-dimensional E5 weights.

Each record was a single synthetic statement containing a common word and unique ID. A query used `project itemN` with N halfway through the archive, hybrid weights 0.7 and 0.3, strict 0.60, no focus, no notes and no preferences. The query had to select at least one record. These times do not measure semantic accuracy. The host submitted the full archive only on initial sync and the unchanged retry. All other updates sent deltas.

All times below are milliseconds. Each phase through the rebuild was executed once except the 100 repeated reads. The 20 reopens each open, query and close a fresh application handle using the same underlying PostgreSQL connection. Initial schema deployment, first handle creation and connection setup are excluded. The first read follows indexing and retry. It does not represent a cold machine. Read percentiles use the median and sorted observations 95 and 99. Reopen p95 is observation 19.

| Backend | Rows | Initial sync | Retry | First | Repeat p50 / p95 / p99 | Reopen p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite | 100 | 6.81 | 2.18 | 14.43 | 2.80 / 3.67 / 4.49 | 6.12 / 8.08 |
| PostgreSQL | 100 | 17.58 | 2.55 | 2.57 | 1.53 / 1.82 / 2.49 | 3.46 / 4.64 |
| SQLite | 1,000 | 39.82 | 13.36 | 8.35 | 7.98 / 9.34 / 11.02 | 10.49 / 11.46 |
| PostgreSQL | 1,000 | 62.73 | 12.36 | 3.96 | 4.28 / 4.62 / 4.70 | 7.44 / 8.90 |
| SQLite | 10,000 | 353.16 | 121.78 | 54.57 | 53.47 / 55.20 / 66.78 | 57.21 / 58.34 |
| PostgreSQL | 10,000 | 706.22 | 121.79 | 20.65 | 36.08 / 37.04 / 37.25 | 52.11 / 56.54 |
| SQLite | 25,000 | 888.34 | 286.42 | 125.91 | 129.01 / 141.17 / 144.39 | 136.32 / 140.20 |
| PostgreSQL | 25,000 | 2627.51 | 360.24 | 47.98 | 89.24 / 112.82 / 152.80 | 131.32 / 206.48 |

| Backend | Rows | Edit one | Delete one | Edit 10% | Full rebuild | Client peak MiB | Store MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite | 100 | 3.66 | 1.58 | 3.90 | 4.82 | 60.58 | 0.09 |
| PostgreSQL | 100 | 1.94 | 1.27 | 2.53 | 7.68 | 61.94 | 0.28 |
| SQLite | 1,000 | 3.33 | 2.18 | 9.23 | 19.75 | 62.72 | 0.41 |
| PostgreSQL | 1,000 | 3.31 | 1.96 | 8.87 | 55.81 | 66.91 | 1.95 |
| SQLite | 10,000 | 9.71 | 8.18 | 69.28 | 171.19 | 91.30 | 3.44 |
| PostgreSQL | 10,000 | 20.33 | 12.10 | 81.14 | 947.19 | 101.41 | 18.77 |
| SQLite | 25,000 | 21.32 | 18.20 | 171.13 | 463.44 | 114.55 | 8.58 |
| PostgreSQL | 25,000 | 58.48 | 33.17 | 215.28 | 3507.77 | 148.19 | 44.14 |

Storage is the entire records sidecar or `pg_total_relation_size` for the records table including indexes, measured after one deletion and the rebuild. PostgreSQL includes reusable space and excludes WAL, other tables and server RSS. The [plan study](native_postgres_plans.json) separately records the GIN footprint. Peak memory is the process high-water mark including fixture construction. SQLite performs exact cosine through a Python SQL function. PostgreSQL computes exact distances on the server. Neither backend has an approximate vector index.

At 10,000 records both backends embedded 10,000 documents in 79 calls, zero on retry, one on edit, zero on delete, 1,000 in eight calls for the batch and 9,999 on a deliberate rebuild. Each read, including reopening, encoded one query and zero documents. This pattern held at every size. The PostgreSQL socket relay counted application protocol traffic in both directions and is included in the SQL timings. It used a local Unix socket. Round trips to a remote service were not simulated.

| PostgreSQL phase at 10,000 records | Sent bytes | Received bytes |
| --- | ---: | ---: |
| Initial sync | 5,634,448 | 738,539 |
| Full unchanged resubmission | 1,995,704 | 542 |
| First read | 2,149 | 4,267 |
| Repeat read, mean | 847.51 | 4,252.83 |
| Single edit | 4,592 | 810 |
| Delete | 1,381 | 422 |
| Bulk edit | 557,387 | 72,523 |
| Rebuild | 4,066,316 | 1,352,826 |
| Reopen and read, mean | 998.60 | 4,450.55 |

`sync` can avoid provider work even when a host needlessly sends an entire unchanged snapshot. Sending deltas separately avoids that write traffic. The broad vector scan still scales with eligible rows. SQL was faster for median reads in these fixtures and more expensive for large rebuilds. For per-request connections and real embeddings, see the separate application trial.

## Privacy, deletion and independent reviews

| Probe | 0.4.0 | Final implementation |
| --- | --- | --- |
| Private summary model dispatches / writes / disk markers | 2 / 2 / 2 | 0 / 0 / 0 on both adapters |
| Private extraction callbacks and recalled background | 0 and empty | 0 and empty |
| Denied record scope plus `include_notes=True` | Independent note returned | Empty without an independent grant |
| Plain removal plus unrelated daily text | Independent note returned | Still returned by design |
| Registered daily and mixed derivatives after cascade | No application operation | No resurrection observed after reopen, reindex and Dreaming |
| Changed record replayed through an old SQLite writer | No record vectors | Exactly one re-embedding, then zero |

The new tests observed zero unauthorized document submissions, zero unauthorized prompt records and zero private embeddings, summary callbacks, durable private markers or Dreaming submissions in the tested paths. The tests exercise tenant and subject collisions, nested permissions, key rotation, delayed coroutines, worker submission, grant changes, denial of recent items and controlled provider failures. These counts are observations. They do not prove universal isolation against arbitrary administrative calls or all interleavings.

Two independent reviews of `3986529` found gaps around alias admission, lost edges after eviction, protected Markdown, revoked ancestry, recent fallback and exact retries of scored rows. Fixes retained edges, validated publication and moved privacy checks ahead of dispatch. The code review rechecked 89 targeted tests at `0ec3554` and exercised three real snapshot imports with evicted parents. The independent regression review rechecked 28 cases and synthetic SQLite probes at that commit. Eight alias attempts made zero provider calls versus one ordinary control. It verified removal of a linked note and preference across reindex and reopen, plus zero changes on search-result replay in all three modes. The last compatibility patch `069910e` also addressed old serialized records, legacy SQLite writes and coroutine recognition on Python 3.12. The three new reproductions first failed, then the affected 132 tests passed.

A legacy writer cannot enforce every new privacy or profile policy. Upgrade writers together. A scope veto is captured when creating deferred operations. Wrappers may change async inspection, especially for generators. Local cascading deletion spans files and a database. If a file operation fails, isolate the subject and retry the original ID. Host-owned copies and independently granted notes remain the host's responsibility. See [upgrade and authorization](application_memory.md#upgrade-from-040), [private boundaries](private_sessions.md), [profile revision ownership](preference_lifecycle.md) and [SQL transactions](native_postgres.md#transactions-pools-and-conflicts).

## SDK regression evidence

The full runs collected every test file. No pre-existing test changed. The local kit includes `sdk-tests-8e7148f.json` with failure names, skip details, partition summaries and rerun outcomes.

| Checked code | Passed | Failed | Skipped | Collected |
| --- | ---: | ---: | ---: | ---: |
| 0.4.0, `08fd288` | 11,961 | 11 | 55 | 12,027 |
| Clean snapshot `cc8ecc7` | 12,073 | 11 | 55 | 12,139 |
| Final code `8e7148f` | 12,077 | 13 | 55 | 12,145 |

The intermediate run had exactly the baseline failure IDs. The final run had those same 11 plus two timing failures under parallel load. The bootstrap child exceeded 10 seconds and the ordinary managed curator missed a three-second completion wait. Both cases passed three consecutive isolated reruns on both checkouts. The kernel append case still failed each time on both. **No reproducible new failure was identified. The final full run was not green.**

- Four baseline bootstrap checks use a path containing the word `private` as a diagnostic sentinel. The macOS temporary directory resolves under `/private`. Five repeated-term tests depend on SQLite's expression-depth limit. The primary build allows 10,000. Repeating the four affected files on both versions with a home-directory temporary root and CPython 3.12.3 / SQLite 3.53.4 (limit 1,000) yielded 116 passes and the same two failures on each. The remaining differences involve resolution of `/tmp/workspace` in a pinned scope digest and the number of bytes appended under `RLIMIT_FSIZE` on macOS.
- The initial case-insensitive filesystem conflated differently cased Dreaming paths. Two incomplete baseline runs were stopped after 85 failures each and a fail-fast check reproduced the collision. Main comparisons used a case-sensitive APFS volume. A development run with changes in flight had 12,013 passes, 22 failures, four errors and 55 skips. Package layout and rename checks found issues fixed in `cc8ecc7`. A managed publication failure did not recur across three runs of its 24 tests per checkout. These development counts are excluded from the comparison.
- All 118 new tests passed together. The expanded application, packaging and compatibility selection passed 239/239, and `tests/equivalence` passed 15/15. The same native database and Forget files against a database **without** pgvector passed 41 cases and skipped the four vector-specific cases. With pgvector all 45 passed. Tests cover SQL execution, tenant and subject isolation, migration checks, rollback, conflict handling, pool reuse, short-lived workers and persistence.
- All five application guide blocks ran in temporary workspaces, including a fresh administrative handle for the deletion snippet. Both multi-user examples ran offline. Ruff, scoped mypy, project-name validation and whitespace checks passed.

The main runs skipped 49 tests requiring the OpenClaw checkout, four Linux-only cases and two opt-in live API cases. Separate pinned observations are listed below. They do not change the recorded full-run totals.

## Reproduction

Use a disposable PostgreSQL installation and synthetic input exclusively. The SDK runs used uv 0.9.18, a locked Python environment, pytest 9.1.1, psycopg-pool 3.3.4 and the server binaries from pgserver 0.1.4. Use an empty cluster with socket-only access. Run the commands from each indicated Git snapshot in a separate checkout. Node 24.22.1 is required by the optional pinned source tests.

```bash
uv sync --locked --extra postgres
uv pip install pgserver==0.1.4 psycopg-pool==3.3.4
source .venv/bin/activate
pg=$(echo .venv/lib/python*/site-packages/pgserver/pginstall/bin)
scratch=$(mktemp -d /tmp/app-pg.XXXXXX)
"$pg/initdb" -D "$scratch/data" -U postgres --auth-local=trust --encoding=UTF8 --locale=C
"$pg/pg_ctl" -D "$scratch/data" -o "-k $scratch -p 54678 -h ''" -l "$scratch/server.log" start
export MEMORY_REMAINS_TEST_POSTGRES_DSN="host=$scratch port=54678 user=postgres dbname=postgres"
python - <<'PY'
import os, psycopg
with psycopg.connect(os.environ["MEMORY_REMAINS_TEST_POSTGRES_DSN"], autocommit=True) as db:
    db.execute("CREATE EXTENSION vector")
    db.execute("CREATE DATABASE keyword_only")
PY
```

Choose an empty case-sensitive scratch directory in `TMPDIR`. The baseline used `python -m pytest -q --tb=short -ra` in one process. Both clean feature runs used the equivalent file partition below, with distinct empty subdirectories and XML files per run. The partition preserves the original test sources. Run `python -m pytest -q --collect-only` to compare total discovery.

```bash
python - <<'PY'
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os, subprocess, sys, tempfile
folder = Path(tempfile.mkdtemp(dir=os.environ["TMPDIR"]))
files = [[], [], [], []]
for i, path in enumerate(sorted(Path("tests").rglob("test_*.py"))):
    files[3 if path.name == "test_project_name.py" else i % 3].append(str(path))
def run(i):
    args = [sys.executable, "-m", "pytest", "-q", "--tb=short", "-ra",
            "-p", "no:cacheprovider", f"--basetemp={folder}/suite-{i}",
            f"--junit-xml={folder}/shard-{i}.xml", *files[i]]
    with (folder / f"shard-{i}").open("w") as log:
        return subprocess.run(args, stdout=log, stderr=subprocess.STDOUT).returncode
with ThreadPoolExecutor(4) as pool:
    print(folder, list(pool.map(run, range(4))))
PY
```

Run the following targeted groups in Bash. The first two selections use the feature checkout. Repeat the timing-sensitive groups on each revision. For the alternative-runtime check, set `TMPDIR` to a new home-directory folder and use the other Python environment.

```bash
python -m pytest -q --tb=short $(git diff --name-only --diff-filter=A 08fd288 -- tests/)
python -m pytest -q --tb=short \
  tests/integration/test_{application_hybrid,application_memory,application_postgres,record_forget,native_postgres,private_lifecycle}.py \
  tests/unit/test_{application_records,application_preferences,record_sync,preference_lifecycle,hybrid_strict,packaging}.py
python -m pytest -q tests/equivalence --tb=short
python -m pytest -q tests/integration/test_{native_postgres,record_forget}.py
MEMORY_REMAINS_TEST_POSTGRES_DSN="${MEMORY_REMAINS_TEST_POSTGRES_DSN%postgres}keyword_only" \
  python -m pytest -q tests/integration/test_{native_postgres,record_forget}.py
for run in 1 2 3; do
  python -m pytest -q tests/unit/test_atomic_root_writes.py -k real_kernel_partial_write --tb=short
  python -m pytest -q tests/unit/test_managed_query_sync_boundaries.py -k real_default_curator_executes_reserved_generation --tb=short
  python -m pytest -q tests/unit/test_managed_on_search_publication.py
done
python -m pytest -q tests/unit/test_{repeated_keyword_terms,bootstrap_read_recovery,index_extra_policy,atomic_root_writes}.py --tb=short
python -m examples.sqlite_chatbot
python -m examples.native_postgres_chatbot
ruff check . --no-cache
mypy --follow-imports=silent --check-untyped-defs memory_remains/application
python scripts/rename_project.py --check
git diff --check 08fd288
```

Run the scale trials from the feature checkout with the same socket DSN. The script creates an isolated schema per PostgreSQL invocation. The raw file includes all per-operation averages. The final code run supersedes earlier exploratory scale trials.

```bash
results=$(mktemp -d)
for n in 100 1000 10000 25000; do
  for kind in sqlite postgres; do
    python scripts/benchmark_application.py "$kind" "$n" > "$results/$kind-$n.json"
  done
done
"$pg/pg_ctl" -D "$scratch/data" stop
```

### Paired checks on the pinned OpenClaw source

With the SDK package unchanged at checkout `03ff549`, the additional source checks covered eight ranking configurations, initial and repeated private indexing, session visibility, recorded recall and deletion, vector dimensions and reuse, six memory safeguards, three reset prompts and stored constants. The source tree was `dea0ff1f7df9ecf7158edd894dd2484942b0424e` with Node 24.22.1. Three concurrent Vitest processes put the 16 GiB host under pressure. Two groups were interrupted after their first successful case. The interrupted cases were retried separately. Both serial retries passed, covering trust masking and scoped file reads. In total 17 of the 49 originally skipped source checks passed separately. The other 32 were not run. The original private-index probe kept three private transcripts out of the persistent index after reopening and rebuilding. The cache probe reproduced the provider call sequence [1, 1, 2, 3, 3]. This was a targeted comparison. The separate release CI workflow that installs the official npm archive was outside this run.

Use a fresh directory in `lab`. Put the exact Node version on `PATH` before running these commands. The commands group completed observations by topic. Each group can use its own `--basetemp` and `--junitxml` output.

```bash
git clone --depth=1 --branch v2026.12.4 --single-branch https://github.com/openclaw/openclaw.git "$lab/upstream"
npm install --ignore-scripts --no-fund --no-audit --prefix "$lab/pm" pnpm@12.15.0
export PATH="$lab/pm/node_modules/.bin:$PATH"
(cd "$lab/upstream" && pnpm install --frozen-lockfile --ignore-scripts)
export OPENCLAW_ORACLE_REPO="$lab/upstream" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -B -m pytest -p no:cacheprovider -q --tb=short \
  tests/integration/test_{hybrid_ranking,private_index,session_visibility,recall_lifecycle,embedding_cache}_source.py \
  tests/integration/test_{turn_trust_masking,memory_get,session_reset_prompt}_source.py \
  tests/integration/test_extracted_upstream_constants.py
python -B -m pytest -p no:cacheprovider -q tests/integration/test_memory_safeguards.py -k openclaw
```

## Change size

Physical added and removed lines from `git diff --numstat 08fd288` include comments and blank lines. The documentation count includes this report. Benchmark JSON is shown separately. None of the Gedik evaluation adapters or model weights are part of the SDK.

| Area | Added | Removed | Net |
| --- | ---: | ---: | ---: |
| SDK production | 2,901 | 312 | 2,589 |
| Tests | 1,842 | 0 | 1,842 |
| Guides and reports | 1,045 | 13 | 1,032 |
| Benchmark JSON | 586 | 0 | 586 |
| Measurement scripts | 482 | 0 | 482 |
| Runnable examples | 162 | 0 | 162 |

Start with the [application guide](application_memory.md). Existing keyword callers can keep their configuration. Review independent grants, private-session handling and old profile history before deployment. Keep native SQL search and focused scoring opt-in. For migration use a backup, an import preview, a read-only verification window and the revision-checked rollback token.
