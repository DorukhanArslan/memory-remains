# Reading the static comparisons

[The structural comparison](traits.py) helps identify implementation details worth inspecting. All of its rows have status `UNVERIFIED`. A matching threshold can guard unrelated operations. A different call name can be a language adapter. Use the referenced source, the callers and a differential observation to decide what a difference means.

## Scope and identity

* `mapping` identifies the row in the bidirectional manifest. The stable `T-` identifier uses that mapping ID plus the proposed candidate ID, when present.
* `basis=mapping` keeps an explicit group intact. Names from several functions on a side are combined for comparison. A one-sided group has an empty comparison and retains its available source facts.
* `basis=candidate` expands one unresolved name hint at a time. A name can be ambiguous. Both mapping directions can suggest the same pair. These records measure neither unique pairs nor implementation coverage. Unresolved units without candidates stay in the inventory and mapping manifest.
* The endpoint arrays retain symbol IDs, source lines, declaration kind, signatures and observed constructs. The scan only reads files selected by those endpoints. Each file must match the recorded SHA-256. The declaration digest distinguishes adjacent expressions on the same line. A missing declaration or changed file stops extraction.
* Use the enclosing run's source identities and staleness information. Recompute after an edit. Stable IDs are for tracking observations across runs and do not prove that the implementation stayed the same.

## Reading a difference

For the supplied [test fixture](tests/test_traits.py), the pin-shaped implementation checks `limit > MAX_COUNT` and Python checks `MAX_COUNT < limit`. Both contain the comparison `> MAX_COUNT`. The numeric declaration is 1000 on one side and 500 on the other. A different branch compares against -3 with different inclusivity. A useful follow-up exercises -4, -3, -2, 500, 501, 1000 and 1001 and verifies both returned values and error behavior.

The comparison uses `shared`, `upstreamOnly` and `pythonOnly` for nonempty sets. The `async` field contains the distinct declaration flags on each side. Individual source details remain available for each endpoint.

| Field | Meaning and limitations |
| --- | --- |
| `signature`, `parameters` | The inventory supplies the signature. Parameter names are syntax-level bindings including Python receivers and TS destructuring. Optionality and default expressions require reading the signature. |
| `calls` | Inventory call targets. Comparison uses the terminal spelling normalized to lowercase ASCII letters and digits, as for parameter names. Aliases, dispatch and overload resolution can change the actual target. |
| `numbers` | Numeric literals from the body and parameter initializers, including direct signs. Strings, comments, nested functions and type annotations do not supply limits. Values use parser spellings. Numeric conversion, exponent formatting and large integers can differ across runtimes. |
| `constants` | Uppercase identifiers with a same-file numeric declaration appended when available. This is a spelling lookup. Imported, computed, shadowed and reassigned bindings need separate resolution. |
| `thresholds` | Relational or equality comparisons with a direct number or uppercase identifier. A left-hand constant is moved to the right with the comparison reversed when the right operand is otherwise unrecognized. Operand identity, Boolean context and multiplicity are omitted. |
| `branches` | Inventory counts. Python includes loops and match statements. TypeScript counts if statements, conditional expressions and case clauses. Do not compare the totals as equivalent complexity measurements. |
| `events`, `errors` | Counts of explicit returns, awaits, raises or throws, handlers and finally blocks. The comparison uses event names. Error names are direct calls in thrown or raised expressions and may be factories. Implicit returns, propagated exceptions, recovery ordering and cancellation require further inspection. |

The scanner uses the existing audit TypeScript compiler and Python's standard AST parser without evaluating measured modules. Run `python -m unittest audit.tests.test_traits` after installing the audit compiler. The tests cover same-line expressions, an ambiguous reverse hint, a grouped mapping, missing counterparts, file drift, a changed comparison operator and stable evidence status.
