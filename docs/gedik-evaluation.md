# Gedik archive retrieval evaluation

Both new integrations delivered exactly the same ordered excerpts as the custom application selector on all 22 synthetic questions. **Each retrieved 16 of 17 target records, reached 88.89% precision and kept all six negative questions free of archive text.** Both passed all 24 planner ingress tests. The original suites still have two failures each. Neither integration reached the target of saving 125 application lines.

This measures the user-role messages prepared by the planner. It cannot establish answer accuracy, production performance or OpenClaw parity. All stores, model inputs and application data were local test fixtures. No production database, external model or paid API was used.

## What changed

| Arm | Gedik snapshot | SDK and archive implementation |
| --- | --- | --- |
| A | `40fad82e450419b2302283ca1589eccf8f3575e4` | 0.4.0 with the application's lexical rules, owner checks, E5 and ranking |
| B | `9bd0b0e363738b7f98fbc4bb15da7adf1c257913` | 0.4.0 with a fresh ApplicationMemory keyword store per request |
| C | `97721dfa9ce1ef1d12e52b5521f2b4c87a86ef9a` | 0.4.0 with one temporary Markdown document per authorized claim and core hybrid retrieval |
| D | C plus the SQLite adapter | SDK `c4e4421e72102adae0dc64bc9efa495c0538e4c9` with scoped SQLite records |
| E | C plus the PostgreSQL adapter | Same SDK with native PostgreSQL records and pgvector |

The published 0.4.0 reference is `08fd28846d842c487ad808df99745c024b8bf348`. The Gedik comparison at `2aabb12a3680a644a30e3518f8f8c768024a4666` supplied the reference metrics. This rerun reproduced every A/B/C failure and every benchmark selection. The experimental SDK was loaded from a pinned source archive ahead of installed 0.4.0 package metadata.

The adapters retained the application's owner and customer SQL filters, consent, privacy, secret and action filters, exclusion of the most recent ten turns, source IDs and chronological presentation. They pass approved statements to `records.upsert_many`, then call `app.recall` with the authorized ID set and a resolver, a candidate limit of 20, four matches and 1,436 estimated tokens. They use hybrid weights of 0.7 vector and 0.3 text, `focused=True`, a strict minimum of 0.60 and no separate vector floor. Missing local weights, numeric questions or an unavailable encoder use keyword search with a minimum of zero. Numeric statements and prior questions stay outside E5. Independent notes and preferences do not supply archive IDs. Neither adapter creates per-record files or calls an SDK ranking helper.

D reuses the local open subject. Its isolated standalone and hosted callbacks open a disposable workspace when the host does not pass a subject. E opens a separate native archive transaction per request. It scopes local test databases separately and keeps hosted owner scope stable across workers. The original Gedik transcript, recent turns, notes and Dreaming still belong to the host. Its planner benchmark uses the same restored SQLite transcript in all arms. E replaces the archive index only. The E adapter invalidates revoked rows, but its database transaction and the host transcript commit are independent. The resolver checks the current source on every read. Production use would require a shared transaction or a durable retry mechanism for physical cleanup.

## Unmodified application tests

The test tree was `c9a82b1b0af067ecb345df80e2ceeed926312a5b`. The SHA-256 of the ordered JSON list of 2,400 JUnit class and test name pairs was `cfc837855c42c2cdce773bac285b22786208e80a2b9b83a0555b675eb0d84ec6` for every arm. Only the existing opt-in live market test was skipped.

| Result | A | B | C | D | E |
| --- | ---: | ---: | ---: | ---: | ---: |
| Passed | 2,399 | 2,378 | 2,393 | 2,397 | 2,397 |
| Failed | 0 | 21 | 6 | 2 | 2 |
| Skipped | 1 | 1 | 1 | 1 | 1 |
| Planner ingress / 24 | 24 | 13 | 24 | 24 | 24 |
| Archive selector / 13 | 13 | 6 | 7 | 11 | 11 |
| Customer memory / 7 | 7 | 6 | 7 | 7 | 7 |
| Memory controls / 17 | 17 | 15 | 17 | 17 | 17 |
| Private chat / 11 | 11 | 11 | 11 | 11 | 11 |
| Weekly reports / 5 | 5 | 5 | 5 | 5 | 5 |
| Hosted storage / 11 | 11 | 11 | 11 | 11 | 11 |
| Monitor tracing / 9 | 9 | 9 | 9 | 9 | 9 |

