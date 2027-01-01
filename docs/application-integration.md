# How much code does a chatbot need?

**The new Gedik integration saves 125 Python server lines against the original custom implementation.** The five memory modules save 159 lines, and 34 go back into database and request checks. The same 22 Turkish questions and six additional English questions produced identical ordered excerpts in the original application and both new storage paths. These measurements stop at the model input.

[Run the short example](../README.md#recall-a-previous-chat) · [Use the archive API](application_memory.md#search-an-approved-archive) · [Earlier A–E results](gedik-evaluation.md) · [Original seven SDK changes](application-evaluation.md)

## What changed in the six steps

The shared code lives under [memory_remains/application](../memory_remains/application). For the original six changes from `11f348d` through `80b4816`, all Python runtime edits were confined to that directory. The [later Active Memory port](active-memory-comparison.md) is measured separately. The existing retrieval pipeline still uses the ported hybrid merge and selection functions. These are host features. None of the six is a direct translation of a new OpenClaw API.

| Change | Earlier integration | New behavior and boundary | Relation to OpenClaw |
| --- | --- | --- | --- |
| 1. Retire sources | A delayed lookup could restore a forgotten row. Cache eviction left the ID reusable. | [forget_many](../memory_remains/application/provenance.py) retires IDs, including absent rows, and follows linked descendants. The host invalidates stale reads, model attempts and saves. | Both references have core forgetting. External database IDs and host revisions are SDK and application concerns. |
| 2. Publish a replacement safely | Replacing a subject directory discarded unrelated vectors and older deletion markers. | [stage_subject_update](../memory_remains/application/staging.py) preserves the record database, rejects unsafe paths and restores the previous projection on exceptions. | Both references protect workspace writes. Coordination with a host transcript transaction is an addition. |
| 3. Recall an approved archive | Each adapter constructed several parallel collections, updated records and mapped selected IDs back to text. | [recall_authorized](../memory_remains/application/archive.py) accepts an approved snapshot, checks ancestors, ranks and returns whole records in conversation order. A temporary workspace handles standalone ranking. | Both register search and read tools. Preselecting external SQL records for a planner is a separate host decision. |
| 4. Connect an encoder | Local wrappers handled batching, locks, cache identity and fallback. | [BatchEmbeddingProvider](../memory_remains/application/archive.py) adapts a symmetric encoder. [Retrieval](../memory_remains/application/retrieval.py) checks grants before each batch and query. An optional keyword floor keeps the hybrid threshold intact. | Existing embedding validation and hybrid ranking are reused. The Python callback and explicit fallback contract are SDK additions. |
| 5. Update preferences | Parallel fields tracked which chat supplied a value. | [Preferences.snapshot and patch](../memory_remains/application/preferences.py) validate per-field sources and migrate explicit legacy markers. A manual change detaches the edited value. Other sources survive. | File-backed user directives are familiar to both references. This typed, field-level approval API belongs to the SDK. |
| 6. Summarize a turn | Host code accumulated raw event dictionaries and inspected results. | [TurnStats](../memory_remains/application/stats.py) retains counters and known phase names. Live snippets remain sensitive and go only to the requesting host. | The pinned engine has Dreaming phases. Later upstream removed Dreaming. The counters describe this SDK's events. |

### What the deletion tests established

In the earlier D/E adapters a test paused immediately after the SQL read, forgot the source in another request and resumed selection. Both adapters returned the obsolete text and wrote the row back without a retirement marker. A fresh read alone missed this problem.

The replacement test interleaves the same operations on SQLite and on a disposable PostgreSQL server. Neither read returns the revoked fact. The old ID remains blocked, the unrelated fact survives, and older markers persist. Forced failures of the SQL update or note write roll back the staged change. Further checks revoke data between encoder batches, between planning and dispatch, and before a delayed local save. The independent review reproduced the original issues and rechecked the fixes.

The host still authenticates the owner, scopes SQL by customer, controls which claims are eligible, checks private mode, suppresses copied replies and controls the ledger. It validates user-facing fields and weekly consent. Neither the model nor the archive can grant these permissions. The SDK cannot discover an unlinked copy made elsewhere. `records.remove` remains a cache operation. Use source-aware retirement for revocation. Forgetting a memory leaves the application's original chat and transaction history in place.

For PostgreSQL, transcript flags, note storage and retirement share the host transaction. The read lock ends before model dispatch. For local SQLite, the single-process application serializes owner mutations and uses revision checks. Staging handles normal exceptions. Sudden termination between independent database commits needs a host recovery mechanism. A final revision check narrows the race with model dispatch. It cannot cancel an already submitted request or make a database check and an external network call atomic.

## How OpenClaw connects memory to chat

**A bot inside OpenClaw inherits an existing runtime.** The host selects a memory plugin, makes its tools available subject to policy and adds instructions to the model's prompt. Normal use of those tools does not require each bot to implement its own ranker. Gedik runs its own agent and needs approved SQL excerpts in the first planner input, before the model decides whether to call any tools.

| Internal step | [v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0) | [Main snapshot](https://github.com/openclaw/openclaw/tree/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2) |
| --- | --- | --- |
| Default plugin and registration | [Default slot](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/plugins/slots.ts#L18), [registerMemoryCapability and registerTool](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/index.ts#L314-L361) | [Default slot](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/src/plugins/slots.ts#L17), [capability and tools](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/extensions/memory-core/index.ts#L472-L515) |
| Host binds tools and assembles prompt | [Tool resolution](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/openclaw-plugin-tools.ts#L498-L545), [system prompt](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/src/agents/system-prompt.ts#L510) | [Tool resolution](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/src/agents/openclaw-plugin-tools.ts#L351-L410), [system prompt](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/src/agents/system-prompt.ts#L407-L412) |
| Ask the model to use memory tools when information is missing | [buildMemoryPromptSection](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/memory-tool-contract.ts#L133-L149) | [buildMemoryPromptSection](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/extensions/memory-core/src/memory-tool-contract.ts#L147-L159) |
| Optional retrieval before the prompt | [active-memory hook](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/active-memory/index.ts#L223-L316), [trigger and escalation](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/active-memory/index.ts#L454-L611) | [active-memory hook](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/extensions/active-memory/index.ts#L217-L305), [trigger and escalation](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/extensions/active-memory/index.ts#L435-L597) |

The SDK now includes an [opt-in port of the pinned Active Memory hook](active_memory.md). It runs above the search provider. The Gedik measurements below keep the original application route and do not enable this hook.

The separate `active-memory` plugin can run an early lookup, conditionally escalate and check the audience again before publishing. It existed in the pinned source. Its entry point and `trigger-recall.ts` together contain 639 + 434 lines in the release and 625 + 411 in the main snapshot. These files also cover policy, configuration and status reporting. They show where shared integration work lives. They do not measure the effort to add one chatbot. The core's own prompt hook handles standing intents. We found no equivalent single core call that owns Gedik's schema, permissions, ledger and approval decisions.

[Dreaming registration in the release](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/index.ts#L294) predates its [upstream retirement](https://github.com/openclaw/openclaw/blob/9d694aee6f32cf43483cee0f7f9fcadc9bd8eae2/docs/concepts/memory.md#L140-L155). The SDK retains the pinned behavior as an option. Main was checked at 2027-01-01 20:49 UTC. See [the earlier source comparison](application-openclaw.md) for the original port boundary and deliberate scoring differences.

## Counting the integration

The 125-line target came from B. The keyword-only selector saved those lines but passed 13 of 24 planner ingress tests. D and E retained quality but saved only 61 and 44 lines in the five modules. The new integration replaces repetitive work in three additional modules and uses one adapter for both backends.

The numbers below are **lines added minus removed relative to Gedik `d1e0013`**, including whitespace and comments. For example, `history.py` already had 408 lines. The table measures the additional code, not the file's full length.

| Gedik Python code | A, `40fad82` | New, `ecac992` | Lines saved |
| --- | ---: | ---: | ---: |
| recall_selection.py | 155 | 67 | 88 |
| history.py | 105 | 94 | 11 |
| memory_controls.py | 203 | 159 | 44 |
| memory_profile.py | 138 | 122 | 16 |
| weekly_memory.py | 130 | 130 | 0 |
| **Five modules** | **731** | **572** | **159 (21.75%)** |
| Remaining server code | 295 | 329 | −34 |
| **All of app/** | **1,026** | **901** | **125 (12.18%)** |

The new checks and setup cost 26 lines in `neon.py`, three in `graph.py` and five in `openrouter.py`. Directly comparing A with the new server gives 234 insertions and 359 deletions. Including the development source pin and generated lock file adds 28 net lines, reducing the saving to 97 if counted together. Tests, measurement scripts and documentation are excluded from both measures.

The SDK gained 895 production lines and removed 61 against `11f348d` (**834 net**), plus 915 test lines. Sharing this implementation reduces per-application work while increasing the combined maintenance surface for a single consumer. The migration still needs an application policy. The recommendation is to use one authorized archive call for external records and keep the core tools for agents that already own a tool loop.

## Selection and cost

| Fixed offline check | A with 0.4.0 | New SQLite | New PostgreSQL |
| --- | ---: | ---: | ---: |
| Ordered excerpts matching A | 22/22 | 22/22 | 22/22 |
| Required records retrieved | 16/17 | 16/17 | 16/17 |
| Relevant among selected | 16/18 | 16/18 | 16/18 |
| Complete positive questions | 15/16 | 15/16 | 15/16 |
| Unrelated questions with an insertion | 0/6 | 0/6 | 0/6 |
| Stale extras | 2 | 2 | 2 |
| First read document inputs | 17* | 53 | 53 |
| Repeat document inputs | 17* | 0 | 0 |
| First / repeat read median, ms | 44.38 / 43.34 | 66.08 / 52.51 | 35.83 / 28.02 |

All 24 planner ingress checks passed. A focused run combining archive retirement, planner ingress, private chat, controls, customer memory and weekly reports passed all 79 checks. The fixed 22 questions use 226 synthetic turns. The original near-paraphrase miss and the two stale values in corrections remain. The digest of the ordered results is `692bd749fa564676c35774dae44ad8d88adabd6d66f36471855ee74d1174991c` for all three.

The asterisk marks document counts from the [earlier instrumented A run](gedik-evaluation.md#embedding-storage-and-transfer-costs). The custom selector often avoided embedding when words matched closely. The new path spends more on first reads and reuses unchanged vectors on subsequent reads. A repeated query may still need an embedding. Timings cover recall open, read and close on a shared Mac with other work running. The PostgreSQL replay uses real hosted transcript reads and writes on a local socket with fresh workers. It copies synthetic turns without recreating all historical local note files. SQLite restores the local fixture including notes. These timings do not isolate database engine latency or measure a hosted service.

Six English questions written after implementation were run separately without adjusting the ranking policy. All three configurations agreed on all six, recovering three of four target records and adding one obsolete color. The commuting paraphrase was missed. Both negatives were empty. Digest `a1734f37025af8e4e0e9a0e599756d8389f796653b7e835cccd57792472d929a`. A small matched sample does not establish general accuracy or the correctness of generated replies.

## Test results and reproduction

| Suite | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Original 2,400 Gedik checks on new adapter | 2,397 | 2 | 1 |
| Additional Gedik checks | 15 | 0 | 0 |
| SDK full run at `9c70538` | 12,132 | 11 | 55 |
| SDK targeted application, packaging, examples and equivalence run | 322 | 0 | 0 |
| Separate pinned OpenClaw source checks | 17 | 0 | 0 |

Gedik's original tests and benchmark remain unchanged. The ordered original test identities hash to `cfc837855c42c2cdce773bac285b22786208e80a2b9b83a0555b675eb0d84ec6`. The two tests `test_do_not_embed_numbers_or_prior_questions` and `test_weak_word_overlap_does_not_exclude_a_semantic_match` patch the removed private `_semantic_scores` function and fail before selection. The new checks independently exercise the real provider boundary and controlled vectors. No numeric query or excluded row reached the encoder, and both the literal and semantic matches survived. The existing live market feed skip remains. The controls probe recorded zero private extractor or summary calls, writes or markers.

The eleven SDK failures match the [recorded 0.4.0 failure IDs](application-evaluation.md#sdk-regression-evidence) exactly. They concern four temporary path assertions, five SQLite expression-depth cases, one scope digest and one kernel append result. The 55 skips include 49 optional OpenClaw cases, four Linux-only cases and two live API cases. Separate source checks cover selected ranking, visibility, privacy, recall lifecycle, embedding reuse, prompts and write safeguards. They do not establish whole-project parity. The OpenClaw host wiring above was inspected in source. There was no cross-project chatbot run.

### Repeat the checks

Use local synthetic data, CPU E5 at revision `761b726dd34fb83930e26aab4e9ac3899aa1fa78` with checked file hashes, Python 3.12 and a disposable PostgreSQL 16 server with pgvector. No paid provider or production database was used. The sibling Gedik adapter commit is `ecac992`, the replay and new tests are at `8481f98` and the reproduction guide is at `4701dfd` in `docs/application-memory-integration.md`. The source SDK commits are `79b9902`, `5671782` and `70340d6`. The README test is at `9c70538`.

Run the [SDK suite procedure](application-evaluation.md#reproduction) on a case-sensitive scratch volume. For the focused run use the same disposable database and the following commands from the SDK checkout. The two OpenClaw pytest commands require a local OpenClaw checkout at the pinned SHA, Node 24.22.1 and dependencies installed with pnpm 12.15.0 using the frozen lockfile and disabled install scripts. Keep the optional oracle variable unset for the ordinary full run.

```bash
python -B -m pytest -q tests/integration/test_{application_hybrid,application_memory,application_postgres,record_forget,native_postgres,private_lifecycle,application_preferences_and_stats,authorized_archive,subject_staging,temporary_archive}.py tests/unit/test_{application_records,application_preferences,record_sync,preference_lifecycle,hybrid_strict,packaging,examples}.py tests/equivalence
ruff check . --no-cache
mypy --follow-imports=silent --check-untyped-defs memory_remains/application
python scripts/rename_project.py --check
git diff --numstat 11f348d HEAD -- memory_remains tests README.md docs
export OPENCLAW_ORACLE_REPO=/path/to/openclaw
python -B -m pytest -q tests/integration/test_{hybrid_ranking,private_index,session_visibility,recall_lifecycle,embedding_cache,turn_trust_masking,memory_get,session_reset_prompt}_source.py tests/integration/test_extracted_upstream_constants.py
python -B -m pytest -q tests/integration/test_memory_safeguards.py -k openclaw
```

From the Gedik checkout run the local setup in its guide. Use the identical hosted build for every suite. The local harness cleared credentials, blocked non-loopback Python sockets and used a disposable database. Run the following commands with the environment active.

```bash
python -B -m pytest -q tests/test_{archive_retirement,memory_ingress,private_chat,memory_controls,customer_memory,weekly_memory}.py
python -B -m pytest -q -rs --tb=short --ignore=tests/test_archive_retirement.py
python -B -m pytest -q -rs --tb=short
python -B -m scripts.verify_application_memory
python -B -m scripts.memory_archive_generalization
python -B -m scripts.memory_native_search_probe
python -B -m scripts.memory_native_controls_probe
git diff --numstat 40fad82 HEAD -- app
git diff --numstat d1e0013 HEAD -- app
```

The second command selects exactly the original 2,400 cases by excluding only the new file. The third runs all 2,415. The replay verifies the original benchmark hash and asserts both ordered result digests for the 22 cases. It also checks equality across storage paths on the six extra cases. To regenerate the reference, extract `app` and `data` from `40fad82` with `git archive`, copy the two benchmark modules `memory_native_benchmark.py` and `memory_archive_generalization.py` into `scripts/`, supply the same E5 files in `.local/model/` and run them with the published 0.4.0 wheel. Use the [earlier observer harness](gedik-evaluation.md#reproduction) for the reference document counts.
