# SDK responsibilities at 168ac0b4

This supplement records the primary responsibility of all 3,565 Python implementation units in the [measured SDK](https://github.com/DorukhanArslan/memory-remains/tree/168ac0b4ca5c49def15911ed332fc4e075c32ba6) against [OpenClaw v2026.12.4](https://github.com/openclaw/openclaw/tree/ba32dcf00fb71074f3e8bac94d14c1cb009430a0). Use it to locate a comparison or decide where an SDK feature needs its own contract. Keep this historical snapshot intact when a later revision adds or removes an endpoint.

The counts are definitions. Several definitions can implement one feature. A shared operation may have different defaults, state transitions or failure behavior. These assignments leave all formal audit decisions and the accepted reference unchanged.

| Domain | Definitions | Counterpart | SDK extension | Unresolved |
|---|---:|---:|---:|---:|
| [automation](automation.tsv) | 269 | 196 | 71 | 2 |
| [bootstrap](bootstrap.tsv) | 224 | 208 | 15 | 1 |
| [curation](curation.tsv) | 88 | 17 | 71 | 0 |
| [dreaming](dreaming.tsv) | 525 | 398 | 127 | 0 |
| [embeddings](embeddings.tsv) | 46 | 41 | 5 | 0 |
| [flush](flush.tsv) | 352 | 319 | 33 | 0 |
| [forget](forget.tsv) | 51 | 38 | 13 | 0 |
| [other](other.tsv) | 446 | 152 | 290 | 4 |
| [privacy](privacy.tsv) | 293 | 213 | 75 | 5 |
| [recall](recall.tsv) | 33 | 30 | 3 | 0 |
| [retrieval](retrieval.tsv) | 70 | 69 | 1 | 0 |
| [sessions](sessions.tsv) | 489 | 376 | 113 | 0 |
| [storage](storage.tsv) | 285 | 201 | 84 | 0 |
| [tools](tools.tsv) | 330 | 287 | 43 | 0 |
| [workspace](workspace.tsv) | 64 | 48 | 16 | 0 |
| **All SDK definitions** | 3,565 | 2,593 | 960 | 12 |

## Reading the tables

- `COUNTERPART` identifies an owner or rule in the pinned implementation with a comparable responsibility. Read the limit before writing a differential test.
- `SDK_EXTENSION` identifies an added SDK API, representation, integration or enforcement rule. A native operation can still exist for part of that responsibility. Examples include local workspace cooldown partitioning, precise rollback of an SDK receipt and additional checks before committing a curated edit.
- `UNRESOLVED` leaves the classification open. These rows include a session flag conflict and helper callbacks where the inspected evidence cannot establish a precise native owner or a separate product feature.

The first two fields supply a Python file, qualified name and inclusive line range. Use the portion before the first `#` in `endpoint` and append the `lines` fragment. The optional context fields hold space-separated file and line references at the SDK and pin revisions linked above. A dash indicates no additional context. Pin context for an extension can identify a nearby boundary. Each row includes its reason and limit. The units are grouped into source families for navigation.

The full audit assigned 3,333 single-sided Python records and linked 232 other Python units in existing mappings. Rows with multiple mapping IDs preserve all of those relationships. The role reflects one primary assignment, with an explicit SDK-specific responsibility taking precedence when a unit has both. The extra 222 native implementation units in existing mappings and the 8,554 single-sided native records have a separate denominator. Only 36 SDK and 35 native units have explicit bilateral probe bindings.

## Recheck or extend

Use [the full audit procedure](../../README.md) at the measured commit with the accepted reference. Run integrity verification even when the comparison returns a difference. From a checkout containing this supplement, pass the resulting inventory to the check below.

~~~sh
python - /path/to/verified/python.json.gz <<'CHECK'
import csv
import gzip
import json
import sys
from pathlib import Path

folder = Path("audit/reviews/sdk-roles-168ac0b4")
with gzip.open(sys.argv[1], "rt") as data:
    symbols = json.load(data)["symbols"]
expected = {
    k: v for k, v in symbols.items() if v.get("unit") and not v.get("test")
}
seen = set()
for path in sorted(folder.glob("*.tsv")):
    with path.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            name = row["endpoint"]
            unit = expected[name]
            if name in seen:
                raise ValueError(f"Duplicate endpoint {name}")
            if row["lines"] != f'L{unit["line"]}-L{unit["end"]}':
                raise ValueError(f"Changed source range for {name}")
            seen.add(name)
if seen != set(expected):
    raise ValueError("Incomplete SDK inventory")
print(len(seen), "unique current endpoints")
CHECK
~~~

The SHA-256 of the sorted UTF-8 endpoint names, each terminated by LF, is `1506eccd8779018af6e3c52af09967dea3f14504070461e0eb271fc03a67c20e`. A matching set only verifies identity and coverage of this register. For a new release, inspect changed dependencies and owner boundaries, recheck each affected source range and write a separate dated review. Use the [behavior register](../../scope.json), [correspondences](../../links.json) and [formal deviation register](../../deviations.json) to decide which cases need observations or explicit product decisions.
