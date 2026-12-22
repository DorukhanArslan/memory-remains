# Source reviews · December 22, 2026

We reviewed [SDK 9722e4df](https://github.com/DorukhanArslan/memory-remains/tree/9722e4df3e84901dab14436ae50b1c77aeb7b1f7) against [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). Each record names its source endpoints, test files, current behavior and limits. The review covers [deletion](deletion.json), [lifecycle](lifecycle.json), [incognito](incognito.json), [search](search.json), [host integration](host.json), [flush](flush.json) and [redaction](redaction.json).

| Review outcome | Records | Meaning |
| --- | ---: | --- |
| corrected | 30 | The original failure no longer occurs in the reviewed scope. |
| aligned | 15 | The inspected branches agree within the stated boundary. |
| decision | 13 | A host or project choice remains, including cases with insufficient evidence. |
| approved | 1 | The maintainer accepted the specific recovery instructions in [SEARCH-007](search-007.md). |
| optional | 5 | The pinned capability is absent, opt-in or limited to part of the path. |
| safeguard | 5 | The SDK enforces an additional constraint or protection. |
| extension | 2 | The SDK supplies an additional execution model. |

The outcome answers what happened to the original finding. The separate status describes the relationship to OpenClaw. For example, RISK-001 preserves adjoining content more often than the pin, LIFE-005 verifies SDK privacy without certifying the upstream host and PRIV-002 exercises a Python extension. The SDK default worker action in SEARCH-007 remains an open comparison. HOST-011 retains the strict SDK default alongside the explicit OpenClaw calendar. The [controlled reopen replay and closeout](closeout.md) explain the warning on an unchanged workspace, the seven deliveries and the remaining host choices.

The [decision register](../deviations.json) has two approvals. PRIV-001 covers four existing masking routes and SEARCH-007 covers two fields of one worker result. Two decisions need review and two are proposals. Priorities describe the impact of each scenario if it occurs.

## Verification and history

The review binds 248 Python references and 168 upstream references to declaration lines, including the replacements in LIFE-004, SEARCH-005 and SEARCH-030. 327 test references point to 211 distinct files across the two projects. A test link states relevance. Each verification field describes the actual scope exercised or inspected.

Run `python -m audit check` and `python -m pytest audit/tests` for the registry and expiry controls. Follow the [live comparison instructions](../README.md) to verify the current inventories, source lines, test paths and observation results. The generated findings report records each outcome and its verification. A different reference or a change to either measured inventory expires all 71 judgments, including previously aligned records.

The [original evidence](../baseline/initial/evidence.json.gz), [mapping archive](../baseline/initial/mappings.json.gz), historical studies and product change inventory retain their own revisions. The source review updates only the SDK commit and inventory digest in the [input register](../baseline/inputs.json). The 340 frozen inputs and expected OpenClaw values remain unchanged. Runtime observations use their own active fingerprints. A fresh source review does not establish full runtime equivalence or discharge the separate product coverage queue.
