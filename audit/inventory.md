# Scope and source inventory

The [Python front end](inventory.py) and [TypeScript front end](typescript.cjs) read files as data. Neither imports project code. Run `npm ci --prefix audit --ignore-scripts` before invoking the audit CLI. Python uses the standard library AST. The TypeScript compiler version and package integrity live in [package-lock.json](package-lock.json). The compiler parses syntax without type checking or running build plugins.

## Reproduce the source counts

`python -m audit compare` writes compressed inventories. Read the actual run before drawing conclusions about coverage. From the repository root, substitute the path of a completed run for `RUN`.

```sh
python - RUN <<'PY'
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

for side in ("upstream", "python"):
    with gzip.open(Path(sys.argv[1]) / (side + ".json.gz")) as stream:
        inventory = json.load(stream)
    files = inventory["files"]
    symbols = inventory["symbols"]
    print(side, Counter(row["analysis"] for row in files.values()))
    print("Parsed files", Counter(row["role"] for row in files.values() if row["analysis"] == "ast"))
    print("Raw declarations", len(symbols))
    print("Units", Counter(files[s["file"]]["scope"] for s in symbols.values() if s["unit"]))
    print("Test definitions", Counter(Path(s["file"]).suffix for s in symbols.values() if s["test"]))
    print("Direct import edges", sum(len(f["dependencies"]) for f in files.values()))
    print("Dynamic or unresolved imports", sum(f["dynamic"] for f in files.values()))
PY
```

Use the repository identities recorded in each run. The [reference lock](../equivalence/reference.json) and [source manifest](references.json) identify the initial inputs.

## Boundaries

The measured checkout contributes tracked regular files. The front end ignores symlinks, virtual environments, dependency installs, bytecode, the audit tool itself and its workflows. Standalone fixtures without a Git root use recursive discovery. Parse failures abort acquisition. The selectors live together at the top of the Python front end.

* Python includes all tracked Python sources, including the compatibility namespace, adapters, host, examples, demo server, tests, verification helpers and maintenance scripts. TypeScript and JavaScript oracle probes under tests and equivalence are parsed separately from Python tests. The demo browser assets implement presentation outside the SDK.
* OpenClaw includes all tracked TS, TSX and JS family sources under the core extension, both memory host SDK trees, the memory source directory and optional memory extensions. A filename search and a second content search add memory callers, schema owners, providers and tests in the rest of the source, package, extension and test trees. This includes bootstrap, workspace, session, heartbeat, cron execution, compaction, redaction and flush integration. Root-specific selectors are independent of OpenClaw package exports.
* General orchestration and administrative APIs have no direct SDK contract. In mixed modules discovered only by content, implementation and test counts retain spans containing a memory contract marker. Other declarations remain discoverable in the raw symbol set. This heuristic can miss helpers whose memory responsibility is visible only in a caller. Review mixed modules manually during upgrades.
* Optional backends and plugins and the host have separate scope labels. Browser UI, localization, general runtime memory pressure and in-process registry helpers are platform context. These files can contribute evidence to the graph without becoming missing SDK features. Test, example, verification, generated and vendor roles are excluded from production unit counts.
* AST rows supply the code denominator. The transitive graph also retains platform files as dependency rows with byte fingerprints and TypeScript preprocessor import edges. Resource rows include lock files, plugin manifests, verification inputs and memory QA scenarios. Both extra row types use their raw hash in the AST slot, do not add declarations and must be counted separately.

## Reading a symbol

The key consists of its repository-relative path, a hash sign and a lexical qualified name. A numeric suffix resolves repeated names in source order. Line and end positions are one-based. Python starts at the first decorator. Names and scopes survive ordinary line movement. Anonymous callback order, renames and moves need review. Curated mappings carry independent identifiers.

`kind` distinguishes declarations and executable bodies. The raw rows include internal functions, class members, nested definitions, arrow functions, callback sites, top-level bindings, types, enums and fields. `unit` selects nonempty production callables, including substantive callbacks. Inline expressions and local values remain in their containing syntax tree. Control-flow counters and feature labels are triage hints. SQL, schema, configuration and prompt labels come from text within AST spans, including nested code and comments. A file-level domain is only a navigation aid. A module can serve several contracts.

`calls` records syntactic call targets. Python resolves absolute and relative imports against tracked modules and package initializers. TypeScript uses relative paths, JavaScript-to-TypeScript source suffixes, tracked compiler path aliases, re-exports and literal dynamic import edges. Package installs, barrel exports, indirect callbacks and dependency injection can affect runtime binding. This is a file dependency graph with lexical call hints, without whole-program type or dispatch resolution. A dynamic flag records detectable uncertainty, including nonliteral imports and reflection. Its absence cannot prove a closed graph.

Raw source, syntax tree, signature and rename-candidate fingerprints serve different purposes. The latter drops the declared name where possible. An unchanged tree cannot prove caller policy, provider behavior, evaluation order under concurrency or persistence outcomes. Keep the byte hash and inspect dependency impacts even for layout-only candidates. Test definitions and their limitations are described in [test-pairs.md](test-pairs.md).

## Extraction benchmark

On the initial four-vCPU Cloud worker with Node 24.19.0, the development pass took approximately 20 seconds for the SDK tree and 51 to 111 seconds per OpenClaw tree. Timings measured a single call to `inventory` before report serialization under concurrent load. The largest Python process peak during extraction was approximately 255 MiB, excluding the Node subprocess. This measurement preceded the final expansion to explicit guard, timeout and redaction files. Use these timings for initial sizing only. Cache loading, source verification, differential execution, report generation and package installation are separate costs.

Run `python -m unittest discover -s audit/tests -p test_inventory.py` to check both parsers, isolation, alias edges and fingerprint changes.
