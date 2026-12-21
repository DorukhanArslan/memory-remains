"""Run the audit without writing to either implementation or changing the accepted pin."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import os
import platform
import sqlite3
import sys
from pathlib import Path

from . import model, probes
from .impact import plan
from .sources import (
    CACHE,
    HERE,
    ROOT,
    PIN,
    checkout,
    cmd,
    digest,
    verify,
    package,
    python_identity,
    read,
    resolve,
    snapshot,
    write,
)

VERSION = "1.0.0"


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_hash(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def context() -> dict:
    if not (HERE / "node_modules/typescript/package.json").is_file():
        raise FileNotFoundError(
            "Install the locked compiler with npm ci --prefix audit --ignore-scripts"
        )
    files = [
        p
        for p in (
            list(HERE.glob("*.py"))
            + list(HERE.glob("*.cjs"))
            + list((HERE / "probes").glob("*"))
            + [HERE / "package-lock.json", ROOT / "uv.lock", ROOT / "pyproject.toml"]
        )
        if p.is_file() and p.suffix in {".py", ".js", ".cjs", ".json", ".lock", ".toml"}
    ]
    return dict(
        tool=VERSION,
        toolHash=digest({str(p.relative_to(ROOT)): file_hash(p) for p in files}),
        python=sys.version,
        node=cmd("node", "--version"),
        sqlite=sqlite3.sqlite_version,
        os=platform.system(),
        kernel=platform.release(),
        machine=platform.machine(),
        timezone=os.environ.get("TZ"),
        locale=os.environ.get("LC_ALL") or os.environ.get("LANG"),
        modules={
            d: importlib.metadata.version(d)
            for d in ("icu4py", "httpx", "quickjs-ng", "bracex", "wcmatch")
        },
        typescript=cmd("node", "-p", "require('./audit/node_modules/typescript').version"),
        fixtures=digest(probes.cases()),
        registry=file_hash(HERE / "baseline/inputs.json"),
        contracts=digest(probes.contracts()),
    )


def identity_key(side: dict) -> str:
    return digest(
        {k: [d["hash"], d["dependencies"], d.get("dynamic")] for k, d in side["files"].items()}
    )


def verify_output(folder: Path) -> dict:
    envelope = read(folder / "manifest.json")
    if (
        envelope.get("schema") != 1
        or not {
            "report.json",
            "observations.json",
            "mappings.json",
            "python.json.gz",
            "upstream.json.gz",
        }
        <= envelope["files"].keys()
    ):
        raise ValueError("Missing reference evidence")
    for name, expected in envelope["files"].items():
        if Path(name).name != name or file_hash(folder / name) != expected:
            raise ValueError(f"Stale or corrupt artifact {name}")
    report = read(folder / "report.json")
    keys = {"pullRequest", "frozenGateExit", "pullRequestExit"}
    replay = "base-replay.json"
    if keys.intersection(report) or replay in envelope["files"] or (folder / replay).exists():
        if not keys <= report.keys() or not {
            replay, "safety.json", "inputs.json", "open.json", "product-changes.json",
        } <= envelope["files"].keys():
            raise ValueError("Incomplete PR evidence")
    if report["id"] != envelope["id"] or report["evidenceHash"] != digest(
        read(folder / "observations.json")
    ):
        raise ValueError("Mismatched run identity or evidence")
    return report


def seal(folder: Path, run_id: str) -> None:
    write(
        folder / "manifest.json",
        {
            "schema": 1,
            "id": run_id,
            "files": {
                p.name: file_hash(p)
                for p in sorted(folder.iterdir())
                if p.is_file() and p.name != "manifest.json"
            },
        },
    )


def source_key(up: dict, py: dict, runtime: dict, ref: dict) -> dict:
    return {
        "upstream": identity_key(up),
        "python": identity_key(py),
        "context": digest(runtime),
        "upstreamTree": ref["tree"],
    }


def stale_reviews(findings: dict, inputs: dict, baseline: dict, same_pin: bool) -> set[str]:
    """A source review applies only to the inspected SDK and upstream inventories."""
    if not same_pin or any(inputs[side] != baseline[side] for side in ("python", "upstream")):
        return set(findings)
    return set()


def reuse(old: dict, current: dict, rows: list, contracts: dict) -> bool:
    """No reuse across incomplete runs, failed probes, input changes or altered artifacts."""
    return bool(
        old
        and old.get("inputs") == current
        and old.get("evidenceHash") == digest(rows)
        and {r["contract"] for r in rows} == set(contracts)
        and all(r["status"] in ("MATCH", "MISMATCH") for r in rows)
    )


def inspect_version(
    left: dict,
    right: dict,
    maps: list,
    old: dict,
    new: dict,
    contracts: dict,
    side: str,
    environment_changed: bool = False,
) -> dict:
    result = plan(left, right, contracts, side, environment_changed)
    affected = set(result["affected"])

    def touched(row):
        return any(left["symbols"].get(k, {}).get("file") in affected for k in row[side])

    touched_rows = [r for r in maps if touched(r)]
    linked = [
        r
        for r in touched_rows
        if r["relationship"] in ("one-to-one", "one-to-many", "many-to-one", "many-to-many")
    ]
    result.update(
        source=old["commit"],
        target=new["commit"],
        side=side,
        affectedMappings=[r["id"] for r in touched_rows],
        affectedBilateralMappings=[r["id"] for r in linked],
        affectedPythonSymbols=sorted({k for r in linked for k in r["python"]}),
        affectedUnresolved=[r["id"] for r in touched_rows if r["relationship"] == "unresolved"],
        reviewFindings=[r["id"] for r in touched_rows if r["method"] == "source inspection"],
        kinds=dict(Counter(s["change"] for s in result["symbols"])),
    )
    return result


def bind_results(rows: list, obs: list) -> None:
    cases = defaultdict(list)
    for item in obs:
        cases[item["contract"]].append(item)
    for row in rows:
        if not row["contracts"]:
            continue
        inputs = cases[row["id"]]
        row["evidence"] = [item["id"] for item in inputs]
        if any(item["status"] == "MISMATCH" for item in inputs):
            row["status"] = "BEHAVIORAL_MISMATCH"
        elif inputs and all(item["status"] == "MATCH" for item in inputs):
            row["status"] = "EQUIVALENT_WITHIN_TESTED_SCOPE"


def run_audit(args) -> tuple[dict, int]:
    from .reports import publish
    from . import guards, traits, versions

    requested = resolve(args.reference)
    extra = args.command == "full" and requested["commit"] != PIN["commit"]
    pin = resolve("pinned") if extra else requested
    pr_base = getattr(args, "pr_base", None)
    pr_head = getattr(args, "pr_head", None)
    if pr_head is not None:
        from .pr_gate import event_parent

        if pr_base is None:
            raise ValueError("--pr-head requires --pr-base")
        pr_base = event_parent(pr_base, pr_head)
    if pr_base is not None:
        from .pr_gate import base_identity

        if not (args.command == "compare" and args.gate and args.fresh
                and args.reference == "pinned" and not args.previous):
            raise ValueError("PR replay requires compare --fresh --gate against the accepted pin")
        base_identity(pr_base)
    source, pin = checkout(pin, None if extra else args.upstream)
    python = python_identity()
    refs = dict(upstream=pin, python=python)
    time = stamp()
    run_id = (
        time.replace(":", "").replace("+0000", "Z")
        + "-"
        + python["commit"][:8]
        + "-"
        + pin["commit"][:8]
    )
    folder = args.out or CACHE / "runs" / run_id
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("Choose a new output directory to preserve history")
    folder.mkdir(parents=True, exist_ok=True)
    runtime = context()
    packages = {}
    if (args.archive or args.command == "full") and pin["tag"] != "main":
        packages["upstream"] = package(pin, args.archive)
    write(folder / "progress.json", dict(id=run_id, refs=refs, stage="inventory"))
    up = snapshot(source, pin, "typescript")
    py = snapshot(ROOT, python, "python")
    inputs = source_key(up, py, runtime, pin)
    findings = model.review_metadata(model.reviews())
    model.validate_reviews(findings)
    contracts = probes.contracts()
    deviations = read(HERE / "deviations.json")
    model.validate_deviations(deviations, findings, contracts)
    expected = read(HERE / "baseline/open.json")
    write(folder / "open.json", expected)
    baseline = read(HERE / "baseline/inputs.json")
    if PIN["commit"] != baseline["acceptedPinCommit"]:
        raise ValueError("Reference changed without a reviewed evidence register")
    model.validate_cases(baseline, probes.cases(), expected)
    write(folder / "inputs.json", baseline)
    same_pin = pin["commit"] == PIN["commit"]
    stale = stale_reviews(findings, inputs, baseline, same_pin)
    rows, unresolved = model.mappings(up, py, findings, contracts, stale)
    if unresolved and not stale:
        raise ValueError(f"Invalid mapping anchors at frozen revisions {unresolved}")
    if not stale:
        by_id = model.unique(rows)
        for key, item in findings.items():
            for side, inv in (("upstream", up), ("python", py)):
                for anchor in item[side]:
                    path, name, line = model.anchor(anchor)
                    units = [inv["symbols"][symbol] for symbol in by_id[key][side]]
                    if not any(
                        unit["file"] == path and unit["line"] <= line <= unit["end"]
                        for unit in units
                    ):
                        raise ValueError(f"Stale line anchor {key} {name} {line}")
    tests = model.test_map(up, py, read(HERE / "test-pairs.json") if same_pin else [])
    if stale:
        for t in tests:
            t["coverage"] = "needs review"
    if same_pin:
        for item in findings.values():
            for ref in item["tests"]:
                test = (source if ref.startswith("upstream:") else ROOT) / ref.removeprefix(
                    "upstream:"
                ).split("#")[0].split(":")[0]
                if not test.is_file():
                    raise ValueError(f"Missing test for {item['id']}: {ref}")

    static = traits.compare(up, py, rows, source, ROOT)
    write(folder / "traits.json", static)
    safeguards = guards.replay()
    guards.validate(safeguards)
    write(folder / "safety.json", safeguards)
    changes = {}
    previous = {}
    observations = []
    reused = False
    if args.previous:
        old = verify_output(args.previous)
        environment_changed = old["inputs"]["context"] != inputs["context"]
        previous = {key: old[key] for key in ("id", "refs", "metrics", "result", "timestamp")}
        previous["cases"] = old["classification"]["cases"]
        prev_rows = read(args.previous / "mappings.json")
        for side, inv in [("upstream", up), ("python", py)]:
            before = read(args.previous / (side + ".json.gz"))
            # Stored dependency fingerprints are derived metadata, outside the source graph.
            for info in before["files"].values():
                info.pop("dependencyHash", None)
            delta = inspect_version(
                before,
                inv,
                prev_rows,
                old["refs"][side],
                refs[side],
                contracts,
                side,
                environment_changed,
            )
            changes["previous-" + side] = delta
        prior = read(args.previous / "observations.json")
        reused = (
            args.command in ("incremental", "upgrade", "diff")
            and reuse(old, inputs, prior, contracts)
            and not args.fresh
        )
        if reused:
            observations = prior
    product_changes = {}
    old_symbols = read(HERE / "baseline/python-units.json")
    current = {k: v["ast"] for k, v in py["symbols"].items() if v["unit"]}
    for key in sorted(set(old_symbols) | current.keys()):
        if old_symbols.get(key) != current.get(key):
            linked = [r["id"] for r in rows if key in r["python"] and r["contracts"]]
            product_changes[key] = {
                "change": "removed"
                if key not in current
                else "added"
                if key not in old_symbols
                else "modified",
                "contracts": linked,
                "review": "inspect behavior and test coverage"
                if not linked
                else "inspect paired cases",
            }
    write(folder / "progress.json", dict(id=run_id, refs=refs, stage="differential probes"))
    if not reused:
        observations = probes.run(source)
    model.validate_observations(baseline, observations, same_pin)
    classification = model.classify(observations, contracts, expected)
    missing_cases = sorted(set(baseline["cases"]) - classification["cases"].keys())
    classification["missingCases"] = missing_cases
    if {r["id"] for r in observations} != {
        f"{k}/{c}" for k, cs in probes.cases().items() for c in cs
    }:
        raise ValueError("Incomplete probe execution")
    write(folder / "observations.json", observations)
    model_results = {}
    if args.command in ("full", "upgrade", "diff", "monitor"):
        selections = []
        if args.command in ("full", "monitor"):
            selections = [
                ("stable", "latest" if args.command == "monitor" else "stable", args.stable),
                ("main", "live-main" if args.command == "monitor" else "main", args.main),
            ]
        else:
            selections = [("candidate", args.target, args.candidate)]
        if extra and requested["commit"] not in {resolve(v)["commit"] for _, v, _ in selections}:
            selections.append(("candidate", args.reference, args.upstream))
        stable = None
        for label, version, path in selections:
            other, ref = checkout(
                requested if extra and label == "candidate" else resolve(version), path
            )
            refs[label] = ref
            inventory = snapshot(other, ref, "typescript")
            changes["pin-" + label] = inspect_version(
                up, inventory, rows, pin, ref, contracts, "upstream"
            )
            if label == "main" and stable:
                changes["stable-main"] = inspect_version(
                    stable, inventory, rows, refs["stable"], ref, contracts, "upstream"
                )
            if label == "stable":
                stable = inventory
            if args.command in ("full", "upgrade") and ref["tag"] != "main":
                packages[label] = package(ref)
            write(folder / (label + ".json.gz"), inventory)
            if args.command in ("full", "upgrade"):
                actual = probes.run(other)
                model.validate_observations(baseline, actual, ref["commit"] == PIN["commit"])
                write(folder / (label + "-observations.json"), actual)
                model_results[label] = model.classify(actual, contracts, expected)
                model_results[label]["missingCases"] = sorted(
                    set(classification["cases"]) - model_results[label]["cases"].keys()
                )
            if verify(other, ref) != ref:
                raise ValueError("Candidate changed during measurement")
            write(folder / "progress.json", dict(id=run_id, refs=refs, stage=label + " compared"))
    version_cases = {}
    for label in model_results:
        observed = read(folder / (label + "-observations.json"))
        version_cases["pin-" + label] = versions.compare_cases(observations, observed)
        if label == "main" and "stable" in model_results:
            version_cases["stable-main"] = versions.compare_cases(
                read(folder / "stable-observations.json"), observed
            )
    for name, change in changes.items():
        write(folder / (name + ".json"), change)
    model.enrich(up)
    model.enrich(py)
    write(folder / "upstream.json.gz", up)
    write(folder / "python.json.gz", py)
    bind_results(rows, observations)
    write(folder / "mappings.json", rows)
    for label, subset in {
        "missing": [m for m in rows if m["status"] == "MISSING"],
        "partial": [m for m in rows if m["status"] == "PARTIAL"],
        "python-extensions": [m for m in rows if m["status"] == "PYTHON_EXTENSION"],
        "unresolved": [m for m in rows if m["relationship"] == "unresolved"],
    }.items():
        write(folder / (label + ".json"), subset)
    write(folder / "tests.json", tests)
    write(folder / "product-changes.json", product_changes)
    counts = classification["counts"]
    safety_counts = dict(Counter(s["status"] for s in safeguards))
    if counts.get("ERROR"):
        result, code = "ORACLE_FAILURE", 3
    elif counts.get("UNAVAILABLE"):
        result, code = "DEPENDENCY_UNAVAILABLE", 4
    elif (
        counts.get("SKIPPED")
        or classification["missingContracts"]
        or missing_cases
        or classification["missingFindings"]
    ):
        result, code = "MISSING_EVIDENCE", 5
    elif safety_counts.get("REGRESSION") or (same_pin and counts.get("REGRESSION")):
        result, code = "NEW_DIFFERENCE", 1
    elif counts.get("REGRESSION"):
        result, code = "REFERENCE_DIFFERENCE", 1
    elif any(
        set(val["counts"]) & {"ERROR", "UNAVAILABLE", "SKIPPED"}
        or val["missingCases"]
        or val["missingContracts"]
        or val["missingFindings"]
        for val in model_results.values()
    ):
        result, code = "INCOMPLETE_CANDIDATE", 5
    elif any(
        set(val["counts"]) & {"MISSING_CASE", "CHANGED_INPUT", "PYTHON_DRIFT"}
        for val in version_cases.values()
    ):
        result, code = "INCONSISTENT_INPUTS", 5
    elif any(val["counts"].get("REGRESSION") for val in model_results.values()):
        result, code = "CANDIDATE_DIFFERENCE", 1
    elif stale or unresolved or any(not item["contracts"] for item in product_changes.values()):
        result, code = "REVIEW_REQUIRED", 5
    else:
        result, code = (
            "OPEN_FINDINGS" if counts.get("OPEN") or findings else "OBSERVATIONS_MATCH",
            0,
        )
    if args.gate and same_pin and result == "REVIEW_REQUIRED" and not unresolved:
        code = 0
    report = dict(
        schema=1,
        id=run_id,
        version=VERSION,
        timestamp=time,
        refs=refs,
        packages=packages,
        safety=safety_counts,
        traits=dict(Counter(s["basis"] for s in static)),
        runtime=runtime,
        inputs=inputs,
        evidenceHash=digest(observations),
        result=result,
        previous=previous,
        classification=classification,
        candidateResults=model_results,
        versionCases=version_cases,
        contracts=contracts,
        findings=findings,
        deviations=deviations,
        unresolved=unresolved,
        stale=sorted(stale),
        reused=reused,
        executed=[] if reused else sorted(contracts),
        inheritedFrom=previous.get("id") if reused else None,
        reviewProductUnits=len(product_changes),
        complete=False,
    )
    if pr_base is not None and result in {
        "NEW_DIFFERENCE", "OPEN_FINDINGS", "OBSERVATIONS_MATCH", "REVIEW_REQUIRED",
    }:
        from .pr_gate import comparison, gate_code, replay_base

        parent = replay_base(pr_base, source)
        write(folder / "base-replay.json", parent)
        report["pullRequest"] = comparison(
            parent, observations, safeguards, baseline, contracts, expected,
        )
        report["frozenGateExit"] = code
        code = gate_code(code, result, unresolved, safety_counts, report["pullRequest"])
        report["pullRequestExit"] = code
    if python_identity() != python or verify(source, pin) != pin:
        raise ValueError("Sources changed during measurement")
    publish(folder, report, up, py, rows, tests, changes, observations)
    write(
        folder / "progress.json",
        {"id": run_id, "refs": refs, "stage": "reported", "result": result},
    )
    seal(folder, run_id)
    return dict(
        id=run_id,
        folder=str(folder),
        result=result,
        counts=counts,
        stale=len(stale),
        unresolved=unresolved,
        reused=reused,
        changedPython=len(product_changes),
        candidateResults={k: v["counts"] for k, v in model_results.items()},
        **({"pullRequest": report["pullRequest"], "pullRequestExit": code} if "pullRequest" in report else {}),
    ), code
