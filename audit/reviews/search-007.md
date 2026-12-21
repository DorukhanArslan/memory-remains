# SEARCH-007 · Closed-worker recovery instructions

On December 21, 2026 the project maintainer approved retaining the Python recovery message and updating only the active fingerprint for `search-unavailable/worker`. The [decision](../deviations.json) is DEV-SEARCH-007. The default SDK returns a raw `MISMATCH` and the audit keeps the exact observation `OPEN`.

## Boundary

The fixture supplies the error `closed` with the trusted code `SQLITE_READONLY_WORKER_SCOPE_CLOSED`. Both runtimes report that the storage scope closed. Only `action` and its copy in `debug.action` differ.

* The default Python host advises reopening the memory store or restarting the host. A retry in the same process may see the cached failure for up to a minute.
* With `OPENCLAW_COMPAT_RUNTIME_IDENTITY`, the entire result must match the [pinned reader](https://github.com/openclaw/openclaw/blob/ba32dcf00fb71074f3e8bac94d14c1cb009430a0/extensions/memory-core/src/tools.shared.ts#L69). Operators can reload memory-core or restart the Gateway.

This approval excludes other diagnostics, message-only lookalikes and changes to either action. Keep the [host recovery contract](../../docs/host_kit.md) and the pinned comparison independently testable.

## Evidence

[PR #151](https://github.com/DorukhanArslan/memory-remains/pull/151) corrected the original provider diagnosis. [PR #234](https://github.com/DorukhanArslan/memory-remains/pull/234) exercised both hosts. The [replayed revision](https://github.com/DorukhanArslan/memory-remains/tree/e8fbbb5d584f46af8d7d045f88205b5e34ce2e3e) has the same SDK source as the reviewed revision in the input register.

| Observation | Full observation fingerprint | Current classification |
| --- | --- | --- |
| [Original provider diagnosis](../baseline/initial/evidence.json.gz) | `7c1b6f88df65633586d892d71d171031ae9a4f9375cae53aca11c901d430b2ae` | REGRESSION |
| [Reviewed Python guidance](../baseline/open.json) | `fbbfc5531cd66ecec50d3e3cfb24461030d72bf133b4aa7a1552e34cd523391d` | OPEN |

Run `python -m pytest audit/tests/test_worker_decision.py tests/integration/test_search_unavailable_diagnostics.py` for the archived pair, the host contract and drift checks. Follow the [live comparison instructions](../README.md) to replay the pinned implementation. The other five active fingerprints, all 340 inputs and the original oracle values are unchanged.