Both remaining failures occur before selection. `test_do_not_embed_numbers_or_prior_questions` and `test_weak_word_overlap_does_not_exclude_a_semantic_match` try to replace the removed application function `_semantic_scores`. Separate runs of the original provider probes confirmed zero forbidden document submissions, zero embeddings for a numeric question, one permitted claim selected and both the literal and paraphrased IDs selected under controlled vectors. These checks leave the two original failures in the totals.

The original controls probe exercised sync and async private summaries. The 0.4.0 run made two mock callback calls and wrote two markers. D and E each recorded zero calls, zero writes and zero markers. The private extractor stayed at zero. In E the same probe function received the PostgreSQL-backed handle. In the unchanged 0.4.0 record search probe, supplying E5 alone made zero document and query calls and missed the paraphrase. This remains the compatibility behavior for keyword mode. The old core search also returned 0.6942261173910383 at a requested minimum of 1.0 under the legacy fallback.

The original bare `records.remove` left an independently written daily copy accessible, and profile history retained the prior alias under the default policy. These control calls did not request cascade deletion or history removal. The resolver-denied note probe returned a note in 0.4.0 with `include_notes=True`. The new scoped API also requires explicit permission for independent sources.

## Planner quality and timing

The benchmark from C has SHA-256 `e380ceac42f7944c826e89026a3744eb2e3f25f1513ff095d3d8cbdf38f736f7`. It seeded 226 turns in 22 fixed scenarios, restored the host archive in a new directory and read each query twice. Sixteen positive questions required 17 source statements. Six negative questions required no archive injection. The 24 ingress cases separately check that the target occurs exactly once at six history depths in two chat scopes and two formulations.

| Metric | A | B | C | D | E |
| --- | ---: | ---: | ---: | ---: | ---: |
| Relevant records / 17 | 16 | 13 | 16 | 16 | 16 |
| Fully covered questions / 16 | 15 | 12 | 15 | 15 | 15 |
| Selected records | 18 | 19 | 22 | 18 | 18 |
| Precision | 88.89% | 68.42% | 72.73% | 88.89% | 88.89% |
| Unnecessary records | 2 | 6 | 6 | 2 | 2 |
| Negative questions with a hit / 6 | 0 | 1 | 1 | 0 | 0 |
| First read p50, ms | 60.86 | 73.31 | 126.64 | 71.90 | 77.41 |
| First read p95, ms | 103.51 | 119.09 | 438.85 | 141.04 | 155.70 |
| Repeat read p50, ms | 65.21 | 74.66 | 123.56 | 58.47 | 69.81 |
| Repeat read p95, ms | 106.65 | 127.93 | 237.27 | 108.72 | 123.41 |
| Peak client RSS, MiB | 823.2 | 237.9 | 688.5 | 823.6 | 811.4 |

No first and repeat selections differed. All arms missed the indirect naming question in `near_paraphrase`. The two extras in A, D and E were earlier values in `revision` and `recent_revision`. Chronological display preserved the correction, but the old value still counts against precision. C also selected three unrelated statements in a dense topic cluster and one wrong object sharing an attribute.

Each percentile uses 22 observations per phase per arm. P50 is the median and p95 is the nearest rank. With 22 samples, p99 would just report the maximum. First read means the first read after restoration within one Python process, without restarting the E5 runtime between cases. Timings include SDK open, search and close, plus local PostgreSQL connections in E. Host pack and restore, model generation, UI and external network time are excluded. RSS is the whole client process high-water mark including seeding and any local model initialization. PostgreSQL server memory is outside that measure.

D and E reduced repeat medians by 52.7% and 43.5% against the rerun of C. E took 11.34 ms longer than D at the repeat median. The previous report's 51.37 ms for A and 148.95 ms for C provide historical context. Absolute times varied between runs. The sample is too small for a general database speed claim.

### Separating focus from strict filtering

