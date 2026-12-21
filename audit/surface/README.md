# Python API boundaries

The [index](index.md) lists **891 distinct source declarations**, including 575 production units. Each name links to its definition at [SDK d51d9a6](https://github.com/DorukhanArslan/memory-remains/tree/d51d9a60553250748dfba890224b619aa3a6eadd). The [machine-readable version](index.json) retains signatures, export locations, aliases, class fields and the exact Python inventory keys. The [review register](reviews.json) explains 198 declarations in 15 families, including every package-root export. It assigns a role to the public boundary only. A host method can also implement substantial native behavior.

| Role | All declarations | Production units | Interpretation |
| --- | ---: | ---: | --- |
| Host | 103 | 91 | Connects an application, session, model, scheduler or storage owner to the SDK. |
| Adapter | 31 | 23 | Converts Python values, provider inputs, events or framework messages at the interface. |
| Extension | 26 | 20 | A specific SDK interface or behavior documented in the implementation as an addition. The underlying feature can still have a native counterpart. |
| Contract | 38 | 4 | Public records, configuration, errors, settings and related helpers. |
| Unresolved | 693 | 437 | No role adjudicated in this index. This includes ordinary algorithms and some units independently reviewed for parity elsewhere. |

The counts answer which declarations a Python caller encounters. They do not measure equivalence, assign missing OpenClaw features, change findings or remove any unit from the main audit. For example, [Memory.search](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L165-L212) accepts session and project controls and can submit recall events. Its enclosing handle has a host role. Search behavior requires its own review.

## Counting rules

* The canonical package declares 36 root exports, 274 exports from subpackage initializers and 307 from regular modules. Static resolution follows relative and absolute named imports, including aliases. These 617 paths map to 574 unique declarations. The independent runtime check resolved all 617 exports in 34 modules to the expected Python objects. Runtime imports confirm identity only.
* The [wheel includes both namespaces](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/pyproject.toml#L58-L59). The [legacy loader](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_core/__init__.py#L9-L41) maps old names to the SDK. The root identity check succeeded. The index counts each implementation once and does not enumerate synthetic legacy aliases. This describes the checkout. The [installation guidance](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/README.md#L39) distinguishes the published package.
* Six additions come from the guides. The [integration guide](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L17-L28) names MemorySessionCatalog and ManagedHostSession. Its [automation section](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L55-L63) names IntentAudience and resolve_automation_reply. The [write guide](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L7-L21) reaches MemoryCurator through memory.curator() and SQLiteMemoryStore.reindex through memory.store. These last two names indicate the declared owner of the operation, without requiring direct imports from users.
* On selected classes the scanner follows public declared methods, properties, explicit constructors, call operators and context-manager methods. This yields 391 access paths to 311 additional declarations. The 827 public class field entries are metadata on their classes. Generated dataclass methods, inherited members, instance-only attributes, private overrides and every importable name in modules lacking an export list remain outside the measured count.
* The 3,334 canonical-package production units include private and nested behavior. The 575 selected units are a subset. The remaining 2,759 include implementation details and potentially useful submodule functions. This selection cannot determine whether a function is private by design. The source inventory retains those units.
* Four hundred thirty-seven executable entries still lack a role here. Review application-sensitive owners first, including [catalog tombstones](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/session_catalog.py#L1399-L1408), [index refresh](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/sqlite_store.py#L871-L898), [recall recording](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/consolidation/recall.py#L221-L490) and [hybrid merging](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/index/hybrid.py#L244-L471). Join the canonical symbol IDs to other evidence before deciding what still needs a semantic comparison.

## Rebuild against another inventory

The [scanner](./__main__.py) uses Python's standard library and never imports SDK code. Supply the matching SDK source and a plain or gzip-compressed Python inventory. The source supplies export values and import aliases that the inventory signatures omit.

```sh
python -m audit.surface --source "$SDK_CHECKOUT" \
  --inventory "$RUN/python.json.gz" --output .audit/surface
python -m unittest audit.surface.test_surface
```

Add `--revision` with the full SDK commit for permanent source links. This checks HEAD and package cleanliness. Otherwise links are relative to the supplied source tree. The scanner verifies the raw bytes of each inventoried canonical Python file. A mismatch stops extraction. Regenerate the inventory to include newly added files.

New declarations begin unresolved. Missing targets, changed evidence files and detectable unsupported export constructs produce a report and exit status 1. A changed owner or cited file withdraws the affected roles pending review. These conservative file fingerprints can trigger on documentation edits. They do not track transitive dependencies or infer an API rename. Review changed package initializers, guide references and the six manually selected additions separately. Reassign only the specific reviewed target IDs and update the evidence and file fingerprints together.

For a trusted compatible checkout with SDK dependencies installed, run the optional [runtime verifier](verify_exports.py) from that checkout with the generated JSON. It imports the active package and checks each explicit export and the compatibility root. It does not run client methods or verify member signatures. The static scanner can miss conditional, generated or side-effectful export changes. The runtime check only visits modules represented by explicit exports in the supplied index.

```sh
python -B -m audit.surface.verify_exports .audit/surface/index.json
```

## Reviewed families

The labels below apply to the exact targets in the register. They do not propagate to other functions just because those functions share names or directories.

### E01

**Narrow curation operations**

The SDK exposes named entry edits, directive replacement, daily appends and tool dispatch instead of requiring a host to provide unrestricted file tools. The operation interface and directive history are SDK choices. Publication safety and daily appends still have native comparison targets. The class documents the factory return contract. Its indexed subclass also wraps dispatch and appends.

Evidence for 15 declarations includes [`docs/usage.md#L7-L21`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L7-L21), [`memory_remains/curation.py#L1-L31`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/curation.py#L1-L31), [`memory_remains/client.py#L41-L80`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L41-L80).

### E02

**Extended layout**

An opt-in layout adds a proactive preferences document and two workspace directories. The scope is the additional preset and filename. Original file ordering, access and related native personalization features need independent comparisons.

Evidence for 2 declarations includes [`docs/usage.md#L21`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L21), [`memory_remains/bootstrap/layout.py#L18-L28`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L18-L28).

### E03

**Subject-level consolidation**

The live facade runs recall, promotion, audit and repair inside a subject directory, with separate automatic and manual controls. The extension is the subject-specific entry point. Scoring, provenance and the three underlying phases remain comparable independently.

Evidence for 8 declarations includes [`docs/usage.md#L39-L66`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L39-L66), [`docs/feature_flags.md#L43`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/feature_flags.md#L43), [`memory_remains/live/consolidation.py#L1-L13`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/consolidation.py#L1-L13).

### E04

**Manual flush request**

HostKit can explicitly request a maintenance write outside the automatic token gate. Manual invocation has separate guards. The pinned host also forces admission during recovery, so this role does not imply an absence of native forced checkpoints.

Evidence for 1 declarations includes [`memory_remains/host/kit.py#L820-L855`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L820-L855), [`docs/host_kit.md#L36-L41`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L36-L41).

### A01

**LangGraph message conversion**

Five functions shape framework messages, usage, dispatch replies and repair input for Python callers. The host supplies graph persistence, tool permission and the model. A converted message alone cannot prove replay behavior.

Evidence for 5 declarations includes [`docs/integrations/langgraph.md#L53-L61`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/integrations/langgraph.md#L53-L61), [`memory_remains/adapters/langgraph.py#L1-L8`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/adapters/langgraph.py#L1-L8).

### A02

**Embedding callback and HTTP adapter**

The provider protocol and OpenAI-compatible implementation accept Python document and query callbacks. A deterministic fake exposes the same calling shape. The fake supplies no provider evidence. HTTP retries, media support, vector dimensions and provider selection need separate fixtures.

Evidence for 12 declarations includes [`docs/feature_flags.md#L14-L33`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/feature_flags.md#L14-L33), [`memory_remains/embeddings/base.py#L7-L39`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/embeddings/base.py#L7-L39).

### A03

**Session and turn serialization**

JSON conversion keeps SDK value objects usable in external session records and supports persisted reset and wake state. Serialization adapters do not certify interoperability of backing stores, migration or restart behavior.

Evidence for 7 declarations includes [`memory_remains/host/session.py#L1-L7`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L1-L7), [`memory_remains/host/session.py#L110-L154`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L110-L154), [`docs/host_kit.md#L30-L41`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L30-L41).

### A04

**Streaming and trace transport**

The live interface converts a stream into Python events and hands them to a sink. The JSONL sink accepts an optional payload redactor. A sink can retain original content. Transport conversion gives no blanket guarantee of redaction, privacy or provider ordering.

Evidence for 7 declarations includes [`examples/live_streaming.py#L43-L77`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/examples/live_streaming.py#L43-L77), [`memory_remains/live/__init__.py#L339-L385`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L339-L385).

### C01

**Package settings and layouts**

The package exposes a version, configuration, feature switches, supported workspace layouts and typed errors to callers. These declarations describe a Python contract. Concrete search defaults, path validation, migration and injection remain behavior questions.

Evidence for 16 declarations includes [`memory_remains/__init__.py#L1-L8`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/__init__.py#L1-L8), [`docs/feature_flags.md#L33-L45`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/feature_flags.md#L33-L45), [`memory_remains/bootstrap/layout.py#L1-L18`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/bootstrap/layout.py#L1-L18).

### C02

**Host exchange records**

Python objects carry model and tool inputs, receipts, session state, outcomes, reset information, audience identity and replay context. The records do not authenticate the sender or guarantee publication. Protocol implementations and their state transitions require separate analysis.

Evidence for 22 declarations includes [`docs/host_kit.md#L15-L24`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L15-L24), [`docs/host_kit.md#L55-L59`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L55-L59), [`memory_remains/host/session.py#L1-L7`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/session.py#L1-L7).

### H01

**Workspace handle lifecycle**

The Python handle selects the workspace and store, checks agent and provider settings and drains optional background work when closed. The optional background queue is process-local. Search and get expose core behavior and remain open in this role review.

Evidence for 5 declarations includes [`README.md#L43-L62`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/README.md#L43-L62), [`docs/usage.md#L56-L66`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L56-L66), [`memory_remains/client.py#L109-L163`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/client.py#L109-L163).

### H02

**Host-managed turns**

The kit composes preparation, scoped dispatch, session reset, heartbeat and flush requests around a caller-owned transcript. The host remains responsible for authenticated identity, permission checks, model calls and saving returned session state. The kit also calls core policy functions.

Evidence for 30 declarations includes [`docs/host_kit.md#L30-L53`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L30-L53), [`docs/host_kit.md#L55-L63`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L55-L63), [`memory_remains/host/kit.py#L718-L747`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L718-L747).

### H03

**Persistence and publication orchestration**

The runner surrounds model callbacks with dispatch, receipts and publication. The managed session separately coordinates the catalog and index. The synchronous runner and managed publisher have different visibility timelines. A wrapper role cannot establish storage durability, retry correctness or native scheduling parity.

Evidence for 40 declarations includes [`docs/host_kit.md#L15-L28`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L15-L28), [`memory_remains/host/lifecycle.py#L1-L6`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/lifecycle.py#L1-L6), [`docs/openclaw-2026-12-4.md#L11-L15`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/openclaw-2026-12-4.md#L11-L15).

### H04

**Local heartbeat worker**

The SDK runs callbacks on a worker thread, coordinates in-process activity and exposes start, close and job management to the embedding host. Cron due-time, ownership, cancellation, external activity and delivery guarantees remain independent contracts. This classification concerns the worker interface.

Evidence for 19 declarations includes [`docs/host_kit.md#L65-L99`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/host_kit.md#L65-L99), [`memory_remains/host/heartbeat_scheduler.py#L40-L70`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/heartbeat_scheduler.py#L40-L70), [`memory_remains/host/kit.py#L954-L973`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/host/kit.py#L954-L973).

### H05

**Live subject handles**

The Python application opens one handle per authenticated subject, prepares live turns and supplies optional summary callbacks. The host chooses identifiers and a workspace. Streaming, retention and the underlying retrieval algorithms each require their own checks.

Evidence for 9 declarations includes [`docs/usage.md#L39-L66`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/docs/usage.md#L39-L66), [`memory_remains/live/__init__.py#L388-L456`](https://github.com/DorukhanArslan/memory-remains/blob/d51d9a60553250748dfba890224b619aa3a6eadd/memory_remains/live/__init__.py#L388-L456).
