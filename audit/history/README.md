# What survived the reference changes?

This review follows the merged SDK at [d51d9a6](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd). The archived September and December 3 results are historical records. The [replay](replay.json) is a new execution against [OpenClaw ba32dcf](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0).

## Unit of account

The [fresh verification record](verification.json) reproduces all six archived-case and prompt captures byte for byte. The command exited with 1 because known differences remain open.

The [original design](https://github.com/DorukhanArslan/memory-remains/blob/c605df4a43d3fda8a528add37faf528472b53d83/docs/superpowers/specs/2026-05-03-openclaw-memory-python-port-design.md#L13-L15) targets 7f67980 and requires recorded deviations. The later [September scope](https://github.com/DorukhanArslan/memory-remains/blob/d607da18f5cc5f140a44113558110ab30b1613af/equivalence/scope.json) specified 64 requirements with two scored conditions each. One condition could rely on dozens of examples. One example could support multiple conditions. Some diagnostic examples earned no credit. The December 4 baseline compares named observations. A single observation may contain several search results, phases or queries. The current release gate also evaluates separate tests.

| Target and evidence | Unit | Result | Limitation |
| --- | --- | --- | --- |
| [v2026.9.9 independent recount](https://github.com/DorukhanArslan/memory-remains/blob/55431924b700793770516bb1dd50f7edf82f11e6/independent-review/first-recall/independent-46170496898.json), PR 37 | 128 conditions, 1,674 registered examples | 125 conditions verified. 1,671 examples matched, three differed. | Three conditions had no scoring case. These are separate from the three mismatching diagnostics. The full assessment did not pass. |
| [v2026.12.3 report](https://github.com/DorukhanArslan/memory-remains/blob/d47254724413848ada25667f55b98d4e6ae4c68d/independent-review/december-2026/comparison.json), PRs 44 to 52 | Same scope and input catalog digests, SDK f5d0263 | 59 verified, 68 unmeasured, one mismatch. Of 919 attempted examples, 899 matched, 19 were blocked and one differed. 755 were unattempted. | The archived review found 31 mandatory rules contradicted by the newer reference and three unassigned conditions. The 94-condition ceiling was theoretical. The remaining 35 open conditions had no such decision. |
| [v2026.12.4 stored smoke file](../../equivalence/targets/current/evidence.json), SDK f0dd3a0 | 54 observations | 50 matches and four registered-secret masking differences. | The file records smoke mode, with fullScopePassed false. It predates the SDK rename, the latest scheduler and automatic Dreaming. |
| [Re-executed smoke](smoke.json), SDK d51d9a6 | 54 observations, official package and source | 50 matches and the same four masking differences | Explicit Vitest project selection. This run did not set fullScopePassed. |
| [v2026.12.4 release selection](../../equivalence/targets/current/coverage.py), SDK d51d9a6 | 37 modules, nine groups, 92 pytest cases | [All 92 passed](release.json) with no skips or missing IDs | A passing module does not prove equality for every behavior it touches. |
| [New replay](replay.json), SDK d51d9a6 | 212 archived inputs, associated with 17 legacy conditions | 206 matched on the stated projections, six differed in fallback FTS expressions | The contracts differ from the archived harness. No historical condition score was reinstated. |
| [Transcript replay](transcripts.json), SDK d51d9a6 | 79 historical inputs, including six reset-only diagnostics | 78 matched. One had different indexed text and hash. | The default and compatibility identities agree. They are two runs of the same inputs. |
| [Filesystem replay](discovery.json), SDK d51d9a6 | 76 historical inputs, including operational errors and filesystem changes | All ordered snapshots, callbacks, error envelopes and fault records agreed | Linux filesystem. Mutations occur at selected scan boundaries. |
| [Budget and tool helpers](contracts.json), SDK d51d9a6 | 175 inputs | 172 matched. Three runtime-specific messages differed. | These are helper calls with a second identity check for unavailable search. No dispatch to a real provider. |
| [Portable vector scorer](vectors.json), SDK d51d9a6 | 40 historical inputs | 12 scalar results and 28 SQLite candidate probes agreed | CPU fallback. The sqlite-vec fast path has a separate precision contract. |
| [Restored prompt cases](prompts.json), SDK d51d9a6 | 32 scenarios from the deleted prompt integration test | Eight empty sections matched. All 24 nonempty sections differed. | Fourteen inputs overlap the separate recall-prompt probes. Count each matrix separately. |

[The complete crosswalk](crosswalk.json) joins all 128 IDs and describes what remains to check for each. Of the 125 September conditions that passed, **59 passed again on December 3, 65 went unmeasured and one had a mismatch**. The single failed condition was transcript filtering with 78 of 79 examples matching. The three unassigned conditions stayed unmeasured. They concerned reset-note collisions, identity reuse after redaction and heartbeat scratch recovery. Concurrent reset notes survived in a separate December experiment. A failure path remained unexercised. Registered-secret masking still needs its own policy, independent of object identity. The shared-profile migration boundary needs a host decision.

[Bridges](bridges.csv) are manually reviewed at requirement granularity. Module stems resolve under tests/integration/test_*.py, unit stems under tests/unit/test_*.py. Related observations and test modules point to the nearest current surface. They indicate where to look for a replacement check. They do not certify preservation of an old condition. The old catalog excluded daemon startup and transports, browser UI, channel and CLI integrations, plugin packaging and registration, OS scheduling, authentication, vendor internals, private SQLite format compatibility and Python-only conveniences. Observable memory admission, durability, ordering and error effects remained in scope. See catalog.excluded in the crosswalk for the exact boundaries.

The five new archive replays cover **582 distinct cases** from the 919 attempted on December 3. They touched 28 condition IDs. On the stated projections, 572 matched and ten differed. Another 337 attempted examples remain outside this replay, as do 755 never attempted on December 3. Carry forward the input definitions and original scope for review. Invalidate earlier verdicts when the reference, SDK, harness, host assumptions or catalog changes.

The 28 historical IDs with fresh examples comprise 27 of the 59 verified December 3 conditions and its one mismatch. None of the 68 then unmeasured conditions acquired direct historical inputs in these replays. The 32 remaining verified conditions have only related current tests or observations in this analysis. Six IDs have no direct smoke or release link in the reviewed crosswalk. Both conditions each for tokenization, FTS query generation and BM25 fall into this group. Those six now have fresh comparative inputs. A live end-to-end search still exercises parts of these algorithms indirectly.

## Which old rules still make sense?

The [retirement review](retired.csv) covers all 31 conflicts in the archived December 3 ceiling. This audit assigns **four conditions to obsolete inputs**, **18 to superseded rules** and **nine to recheck**. These are recommendations for replacing tests. The 94-condition ceiling remains the historical authors' calculation. It relies on conclusions of different strengths.

- Template bytes and the scheduled maintenance listener list belong to a particular release. Refresh the package inputs and ask whether the resulting prompt or scheduled action still satisfies its purpose.
- A fixed refusal can become misleading when the reference safely repairs the index. A frozen provider-overflow expectation can fail before the provider is called. Observe admission and downstream effects separately.
- The absence of cache rows under one schema, a failure injected into the wrong connection and rejection of an input by a CLI before a planner executes leave questions open. Preserve the old requirement and exercise the active owner before declaring it obsolete.

The reconstruction verifies the older issue review against the final December comparison digest. It checks all 114 cited line ranges across 69 Git files, then places the relevant frozen links beside each disputed condition. The earlier review began at 55 verified conditions. Recovery and flush changes raised the final count by four. Its earlier issue labels cannot be treated as final verdicts.

## Timeline and loss of executable coverage

- [1d0f159](https://github.com/DorukhanArslan/memory-remains/commit/1d0f1599fd24ef371b5707a6c4940e9758b1b01e) added USER.md editing and the test retaining superseded text. [582f5bd](https://github.com/DorukhanArslan/memory-remains/commit/582f5bd8a4f4f0c97348fccc49c23d9320724da5) aligned the search tool to v2026.9.9. Both are evidence of older assumptions.
- [fc01f88](https://github.com/DorukhanArslan/memory-remains/commit/fc01f8868d4ec6d493cde1241c8989f30c36444f) switched active comparison to v2026.12.4 and began with session behavior. The historical source map remained tied to September. c3ed64f replaced development records. [fac94ce](https://github.com/DorukhanArslan/memory-remains/commit/fac94cef72e0a2c3d88daaccbb9000d2768488a0), merged through PR 64, removed the old gate, the 128-point scope, its oracle adapters and the historical comparison workflow. The new target then tracked session history, compaction and tool replay.
- The retirement diff deleted **535 files under equivalence and 201 Python test modules**. The latter include 167 equivalence, 30 integration, three parity and one demo module with 1,320, 273, eight and 20 statically named test functions respectively. The [inventory](crosswalk.json) records every deleted module. Counts use Git deletion status and Python AST functions beginning with test_. They exclude helpers, parametrization and changed files. They cannot measure the loss of distinct behaviors, since replacements and overlap exist.
- PRs 65 to 69 added memory operations, four provider routes, background indexing, vector and hybrid retrieval, and forget during refresh. d84a3ad recognized the four specific masking outcomes. b31587d and dbe558d brought explicit release tests into the gate. PRs 124 and 125 expanded scheduling and automatic Dreaming afterward. The release list includes heartbeat policy and managed Dreaming. The new automatic opt-in still relies on separate Python tests.
- [c16d46c](https://github.com/DorukhanArslan/memory-remains/commit/c16d46cfac64eb0ac52a4d0b6520af24ed15744d) removed the v2026.9.6 label from the prompt parity test while retaining the old literals and a comment promising an integration check. The [32-scenario oracle](https://github.com/DorukhanArslan/memory-remains/blob/c3ed64f659411356e64abc80d62ffd4a62053122/tests/integration/test_openclaw_ts_oracle.py#L1343-L1360) comparing all tool subsets and citation modes had already been deleted.

## Where a green test misleads

All [188 focused existing tests](focused-tests.json) passed with zero skips, including the examples below. This demonstrates how the assertions can coexist with unresolved differences.

| ID | Existing evidence | Missed case and recommended check |
| --- | --- | --- |
| H01 | [Prompt parity](../../tests/parity/test_prompt_section.py#L5-L23) compares local text to literals. [Reset tests](../../tests/integration/test_session_reset_prompt_source.py#L35-L80) reconstruct a different prompt from strings. | [The recall builder](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L133-L162) limits retrieval to missing context. The restored matrix fails for every nonempty section. Exercise the final prompt supplied to the model as a follow-up. |
| H02 | [Search parameters](../../tests/unit/test_memory_search_params.py#L90-L98) exercise camel case and snake case. [Hybrid fixtures](../../tests/integration/openclaw_hybrid_ranking.probe.ts#L15-L20) map a local limit field to maxResults. | The [pinned argument preparer](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L94-L111) accepts limit as its third choice. Test raw inputs, including collisions, null and invalid values, before dispatch. |
| H03 | [Curation](../../tests/unit/test_curation.py#L536-L553) explicitly requires retaining a superseded directive adjacent to its replacement. | [User guidance](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/docs/concepts/user-model.md#L549-L557) places history outside USER.md. This is a documented policy conflict. Check the file and next-turn prompt separately before changing the SDK extension. |
| H04 | [Keyword tests](../../tests/unit/test_keywords.py#L1-L42) cite 4c42815348. [CJK tests](../../tests/integration/test_cjk_retrieval_source.py#L7-L25) use distinct terms or separated scripts. | The new mixed-script replay found six query differences. Include contiguous Han and ASCII, six-term truncation and SQL results. |
| H05 | [Parity search tests](../../tests/parity/test_search_algorithms.py#L44-L66) call mmr_rerank and only constrain first place and membership. [Dreaming tests](../../tests/parity/test_dreaming_parity.py#L18-L42) synthesize signals with a fake embedder. | Use the production apply_mmr_to_hybrid_results path and compare the entire order. Seed staged data via the real light phase for lifecycle claims. Fake embeddings isolate ranking but cannot establish provider parity. |
| H06 | [The equivalence tests](../../tests/equivalence/test_current_target.py#L10-L48) replace the runner, identity checks and observations. Other tests in that module call native=False. | These are useful harness and SDK regression checks. Require the actual paired run separately. A stubbed pass cannot validate the pin. |
| H07 | [Release summarization](../../equivalence/targets/current/coverage.py#L40-L68) checks that each module has passing cases. [The reproducer](test_history.py) leaves one passing case. | Deleting a case within a nonempty module can still pass. Compare distinct collected IDs with a reviewed list and investigate removals or changed parametrization. Keep skipped tests and infrastructure failures separate. |
| H08 | [Offline CI](../../.github/workflows/offline.yml) clears the oracle location. The separate [native comparison](../../.github/workflows/equivalence-december.yml) is manually dispatched. | The measured offline run had 3,809 passes and 51 skips. Forty-nine cases required upstream source and two required live models. None of these skips earns differential credit. The constant test runs outside the release list and checks only three values and a prompt fragment. |

## Release test selection

The [reviewed selection](release-cases.json) distinguishes **92 collected IDs** from 92 independent paired experiments. Thirty-two tests run both implementations in a single case. Twelve more parameter pairs exercise the SDK and the reference in separate calls. Thirty-two cases test the SDK only. Three compare source string literals. One contrasts optional trigger behavior. A test can require a difference or exercise several scenarios. [Case collection](check_cases.py) confirmed all 92 names, no changes and no duplicate IDs. It exits with 1 for a changed set and 2 when pytest collection fails. Review changes before editing the catalog. A case can still change under the same ID, so source fingerprints must also be reviewed.

Fresh runs use the [current catalog](check_cases.py) for both collection and [release review](release.py). Its 101 IDs include the original 92, seven SDK-only foreground recovery variants added in [PR #160](https://github.com/DorukhanArslan/memory-remains/pull/160) and two paired Active Memory probes. The archived review uses [the original 37 modules](release-suites.json) from [the historical SDK](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/equivalence/targets/current/coverage.py). Current reviews require all 39 modules, including both new probes. New reports include the effective mapping in `caseCatalog`. The `catalogSha256` digest covers that mapping as compact, sorted, ASCII-escaped JSON. The `frozenCatalogSha256` digest covers the original catalog file. The archived 92-case release report continues to use its original file digest.

The workflow named smoke also dispatches selected pytest modules in preceding steps. The [workflow](../../.github/workflows/equivalence-december.yml) omits [concurrent recall publication](../../tests/integration/test_recall_concurrent_publication.py) in that branch. The direct smoke command runs only the 54 observations. Full mode separately invokes the release suite list and collects JUnit outcomes. An archived smoke JSON alone cannot establish which of the preceding tests ran.

The [re-execution](smoke.json) used the exact release tag object, locked package installation and Node 24.22.1. The full document agreed with the earlier capture except for the SDK identity. This includes stored tool surfaces, seven fixture digests and both sides of all 54 observations. The four deviations are redactionOpenAI, redactionOpenRouter, redactionAnthropic and redactionGoogle. Synthetic registered values persisted in the upstream provider results while the SDK masked them. These differences are expected by the existing gate. New release decisions must evaluate that privacy boundary explicitly.

I stopped an initial full invocation during broad Vitest project discovery to keep the probe timeouts under control. The completed smoke invocation used the same native tests with the [owning Vitest project](focused.py) specified and required each selected spec to run. The [separate release run](release.json) used run_release_suites and the same focused project selection. It passed all 92 cases in 34 minutes 40 seconds. A second reading of the temporary JUnit output reproduced every group. The [case review](release.py) confirmed exact agreement with the collected catalog. These executions leave the standard full invocation unverified.

| Release group | Passed / collected |
| --- | --- |
| Session history, privacy and file selection | 10 / 10 |
| Compaction and foreground admission | 21 / 21 |
| Flush admission, persistence and cancellation | 8 / 8 |
| Index publication, recovery and isolation | 16 / 16 |
| Search, citations, providers and rankings | 6 / 6 |
| Dreaming, recall and forget | 6 / 6 |
| Heartbeat jobs and settlement | 18 / 18 |
| Reminders and pre-reply project memory | 6 / 6 |
| Trust and pattern masking | 1 / 1 |

## What the comparison projects away

The [current comparison](../../equivalence/targets/current/compare.py) checks the exact Git tree, tag object, release Node, archive integrity, lock and installed distribution files. The source install must separately use the frozen dependency lock. The JSON comparator preserves missing keys, array order and Boolean types. Known provider differences require both exact raw and masked shapes. The SDK masking assertion remains a separate gate even when both sides agree.

- [Memory observations](../../equivalence/targets/current/memory_probe.mjs#L25-L57) sort discovery, remove path roots and keep selected hit, citation and candidate fields. Sorting conceals discovery-order differences. The SDK and source can differ in unselected metadata or tool envelopes. [Indexed forget](../../equivalence/targets/current/forget-refresh.probe.ts#L23-L41) fixes embedding vectors and reads hit paths. Check physical FTS, provenance and vector deletion independently.
- [Retrieval](../../equivalence/targets/current/retrieval.probe.ts#L27-L75) substitutes the provider and controls FTS availability. The hosted provider's retry behavior and network failures remain outside that evidence. [Session results](../../equivalence/targets/current/session_probe.mjs#L65-L91) replace a generated checkpoint ID after verifying its persistence and reduce admission results to message content. Check duplicate ID and event-order behavior separately.
- [Compaction](../../equivalence/targets/current/compaction-tools.probe.ts#L94-L130) restores real replay paths while stubbing the provider and stopping at compactor entry. The comparator selects tool blocks and five tool-result fields. It stores definitions and replay allowlists separately in toolSurfaces. These surfaces do not determine observation_status. Full final requests and summary persistence need their own contracts.
- The [release suite](../../equivalence/targets/current/coverage.py) deliberately mixes expectations. Some tests assert stronger SDK clipping, masking or cancellation differences. Others exercise only the Python process. OPEN_BEHAVIORS is empty and supplies no evidence of completeness. Publication, PostgreSQL, optional plugins and authenticated service behavior must keep distinct dispositions.

## New differential evidence

The [driver](replay.py) loads inert case definitions from the SHA-256-checked archive. It calls [upstream TypeScript](replay.mjs) through the checkout's tsx loader and the actual Python implementations. It uses temporary directories for explicit file timestamps, a fixed clock where supplied, UTC, Node 24.22.1 and the locked workspace. Its input records retain the original case IDs, including diagnostic rows. Scoring is strict, with no numeric tolerance.

| Operation | Matched / executed | Comparison contract |
| --- | --- | --- |
| FTS | 18 / 24 | Compare both SQLite MATCH bindings for precise and fallback queries. Use the actual Kysely binding, including canonical variants. All 24 precise expressions matched. |
| MMR token sets | 23 / 23 | Compare sorted token sets. Preserve native insertion order in the record. Python exposes a set. |
| BM25 | 9 / 9 | Compare scores including named non-finite inputs. |
| MMR | 19 / 19 | Compare entire ordered result rows. Two disabled historical calls have no matching direct function switch. |
| Temporal decay | 10 / 10 | Compare result rows under supplied dates and session mtimes. Preserve NaN with a numeric tag. |
| Exact paths | 16 / 16 | Compare each matcher's specificity vector before SQL filtering. |
| Hybrid | 57 / 57 | Compare full merged payloads and selection when requested, including metadata and eligibility. Skip ten obsolete selector-only inputs lacking eligibility scores. |
| Markdown | 54 / 54 | Compare ordered line spans, optional entry spans and text, retaining raw IDs and hashes separately. Six helper-only inputs remain open. |

The replay serializes lone surrogate strings as code-point arrays under codePoints. Strings containing technical Unicode are escaped in full at JSON serialization, including any ASCII portions. This reversible transport runs after comparison. It keeps both sides readable in strict JSON clients.

**H04 reproduction.** Inspect fts-generated-02, 06, 10, 12, 13 and 14. The fallback query differs while the precise one agrees. The [upstream extractor](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/packages/memory-host-sdk/src/host/query-expansion.ts#L632-L670) keeps ASCII runs and forms adjacent Han pairs within each run. [The Python branch](../../memory_remains/index/keywords.py#L198-L203) collects all Han characters first. It can omit a technical identifier and insert a pair that spans the omitted identifier. The fallback planner limits expansion to six terms, so differences can move unrelated terms out of the query. The independent [end-to-end search replay](../reviews/search.md) shows a query that returns a different file. The direct query evidence establishes a compatibility gap. It does not estimate the frequency of wrong results in user workspaces.

### Recovering discovery order and error cases

The [SDK runner](discovery.py) creates separate temporary copies of the same physical input tree. The [native driver](discovery.mjs) calls the pinned production file enumerator through the public SDK. Extra roots can live outside the workspace but remain inside the temporary fixture. The matrix includes canonical root spelling, global UTF-16 order, FIFO entries, symbolic and hard links, globs, multimodal extra roots, hidden files, repair folders, real loop and overlong path errors. The replay preserves ordering and duplicates in each array. It compares every skipped-root callback argument, affected scan, file list and error name, code, message, path and nested cause. Only the random fixture directory prefix becomes $FIXTURE. Stack traces and non-public exception properties are outside the comparison.

The two processes redirect home-directory queries to their own fixture. For injected rows, filesystem operations can raise the archived error at a specific path or move a directory out of the workspace on first enumeration. Six injected failures reached the designated operation, one blocked subtree was pruned before a fault could fire and two directories disappeared. Three real OS errors brought the total to nine failing scans. Each failure matched, including its cause. Both complete runs produced byte-identical [records](discovery.json). Probe timing does not simulate a symlink substitution between discovery and use.

### CPU vector search, cancellation and SQLite snapshots

The [native probe](vectors.mjs) creates the columns consumed by the original searchVector fallback, binds the real codec and filter builder, and declares native KNN unavailable. It calls searchChunksByEmbedding. The [SDK probe](vectors.py) initializes the SDK schema and calls search_vector_candidates. It uses the SDK's own JSON representation for ordinary vectors and the supplied bytes for malformed blobs. Query scoring is binary64 in this pair. Scalars with non-finite results carry explicit numeric tags. The comparison covers every serialized row and its position. The native Node runtime reported SQLite 3.53.4 and Python reported SQLite 3.53.1.

Six cases expose fetch order through a SQLite view that records row IDs and returns each original embedding. The drivers exercise a pre-cancelled request, cancellation after 256 reads, mutations across the batch boundary and an external commit during payload hydration. Native injection uses the event loop. Python uses the scan's cancellation checkpoint. The two observers received the original payload while a second connection confirmed the replacement under WAL. Cancellation compares the supplied reason and absence of results. Both runs produced identical [records](vectors.json). This CPU path does not address the [separate indexed distance difference](../reviews/search.md) or independent KNN worker failures.

### Budget, argument parsing and read results

The [contract runner](contracts.py) sends one ordered input stream to [production TypeScript helpers](contracts.mjs). Start both processes fresh for every replay so process-local warning caches see the same call order. Every runtime constructs context files, injected-file stats, budget analysis, warning history and model-visible warning notices independently. Optional warning signatures and notices use null when absent. The comparison covers reported messages but excludes the optional secondary callback deduplication key, which the SDK does not expose. Seventy-five budget cases and two statistics-only cases matched. The budget runs included the personal USER.md cap at 3,999, 4,000 and 4,001 units. The four near-limit-ratio inputs and old warning-mode and max-files options remain useful negative controls. The current [OpenClaw budget owner](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/bootstrap-budget.ts#L171-L265) fixes the ratio and always shows a truncation warning. The [SDK](../../memory_remains/bootstrap/budget.py#L739-L764) retains old keyword arguments and ignores the superseded switches.

The same processes called the get and search helpers on 52 parser inputs, returning 16 parsed records and 36 matching errors with name, message and status. Absent optional fields are omitted at serialization. All 27 whole-file and sliced excerpt results and all 12 presentation cases matched. The presentation contract preserves map value order and citation fields. It excludes object identity. These parser cases start below alias preparation. They miss the limit alias difference in H02.

Three of seven unavailable-search inputs produced different guidance for SQLite support, agent deadlines and session migration. The archived adapter always supplied the OpenClaw identity. A separate check here shows that all seven match in that mode. The recorded primary result uses the default SDK identity and keeps the three differences visible. Review whether each host exposes the remedy its own message recommends. The [summary](contracts.json) keeps full examples for the differing rows and SHA-256 digests of the input and both output objects for every case. Optional raw output preserves all 175 records.

### Rechecking the single failed December 3 condition

The [transcript replay](transcripts.py) reads the 79 archived JSONL and reset cases, using [production OpenClaw exports](transcripts.mjs) and the [SDK file reader](../../memory_remains/session_corpus.py#L451-L469) on the same temporary bytes at the recorded mtime. It compares rendered text, one-based line maps, message timestamps, provenance, content hash, session kind, two generation flags, reset metadata, original observer events with timestamps and prefix-hash equality at negative one, zero, full length and one past the end. Missing optional generation flags mean false on this interface. Each side uses its own reset resolver for event arrays. Raw files have no SQLite reset generation. The check uses UTF-8, UTC and a fresh temporary state directory. It excludes SQLite catalog admission, physical path identity and cross-process races.

Of 73 assigned transcript cases, 72 matched. Six additional reset-only probes matched. The [summary](transcripts.json) records the same differing ID as historical review blob db8dd77b42c8c153b8a777917345ea36f66749f6. In session-projection-legacy-corpus-04, the upstream file reader retained fake credentials in projected text. Both Python identities masked them. Only the text and its hash differed. All three observers received the original three messages, including the unmasked synthetic value. The [SDK observer](../../memory_remains/session_entry.py#L655-L687) runs before content filtering and masking. Restrict access to that callback and test its consumers separately. This case is separate from the smoke test's four provider-tool cases, which use explicitly registered values.

The compact record stores a synthetic-value presence check, changed field names and SHA-256 digests of sorted, compact ASCII JSON for each input and output. The optional local raw file includes the fixture secrets and callback contents. Keep it outside published artifacts. The replay returns 1 while differences remain. Retain the stronger SDK masking pending a documented privacy decision.

### Restored prompt matrix

[The prompt runner](prompts.py) reads the deleted test from Git. It extracts the four tool names and two citation modes as literals without importing retired code. It passes the power set to the pinned exported builder through tsx and calls the SDK builder with identical inputs. It compares every line, including the trailing blank line. No output is normalized. The [capture](prompts.json) includes both ordered arrays. In the eight get-only cases, lines two and three differ. In the sixteen search-enabled cases, lines two and five differ. Only guidance for retrieval and partial results changes. Session routing, citation guidance and array lengths agree. The eight matching cases have neither memory tool. A minimal failure enables memory_search alone with citations on. The delivered model request remains a separate contract.

## Reproduction

Use a full SDK checkout including the archived branches, the locked Python environment, Node 24.22.1 and the source and package preparation in the [release workflow](../../.github/workflows/equivalence-december.yml). Set UPSTREAM to the absolute v2026.12.4 Git checkout and RUNTIME to the directory containing runtime/node_modules and the verified npm archive. Keep historical artifacts immutable by writing new results outside this directory.

```sh
git fetch origin refs/heads/audit/openclaw-2026-12-3 refs/heads/audit/first-recall-after-flush-20261128 refs/heads/verify/first-recall-after-flush-20261128
uv sync --frozen
mkdir -p .audit/history
uv run --frozen python -m audit.history.check_cases
uv run --frozen pytest -q audit/history
uv run --frozen python -m audit.history.reconstruct --output .audit/history/crosswalk.json
uv run --frozen python -m audit.history.verify \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history
```

[Historical verification](verify.py) executes the five archive groups and the prompt matrix in separate processes. It compares each row with its capture, records identity changes, writes group digests and reports the result in .audit/history/summary.json. A changed input cannot resolve an old failure. Known open differences require unchanged observations, runtime identity, archive, product tree and drivers. The check distinguishes missing cases, new differences, changes to previously matching output and resolved differences. The archived and prompt denominators remain separate. This optional historical verifier returns 1 for differences including known open findings or pending resolution review, 2 for invalid evidence, 3 for a driver failure, 4 for missing prerequisites and 5 for missing cases, changed inputs or changed source identity. Exit code 0 requires no open differences or unreviewed changes. A clean checkout with the current captures is expected to return 1. The smoke and release tests use separate commands.

For an individual group or optional detailed output, run the relevant command below independently. The last command runs the same release selection and checks its JUnit case IDs even when a module has passing tests.

```sh
TZ=UTC LANG=en_US.UTF-8 uv run --frozen python -m audit.history.replay \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/replay.json
TZ=UTC uv run --frozen python -m audit.history.discovery \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/discovery.json
TZ=UTC uv run --frozen python -m audit.history.vectors \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/vectors.json
TZ=UTC uv run --frozen python -m audit.history.contracts \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/contracts.json \
  --raw-output .audit/history/contracts-private.json
TZ=UTC uv run --frozen python -m audit.history.transcripts \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/transcripts.json \
  --raw-output .audit/history/transcripts-private.json
uv run --frozen python -m audit.history.prompts \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/prompts.json
OPENCLAW_ORACLE_REPO="$UPSTREAM" uv run --frozen pytest -q \
  tests/parity tests/unit/test_curation.py tests/unit/test_memory_search_params.py \
  tests/unit/test_keywords.py tests/integration/test_extracted_upstream_constants.py \
  tests/equivalence/test_current_target.py
uv run --frozen python -m audit.history.focused --smoke \
  --reference "$UPSTREAM" --node "$(command -v node)" \
  --release-runtime "$RUNTIME/runtime/node_modules/openclaw" \
  --release-archive "$RUNTIME/openclaw-2026.12.4.tgz" --report .audit/history/smoke.json
uv run --frozen python -m audit.history.release \
  --reference "$UPSTREAM" --node "$(command -v node)" --output .audit/history/release.json
```

The historical replay and the prompt matrix each return 1 when mismatches remain. Run each command independently to retain all results. The reconstruction reads the committed historical capture for d51d9a6. Re-running the replay from a newer clean SDK records that newer revision. Archive it separately. The optional focused wrapper passes the owning Vitest configuration and requires a matching spec, avoiding unrelated project discovery. It reuses the SDK's fixture writers, probes and comparison code. Use --full for the complete release selection. For release approval run scripts/check_equivalence.py with the standard project matrix. Neither focused nor standard release scope covers the entire memory system.
