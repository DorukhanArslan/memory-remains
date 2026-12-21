"""Evidence, review and mapping semantics shared by the CLI, reports and CI."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import TypedDict

from .impact import fingerprints
from .sources import HERE, digest, read

STATUSES = (
    "VERIFIED_EQUIVALENT",
    "EQUIVALENT_WITHIN_TESTED_SCOPE",
    "STATICALLY_MATCHED",
    "PARTIAL",
    "BEHAVIORAL_MISMATCH",
    "MISSING",
    "INTENTIONAL_DEVIATION",
    "PYTHON_EXTENSION",
    "HOST_RESPONSIBILITY",
    "OUT_OF_SCOPE",
    "UNVERIFIED",
)
DECISIONS = {"PROPOSED", "APPROVED", "REJECTED", "SUPERSEDED", "NEEDS_REVIEW"}
DOMAINS = set(
    "workspace bootstrap tools retrieval embeddings storage sessions recall dreaming curation forget flush automation privacy other".split()
)
RELATIONS = {
    "one-to-one",
    "one-to-many",
    "many-to-one",
    "many-to-many",
    "missing",
    "dependency",
    "host",
    "excluded",
    "python-only",
    "unresolved",
}
REQUIRED = set(
    "id domain title status severity confidence upstream python tests expected actual trigger cause origin reproduction impact recommendation complexity regression category".split()
)


class Mapping(TypedDict):
    id: str
    domain: str
    upstream: list[str]
    python: list[str]
    relationship: str
    status: str
    evidence: list[str]
    contracts: list[str]
    method: str
    candidates: list[str]


def unique(rows: list[dict]) -> dict[str, dict]:
    result = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"Missing or duplicate ID {key}")
        result[key] = row
    return result


def reviews() -> dict:
    return unique(
        [item for path in sorted((HERE / "reviews").glob("*.json")) for item in read(path)]
    )


def anchor(ref: str) -> tuple[str, str, int]:
    path, rest = ref.split("#", 1)
    name, line = rest.rsplit(":", 1)
    if (
        not path
        or not name
        or not line.isdigit()
        or int(line) < 1
        or ".." in Path(path).parts
        or Path(path).is_absolute()
    ):
        raise ValueError(f"Bad source reference {ref}")
    return path, name, int(line)


def validate_reviews(rows: dict) -> None:
    for key, row in rows.items():
        for name in REQUIRED:
            value = row.get(name)
            if name in ("upstream", "python", "tests"):
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    raise ValueError(f"{key} invalid list {name}")
            elif not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} missing {name}")
        if (
            row["domain"] not in DOMAINS
            or row["status"] not in STATUSES
            or row["severity"] not in ("P0", "P1", "P2", "P3")
            or row["confidence"] not in ("high", "medium", "low")
        ):
            raise ValueError(f"Bad review classification for {key}")
        if row["complexity"] not in {"S", "M", "L", "XL"}:
            raise ValueError(f"Unknown complexity in {key}")
        if row["status"] in ("VERIFIED_EQUIVALENT", "EQUIVALENT_WITHIN_TESTED_SCOPE"):
            raise ValueError(f"Static review cannot certify runtime results for {key}")
        for ref in row["upstream"] + row["python"]:
            anchor(ref)


def validate_deviations(rows: list, findings: dict, contracts: dict) -> None:
    for key, row in unique(rows).items():
        if row["decision"] not in DECISIONS or row["domain"] not in DOMAINS:
            raise ValueError(f"Bad decision for {key}")
        for field in (
            "description",
            "rationale",
            "upstream",
            "python",
            "source",
            "review",
            "lastVerified",
            "symbols",
            "tests",
            "evidence",
            "reference",
            "pythonCommit",
            "mappings",
        ):
            if not row.get(field):
                raise ValueError(f"{key} missing {field}")
        if set(row["mappings"]) - findings.keys() or set(row["contracts"]) - contracts.keys():
            raise ValueError(f"Dangling deviation for {key}")
        linked = [findings[k] for k in row["mappings"]]
        symbols = {ref for item in linked for ref in item["upstream"] + item["python"]}
        tests = {ref for item in linked for ref in item["tests"]}
        if set(row["symbols"]) - symbols or set(row["tests"]) - tests:
            raise ValueError(f"Unreviewed symbol or test for {key}")
        if row["decision"] == "APPROVED" and not all(
            item["status"] == "INTENTIONAL_DEVIATION" for item in linked
        ):
            raise ValueError(f"No recorded intentional decision for {key}")


def lookup(inventory: dict):
    by_file = defaultdict(list)
    for key, s in inventory["symbols"].items():
        by_file[s["file"]].append((key, s))

    def find(ref: str) -> str | None:
        symbols = inventory["symbols"]
        if ref in symbols:
            return ref
        if "#" not in ref:
            return None
        if re.search(r":\d+$", ref):
            file, name, line = anchor(ref)
        else:
            file, name = ref.split("#", 1)
            line = 0
        if file + "#" + name in symbols:
            return file + "#" + name
        # Python declarations have stable qualified identifiers. A same-name
        # method in another owner cannot stand in for a removed function.
        if file.endswith(".py"):
            return None
        exact = [
            k for k, s in by_file[file] if s["name"] == name or s["qualified"].endswith("." + name)
        ]
        if len(exact) == 1:
            return exact[0]
        inside = [k for k, s in by_file[file] if s["line"] <= line <= s["end"] and k in exact]
        return inside[0] if len(inside) == 1 else None

    return find


def relation(us: list, py: list, status: str) -> str:
    override = {
        "HOST_RESPONSIBILITY": "host",
        "PYTHON_EXTENSION": "python-only",
        "MISSING": "missing",
        "OUT_OF_SCOPE": "excluded",
    }
    if status in override:
        return override[status]
    if not us or not py:
        return "unresolved"
    return ("many" if len(us) > 1 else "one") + "-to-" + ("many" if len(py) > 1 else "one")


def normalized(name: str) -> str:
    return re.sub("[^a-z0-9]", "", name.lower())


# Historical reviews retain their original anchors. A replacement only locates
# code for a new inspection. Never inherit a verdict from the removed function.
SUCCESSORS = {
    ("SEARCH-030", "memory_remains/host/managed_index.py#ManagedSQLiteMemoryStore._queue_memory_watch_publication:297"): (
        "memory_remains/host/managed_index.py#ManagedSQLiteMemoryStore._memory_watch_changed",
        "memory_remains/host/managed_index.py#ManagedSQLiteMemoryStore._run_memory_publication",
    ),
    ("LIFE-004", "memory_remains/consolidation/policy.py#_memory_core_plugin_config:107"): (
        "memory_remains/consolidation/policy.py#_dreaming_settings",  # PR 146
    ),
    ("SEARCH-005", "memory_remains/index/keyword_search.py#_literal_matcher:84"): (
        "memory_remains/index/keyword_search.py#_fold_literal",  # PR 149
        "memory_remains/index/keyword_search.py#prepare_query_matchers",
    ),
}


def mappings(
    up: dict, py: dict, findings: dict, contracts: dict, stale: set, links: list | None = None
) -> tuple[list, dict]:
    """Bidirectional manifest. A name hint never establishes a relationship."""
    sides = {"upstream": up, "python": py}
    find = {k: lookup(v) for k, v in sides.items()}
    bound = {k: set() for k in sides}
    rows = []
    unresolved = {}
    for key, item in [*findings.items(), *contracts.items()]:
        review = key in findings
        references = item if review else item.get("symbols", {})
        endpoints = {}
        moved = {}
        for side in sides:
            ids = set()
            for ref in references.get(side, []):
                symbol = find[side](ref)
                if symbol:
                    ids.add(symbol)
                    continue
                targets = SUCCESSORS.get((key, ref)) if side == "python" and key in stale else None
                # Require the exact file and every replacement in a split.
                if targets and all(t in py["symbols"] for t in targets):
                    moved[ref] = list(targets)
                    ids.update(targets)
                else:
                    unresolved.setdefault(key, []).append(ref)
            endpoints[side] = sorted(ids)
            bound[side].update(ids)
        status = item["status"] if review and key not in stale else "UNVERIFIED"
        rows.append(
            dict(
                id=key,
                domain=item["domain"],
                **endpoints,
                relationship=relation(endpoints["upstream"], endpoints["python"], status),
                method="source inspection" if review else "differential contract",
                status=status,
                evidence=[key] if review else [],
                contracts=[] if review else [key],
                stale=key in stale,
                candidates=[],
                responsibility=item["title"],
                **({"successors": moved} if moved else {}),
            )
        )
    for link in read(HERE / "links.json") if links is None else links:
        key = link["id"]
        ids = {}
        for side, inv in sides.items():
            ids[side] = sorted(set(link[side]) & inv["symbols"].keys())
            missing = sorted(set(link[side]) - set(ids[side]))
            if missing:
                unresolved.setdefault(key, []).extend(missing)
            bound[side].update(ids[side])
        expired = bool(stale or key in unresolved)
        rows.append(
            dict(
                id=key,
                domain=link["domain"],
                **ids,
                relationship=relation(ids["upstream"], ids["python"], "UNVERIFIED"),
                method="reviewed correspondence",
                status="UNVERIFIED",
                evidence=[key],
                contracts=[],
                stale=expired,
                candidates=[],
                responsibility=link["responsibility"],
                limit=link["limit"],
            )
        )
    # The file and qualified name identify ordinary units. Curated IDs also survive moves.
    names = {k: defaultdict(list) for k in sides}
    for side, inv in sides.items():
        for key, s in inv["symbols"].items():
            if s["unit"]:
                names[side][normalized(s["name"])].append(key)
    for side, inv in sides.items():
        other = "upstream" if side == "python" else "python"
        for key, s in sorted(inv["symbols"].items()):
            if not s["unit"] or key in bound[side]:
                continue
            label = normalized(s["name"])
            candidates = (
                names[other].get(label, [])
                if len(label) >= 6 and not s["name"].startswith("<")
                else []
            )
            rows.append(
                dict(
                    id="U-" + digest([side, key])[:20],
                    domain=inv["files"][s["file"]]["domain"],
                    **{side: [key], other: []},
                    relationship="unresolved",
                    method="inventory",
                    status="UNVERIFIED",
                    evidence=[],
                    contracts=[],
                    stale=False,
                    candidates=sorted(candidates)[:8],
                )
            )
    validate_mappings(rows, up, py)
    return rows, unresolved


def validate_mappings(rows: list, up: dict, py: dict) -> None:
    unique(rows)
    for side, inv in (("upstream", up), ("python", py)):
        covered = set()
        for row in rows:
            if (
                row["relationship"] not in RELATIONS
                or row["status"] not in STATUSES
                or row["domain"] not in DOMAINS
            ):
                raise ValueError(f"Invalid mapping {row['id']}")
            if len(set(row[side])) != len(row[side]):
                raise ValueError(f"Duplicate endpoint for {row['id']}")
            if row["relationship"] in {
                "one-to-one",
                "many-to-one",
                "one-to-many",
                "many-to-many",
            } and (
                not row["upstream"]
                or not row["python"]
                or relation(row["upstream"], row["python"], "UNVERIFIED") != row["relationship"]
            ):
                raise ValueError(f"Invalid endpoint count for {row['id']}")
            if any(k not in inv["symbols"] for k in row[side]):
                raise ValueError(f"Missing symbol for {row['id']}")
            covered.update(row[side])
        missing = [k for k, s in inv["symbols"].items() if s["unit"] and k not in covered]
        if missing:
            raise ValueError(f"Undisposed {side} unit {missing[0]}")


def test_map(up: dict, py: dict, pairs: list) -> list:
    """Only explicitly reviewed pairs earn credit. File proximity is insufficient."""
    ids = {k for k, s in up["symbols"].items() if s["test"]}
    python = {k for k, s in py["symbols"].items() if s["test"]}
    known = unique(pairs)
    if set(known) - ids or any(set(p["python"]) - python for p in pairs):
        raise ValueError("Invalid test binding")
    return [
        known.get(key, {"id": key, "python": [], "coverage": "unresolved"}) for key in sorted(ids)
    ]


def enrich(inv: dict) -> None:
    deps = fingerprints(inv["files"])
    for file, row in inv["files"].items():
        row["dependencyHash"] = deps[file]


def classify(rows: list, contracts: dict, known: dict) -> dict:
    unique(rows)
    observed = set()
    cases = {}
    for row in rows:
        if row["contract"] not in contracts:
            raise ValueError(f"Unknown contract {row['contract']}")
        key = row["id"]
        observed.add(row["contract"])
        status = row["status"]
        if status in ("ERROR", "UNAVAILABLE", "SKIPPED"):
            cases[key] = status
            continue
        if status not in ("MATCH", "MISMATCH") or not {"upstream", "python", "input"} <= row.keys():
            raise ValueError(f"Invalid probe result {key}")
        from .probes import equal

        if equal(row["upstream"], row["python"]) != (status == "MATCH"):
            raise ValueError(f"Inconsistent comparison {key}")
        if status == "MISMATCH":
            cases[key] = "OPEN" if known.get(key) == observation_hash(row) else "REGRESSION"
        else:
            cases[key] = "RECHECK_RESOLUTION" if key in known else "MATCH"
    missing = sorted(set(contracts) - observed)
    absent = sorted(set(known) - cases.keys())
    return dict(
        cases=cases,
        counts=dict(Counter(cases.values())),
        missingContracts=missing,
        missingFindings=absent,
    )


def observation_hash(row: dict) -> str:
    return digest({key: row[key] for key in ("contract", "input", "upstream", "python")})


def review_metadata(rows: dict) -> dict:
    frozen = read(HERE / "baseline/inputs.json")
    return {
        k: {
            **row,
            "reference": frozen["acceptedPinCommit"],
            "pythonCommit": frozen["sdkCommit"],
            "reviewer": "source audit",
            "decision": row.get("decision", "OPEN"),
        }
        for k, row in rows.items()
    }


def validate_cases(baseline: dict, fixtures: dict, known: dict) -> int:
    """Adding cases is safe. Removing or weakening frozen inputs requires explicit review."""
    original = baseline["cases"]
    if not original or original.keys() != baseline["oracle"].keys() or set(known) - original.keys():
        raise ValueError("Incomplete frozen case registry")
    current = {f"{k}/{c}": digest(value) for k, cs in fixtures.items() for c, value in cs.items()}
    changed = sorted(k for k, v in original.items() if current.get(k) != v)
    if changed:
        raise ValueError(f"Removed or modified frozen inputs {changed}")
    return len(current)


def validate_observations(baseline: dict, rows: list, same_pin: bool) -> None:
    for row in rows:
        key = row["id"]
        if key not in baseline["cases"]:
            continue
        if digest(row["input"]) != baseline["cases"][key]:
            raise ValueError(f"Observed input differs from frozen fixture {key}")
        if same_pin and row["status"] in {"MATCH", "MISMATCH"}:
            observed = digest([row["upstream"], row.get("raw", row)["upstream"]])
            if observed != baseline["oracle"][key]:
                raise ValueError(f"Pinned oracle or projection changed for {key}")
