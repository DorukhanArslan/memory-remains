# Post-freeze impact

The [remote check](drift.json) resolved the published release and both main branches again at 22:22:27 UTC on 19 December 2026. The Python main tip remained `d51d9a60553250748dfba890224b619aa3a6eadd`. The 163 SDK branch references compared byte for byte with the initial listing. The open PR search still returned the archived experiment. The v2026.12.4 tag object and commit were unchanged. Latest stable remained v2026.12.16 at `012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76`.

A second end-of-run check at 22:24:39 UTC confirmed the same pin, release and upstream main, and the full SDK branch list again matched.

OpenClaw main advanced from [e3f342a97](https://github.com/openclaw/openclaw/tree/e3f342a97f426d678c3dc1cb656003ae71567b37) to [961524751](https://github.com/openclaw/openclaw/tree/9615247510cc9ee5b643d60e2c35567cdabcbe6a). The earlier revision is an ancestor. The delta contains 12 commits and 204 paths. A changed-file pass parsed 141 relevant or potentially relevant JavaScript and TypeScript paths and observed 936 changed declarations, six selected executable units. The prior import closure identifies 111 curated or probe records for conservative review. These are potential impacts. The closure can cross unrelated code in shared modules. It cannot prove execution or absence of a dynamic effect.

| Changes | Assessment and follow-up |
|---|---|
| [3d0a564958](https://github.com/openclaw/openclaw/commit/3d0a5649586fae896e3e5097d74cb9264614fe3f) | The idle and daily preserve-tail path now selects only entry IDs after the last reset. Confirm whether hosts want this policy before adapting it. [81 real boundary calls](../reset/README.md) across three revisions showed changed second boundaries in eight of 14 scenarios. Manual and cron controls stayed stable. Python consumed externally selected boundaries. Background result placement still differed on two of 27 calls at the later snapshot. |
| d9b49a13ce | Automatic summary requests are marked as compaction in model hooks. Inspect checkpoint billing and callbacks. Extend FLUSH-001 with ordinary versus automatic summary attribution. No change to the tested helper thresholds established. |
| 61b038fb6a | Session-history workers refresh their LRU and verified-prefix caches. Add cache churn beyond the working set and replay consistency checks. This changes host performance policy. |
| ae4a44527d | Recorded audio routing adds a native-audio flag to the model transport and excludes native audio from workspace attachment staging. Inspect source discovery and permissions before adopting structured media indexing. File classification alone would miss the host distinction. |
| ce496fd79e | An unsent WhatsApp delivery may retry after disconnect. Treat delivery uncertainty as a host responsibility. Exercise the retry boundary against [the heartbeat receipt tests](../heartbeat/README.md). |
| 67461c9fd7, ed65504822, 32abf24952, 37da3e3387, 2dadcaec56, 6e15cbc501, 9615247510 | Model shortlist, test fixture reductions, pull request update routing, UI and protocol visibility. No direct memory implementation change identified. Preserve schema compatibility review for gateway consumers. |

The [scheduled-monitor code path](monitor.json) reacquired the moving checkout and compared the full inventories. It found 4,389 units changed relative to the pin and 1,753 relative to stable. None of the 204 post-freeze paths touched the core extension, host SDK or native memory source roots directly. The monitor does not execute the candidate. A separate [explicit replay](replay_tip.py) on the reviewed tip then reran all 340 paired inputs. [Raw observations](tip.json.gz) have the same digest as frozen main. Of the 258 comparable outputs, all 258 remained unchanged. On the new tip 201 matched the SDK and 57 differed. The same 82 inputs still lacked a usable module. Exit 5 preserves their unavailable status. The independent reset replay detected a change beyond these portable contracts. This is why a static diff and additional path-specific probes remain necessary.

## Reproduction

Use the [history checkout procedure](../evolution/README.md) and an existing full run. The live discovery command resolves the current tips each time. Use the stored Git IDs to reproduce the old endpoints. The optional explicit replay refuses a different tip tree or product version. The missing-module outcome is expected at this recorded revision.

```sh
uv run --frozen python -m audit monitor --out .audit/live
uv run --frozen python -m audit.drift "$HISTORY" .audit/full --out .audit/latest-delta.json
uv run --frozen python -m audit.baseline.replay_tip --out .audit/replayed-tip.json.gz
```

Preserve the original acceptance decision. Revisit these changes on a release branch before adoption.