The same planner benchmark ran twice more per new backend with focus disabled. Only the retrieval flags changed. All rows below recovered 16 of 17 targets. Strict filtering alone changed no selections in these two unfocused comparisons.

| Retrieval policy | SQLite precision | PostgreSQL precision | Extra records, D / E | Negative hits, D / E |
| --- | ---: | ---: | ---: | ---: |
| Legacy threshold, no focus | 80.00% | 72.73% | 4 / 6 | 1 / 1 |
| Strict 0.60, no focus | 80.00% | 72.73% | 4 / 6 | 1 / 1 |
| Strict 0.60 with focus | 88.89% | 88.89% | 2 / 2 | 0 / 0 |

A wrong object with a shared attribute can score above the threshold. The opt-in focus policy compares term coverage, looks for the leading distinguishing term and uses five-character prefixes for longer terms. This reduced false positives on the tested queries. In an earlier D run, a one-record index depressed BM25 enough to miss strong multi-term matches. Two customer tests and a hosted test failed. Commit `9c6815d` added a coverage floor for multiple matching terms. These tests then passed. This feedback informed the implementation, so the results are development-set evidence. A separate held-out evaluation is needed before applying this policy to other languages or domains.

## Embedding, storage and transfer costs

Each entry below gives **document inputs / document calls / query calls**. Each query call encoded one input. The instrumented encoder counted archive submissions and excluded the tool catalog loaded during encoder initialization.

| Phase | A | B | C | D | E |
| --- | ---: | ---: | ---: | ---: | ---: |
| Seed, 226 turns | 78 / 33 / 33 | 0 / 0 / 0 | 88 / 88 / 38 | 17 / 17 / 38 | 17 / 17 / 38 |
| First reads, 22 | 17 / 8 / 8 | 0 / 0 / 0 | 53 / 53 / 20 | 53 / 20 / 20 | 53 / 20 / 20 |
| Repeat reads, 22 | 17 / 8 / 8 | 0 / 0 / 0 | 53 / 53 / 20 | 0 / 0 / 20 | 0 / 0 / 20 |

The two new adapters need more E5 query calls than A. First reads embed more document inputs than A, and repeated reads embed no unchanged documents. The SDK batches identical authorized text within the pending set and preserves separate IDs. Query embedding still occurs. A cold host restore excludes the SQLite index. The E benchmark likewise starts a new scoped index for each restored local store. A stable hosted PostgreSQL tenant can keep its existing rows across workers.

D used 2,048,000 bytes in total across 20 nonempty restored application SQLite sidecars at the end of the second read. E had 228 native records including seed and restored scopes, with 352,032 bytes of vector payload. PostgreSQL reported 180,224 bytes of indexes and 720,896 bytes total for `native_memory_records`, compared with 57,344 and 65,536 bytes before seeding. Measurements have different storage boundaries. The PostgreSQL figure excludes the host transcript, application notes, other relations and WAL. Both numbers exclude temporary per-request core indexes.

A separate PostgreSQL run routed the isolated Unix socket through a byte-counting relay, preserving every selected excerpt. Counts include connection setup, SQL, parameters, results and protocol framing. No relay timings enter the latency table.

| Phase | Client to server, bytes | Server to client, bytes |
| --- | ---: | ---: |
| Seed | 784,669 | 83,981 |
| First reads | 2,039,413 | 80,300 |
| Repeat reads | 324,045 | 57,433 |

The host still scans its eligible SQL transcript and submits the complete authorized snapshot for upsert. The new SDK avoids re-embedding unchanged rows. A host that owns a change feed could submit only deltas. This experiment did not measure that architecture.

## Application code

The base is Gedik `d1e001337c410a6a65379465f4790497730c229f`. The five modules are `history.py`, `recall_selection.py`, `memory_profile.py`, `memory_controls.py` and `weekly_memory.py`. Counts are physical lines with comments and blanks. The original Git diff totals were extended by the adapter deltas from C using `git diff --no-index --numstat`. All server changes, including E's nine net lines in `neon.py`, appear in the last column.

| Arm | Selector lines | Five modules, net added | Saved vs A | All server code, net added |
| --- | ---: | ---: | ---: | ---: |
| A | 155 | 731 | 0 | 1,026 |
| B | 30 | 606 | 125 (17.1%) | 901 |
| C | 116 | 687 | 44 (6.0%) | 982 |
| D | 92 | 670 | 61 (8.3%) | 965 |
| E | 99 | 687 | 44 (6.0%) | 991 |

