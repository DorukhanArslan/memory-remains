"""Reconstruct the historical assessment and its links to the current release gate."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

from .archive import BASE, DEC, DEC_DIR, SEPT, SEPT_FILE, SCOPE, december, git, record

HERE = Path(__file__).resolve().parent
RETIREMENT = "fac94cef72e0a2c3d88daaccbb9000d2768488a0"
# The frozen-criteria ceiling review lives on the archived December branch.
# Address its exact blob to avoid an ambiguous lookup by a translated filename.
RULES = "db8dd77b42c8c153b8a777917345ea36f66749f6"
CEILING = "f7a4c53acd95c269fe3bdd6d59c0787c21d64d14"
CURRENT = "equivalence/targets/current/"


def test_names(content: bytes) -> list[str]:
    return sorted(
        node.name
        for node in ast.walk(ast.parse(content))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    )


def test_inventory() -> dict:
    removed = (
        git("diff", "--name-only", "--diff-filter=D", RETIREMENT + "^", RETIREMENT)
        .decode()
        .splitlines()
    )
    old_tests = [
        f for f in removed if f.startswith("tests/") and "/test_" in f and f.endswith(".py")
    ]
    current_tests = [
        f
        for f in git("ls-tree", "-r", "--name-only", BASE, "tests").decode().splitlines()
        if "/test_" in f and f.endswith(".py")
    ]

    def collect(target, paths):
        groups = {}
        for file in paths:
            group = groups.setdefault(file.split("/")[1], {"modules": 0, "definitions": 0})
            group["modules"] += 1
            group["definitions"] += len(test_names(record(target, file)))
        return groups

    return {
        "deletedAtRetirement": collect(RETIREMENT + "^", old_tests),
        "deletedTestModules": old_tests,
        "deletedEquivalenceFiles": sum(path.startswith("equivalence/") for path in removed),
        "activeAtBaseline": collect(BASE, current_tests),
    }


def validate_replay() -> list[dict]:
    replay = json.loads((HERE / "replay.json").read_bytes())
    pin = json.loads(record(BASE, "equivalence/reference.json"))
    if replay["target"]["commit"] != pin["commit"] or replay["sdk"]["commit"] != BASE:
        raise ValueError("Historical replay belongs to another baseline")
    rows = list(replay["observations"])
    for group in ("replay", "transcripts", "discovery", "contracts", "vectors"):
        artifact = json.loads((HERE / f"{group}.json").read_bytes())
        if (
            artifact["target"] != replay["target"]
            or artifact["sdk"] != replay["sdk"]
            or artifact.get("archive", artifact.get("inputArchive")) != DEC
        ):
            raise ValueError(f"{group} capture belongs to another baseline")
        for name in (f"{group}.py", f"{group}.mjs", "archive.py"):
            if (
                hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                != artifact["driverSha256"][name]
            ):
                raise ValueError(f"Stale driver {name}")
        if group == "replay":
            continue
        for key, result in artifact["observations"].items():
            if group == "transcripts":
                status = "mismatched" if result["differences"]["sdk"] else "matched"
            else:
                status = result["status"]
            rows.append(
                {"id": key, "historicalPoints": result["historicalPoints"], "status": status}
            )
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate historical input")
    return rows


def load_bridges() -> dict:
    with (HERE / "bridges.csv").open(encoding="ascii", newline="") as stream:
        rows = list(csv.DictReader(stream))
    links = {row["requirement"]: row for row in rows}
    if len(links) != len(rows):
        raise ValueError("Duplicate requirement bridge")
    observations = json.loads(record(BASE, CURRENT + "evidence.json"))["observations"]
    coverage = ast.parse(record(BASE, CURRENT + "coverage.py"))
    suites = next(
        ast.literal_eval(n.value)
        for n in coverage.body
        if isinstance(n, ast.Assign) and n.targets[0].id == "SUITES"
    )
    modules = {name for values in suites.values() for name in values}
    files = set(git("ls-tree", "-r", "--name-only", BASE, "tests").decode().splitlines())
    for key, row in links.items():
        if set(row["observations"].split()) - observations.keys():
            raise ValueError(f"Unknown observation for {key}")
        if set(row["release_modules"].split()) - modules:
            raise ValueError(f"Unknown release test for {key}")
        for name in row["python_tests"].split():
            if f"tests/unit/test_{name}.py" not in files:
                raise ValueError(f"Unknown SDK test for {key}")
    return links


def retired_rules(conflicts: set[str]) -> dict:
    """Validate the frozen rule links and map each published conflict to a proposed replacement."""
    review = json.loads(git("cat-file", "blob", RULES))
    record(DEC, DEC_DIR + "comparison.json", review["currentReportSha256"])
    catalog = {row["id"]: row for row in review["conditions"]}
    if len(catalog) != len(review["conditions"]):
        raise ValueError("Duplicate archived rule")
    files = {}
    for row in catalog.values():
        for url in row.get("rules", []):
            match = re.fullmatch(
                r"https://github.com/DorukhanArslan/memory-core/blob/([a-f0-9]{40})/([^#]+)(?:#L([0-9]+)(?:-L([0-9]+))?)?",
                url,
            )
            if match is None:
                raise ValueError("Invalid historical rule link")
            ref, path, first, last = match.groups()
            if (ref, path) not in files:
                files[ref, path] = len(record(ref, path).splitlines())
            if not 1 <= int(first or 1) <= int(last or first or 1) <= files[ref, path]:
                raise ValueError(f"Outdated line range for {path}")
    result = {}
    with (HERE / "retired.csv").open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream):
            for part in row["parts"].split():
                key = f"{row['requirement']}.{part}"
                if key in result:
                    raise ValueError(f"Duplicate retirement for {key}")
                result[key] = {
                    "disposition": row["disposition"],
                    "archivedObservation": row["archived_observation"],
                    "replacement": row["replacement"],
                    "frozenRuleLinks": catalog[key].get("rules", []),
                }
    if result.keys() != conflicts:
        raise ValueError("Retirement decisions do not match the archived ceiling")
    return result


def reconstruct() -> dict:
    ceiling = json.loads(git("cat-file", "blob", CEILING))
    sept = json.loads(record(SEPT, SEPT_FILE, ceiling["septemberIndependentReportSha256"]))
    dec = december()
    scope = json.loads(record(sept["measurement"], SCOPE, sept["scopeSha256"]))
    if not (
        dec["scopeSha256"] == sept["scopeSha256"]
        and dec["historicalInputSha256"] == sept["catalogSha256"] == ceiling["frozenCatalogSha256"]
        and dec["historicalInputCatalog"] == sept["measurement"]
        and ceiling["reference"] == dec["reference"]["commit"]
    ):
        raise ValueError("Historical input identity mismatch")
    links = load_bridges()
    replay = validate_replay()
    conflicts = set(ceiling["publishedDistinctConflicts"])
    conflicts.update(point for item in ceiling["additionalRuleEvidence"] for point in item["ids"])
    retirement = retired_rules(conflicts)
    prior = {p["id"]: p["verified"] for p in sept["points"]}
    conditions = {}
    for req in scope["requirements"]:
        evidence = links.pop(req["id"])
        for point in req["acceptance"]:
            key = point["id"]
            status = dec["conditions"][key]
            rule = "verified" if status["status"] == "verified" else "open"
            if key in conflicts:
                rule = "contradicted-rule"
            elif key in ceiling["unassigned"]:
                rule = "no-scoring-case"
            outcomes = Counter(r["status"] for r in replay if key in r["historicalPoints"])
            conditions[key] = {
                "criterion": point["description"],
                "septemberVerified": prior[key],
                "december3": status,
                "december3FrozenRule": rule,
                **({"replacementReview": retirement[key]} if key in retirement else {}),
                "december4RelatedObservations": evidence["observations"].split(),
                "december4RelatedModules": evidence["release_modules"].split(),
                "december4RelatedUnitTests": evidence["python_tests"].split(),
                "december4InputReplay": dict(outcomes),
                "unverified": evidence["remaining_review"],
            }
    if (
        links
        or conditions.keys() != prior.keys()
        or prior.keys() != dec["conditions"].keys()
        or len(conditions) != 128
        or len(conflicts) != ceiling["behavioralConflicts"]
        or set(ceiling["unassigned"]) != set(sept["uncoveredIds"])
    ):
        raise ValueError("Incomplete condition history")
    return {
        "sdk": BASE,
        "retirement": RETIREMENT,
        "archives": {
            "september": SEPT,
            "septemberReport": SEPT_FILE,
            "december": DEC,
            "decemberReport": DEC_DIR + "comparison.json",
            "ceilingBlob": CEILING,
            "ruleReviewBlob": RULES,
        },
        "catalog": {
            "source": sept["measurement"],
            "digest": sept["catalogSha256"],
            "scopeDigest": sept["scopeSha256"],
            "scope": SCOPE,
            "excluded": scope["outOfScope"],
            "inputs": sept["registeredCases"],
        },
        "september": {
            "reference": sept["reference"],
            "cases": sept["cases"],
            "mismatches": sept["mismatchedCaseIds"],
            "verified": sum(prior.values()),
        },
        "december3": {
            "reference": dec["reference"],
            "sdk": dec["sdk"],
            "cases": dec["caseCounts"],
            "conditions": dec["conditionCounts"],
            "unmeasuredCases": dec["unmeasuredCases"],
            "frozenRuleStatus": dict(
                Counter(v["december3FrozenRule"] for v in conditions.values())
            ),
        },
        "december4": {
            "directlyReusedScores": 0,
            "inputReplay": dict(Counter(r["status"] for r in replay)),
            "pointsWithInputReplay": sum(
                bool(r["december4InputReplay"]) for r in conditions.values()
            ),
            "reviewPolicy": "Links identify related surfaces only. Every legacy score expires at the version boundary.",
        },
        "tests": test_inventory(),
        "conditions": conditions,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = reconstruct()
    args.output.write_text(json.dumps(result, ensure_ascii=True, indent=2) + "\n", "ascii")


if __name__ == "__main__":
    main()
