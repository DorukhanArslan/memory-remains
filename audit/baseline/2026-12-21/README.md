# Review of 50 resolved observations

On December 21, 2026 we replayed all 340 original inputs on the [SDK at 5dcef2f9](https://github.com/DorukhanArslan/memory-remains/tree/5dcef2f97feb6b63288a1f1ccb63a7484d7840d7) against [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). We used the ordinary Python defaults. The [original run](../initial/evidence.json.gz) preserves the 56 initial mismatches, inputs and oracle values.

| Classification | Before review | After review |
| --- | ---: | ---: |
| MATCH | 284 | 334 |
| RECHECK_RESOLUTION | 50 | 0 |
| OPEN | 5 | 5 |
| REGRESSION | 1 | 1 |

[Each reviewed case](resolutions.json) records the original and current observation fingerprints, the change that explains the match and a regression test. We collected [raw pairs](raw.json.gz) in a second pass through the adapters. The 50 cases cover 13 contracts. In 41 cases the raw values agree. Eight embedding-order errors differ only in the caller label supplied to the reader. The custom-memory dreaming comparison covers the nine declared policy fields. These boundaries already applied in the original comparison. No oracle, fixture, projection or runtime mode changed.

The [six retained fingerprints](../open.json) are unchanged. Two intent-expiry inputs exercise strict Python dates, and four search-unavailable inputs exercise SDK recovery guidance. The worker message changed from the original mismatch and still counts as a regression. An ordinary comparison therefore continues to report a difference. This review makes no deviation decisions.

Run `python -m pytest audit/tests/test_resolutions.py` to check the raw pairs against the archived oracle, recompute all fingerprints and verify that restoring each old output triggers a regression. For a live comparison, follow the [audit setup](../../README.md) and run `python -m audit compare --fresh` with a new output directory.