B's 125-line saving remains out of reach here. D and E remove custom matching, ranking and the temporary Markdown mapping. They still need local E5 locking, provider failure handling, host filtering, resolver wiring, source identity and tenant boundaries. E also connects to PostgreSQL and invalidates its separate cache after source revocation.

The later preference API in `b896ce0` supports source IDs, targeted source purges and explicit removal. These may replace the application's `source.*` preference markers. No additional saving is counted. The application must still validate names and presentation fields, preserve manual overrides and weekly consent, authorize historical records, maintain the transaction ledger and coordinate rollback of host-owned state.

## Reproduction

The host was an Apple M2 Pro with 16 GiB RAM and macOS 26.5.1. It ran CPython 3.12.7, SQLite 3.45.3, PostgreSQL 16.2, pgvector 0.6.2, psycopg 3.3.11, pgserver 0.1.4, ONNX Runtime 1.32.0 on CPU, NumPy 2.5.5, tokenizers 0.22.2 and pytest 9.2.0. The application used its original 384-dimensional multilingual E5 small quantized weights at revision `761b726dd34fb83930e26aab4e9ac3899aa1fa78`, verified against both digests in `app/semantic.py`.

The separate local evaluation kit is `/tmp/mrn-eval/gedik/gedik-replay.tar.gz`. It includes English measurement scripts and adapter patches. It contains no application repository, fixtures, credentials or model files. The SDK repository does not vendor the sibling app. Reproduction requires its Git snapshots, local model, installed web dependencies, locked Python dependencies cached for uv and Chrome. Extract the kit into a fresh short path and supply absolute checkout paths.

```sh
lab=$(mktemp -d /tmp/gedik-run.XXXXXX)
tar -xzf /tmp/mrn-eval/gedik/gedik-replay.tar.gz -C "$lab"
bash "$lab/replay.sh" "$SDK_CHECKOUT" "$GEDIK_CHECKOUT"
```

The harness uses Git archives and sets up the same hosted web build for all arms. It runs the benchmark functions in an observer wrapper without editing the original benchmark or tests. The principal commands inside the kit are shown below. Each database run creates an independent cluster and removes it on exit.

```sh
export G="$GEDIK_CHECKOUT"
export SDK="$PWD/sdk-c4e4421"
mkdir "$SDK"
git -C "$SDK_CHECKOUT" archive c4e4421 memory_remains | tar -xf - -C "$SDK"
bash setup.sh
bash build.sh
bash adapt.sh
py=C/.venv/bin/python
"$py" with_pg.py bash controls.sh
"$py" with_pg.py bash -c './run E ../native_init.py && bash test.sh A B C D E'
"$py" with_pg.py bash measure.sh A B C D E
"$py" with_pg.py bash extra.sh
```

`test.sh` runs `python -m pytest -q -rs --tb=short --junit-xml=...` with the hosted web build. `controls.sh` invokes the original search and controls probes as well as the two provider checks. `measure.sh` runs `bench.py` for each arm, then verifies all test identities and baseline selections in `compare.py`. The extra runs use `--wire`, `--plain` and `--plain --legacy`. The only differences between the five archived test suites are their application and SDK imports. The machine-local kit can be removed by temporary-directory cleanup.

### Later regression check

After the migration, preference and cascade changes, both complete suites and both controls probes were rerun against `4192e5c514950879c9c9ed91c8a189aea37d73e3`. The ordered test identities, pass and skip counts, two failed mock names and control outputs were unchanged. The latency and quality tables above use the earlier pinned search build. To repeat this check in the extracted lab after the initial run, use the same harness with a second source archive.

```sh
export SDK="$PWD/sdk-4192e5c"
mkdir "$SDK"
git -C "$SDK_CHECKOUT" archive 4192e5c memory_remains | tar -xf - -C "$SDK"
C/.venv/bin/python with_pg.py bash -c './run E ../native_init.py && bash test.sh D E'
C/.venv/bin/python with_pg.py bash controls.sh
```
