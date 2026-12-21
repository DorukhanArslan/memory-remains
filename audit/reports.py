"""Auditable denominators, action items and a portable report projection."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from . import scope
from .evolution.frozen import PYTHON, REVISIONS
from .model import STATUSES
from .sources import HERE, URL, digest, encode, read, write


def summary(inv: dict) -> dict:
    parsed = [f for f in inv["files"].values() if f["analysis"] == "ast"]
    units = [s for s in inv["symbols"].values() if s["unit"]]
    return {
        "files": len(parsed),
        "symbols": len(inv["symbols"]),
        "units": len(units),
        "fileRoles": dict(Counter(f["role"] for f in parsed)),
        "scope": dict(Counter(inv["files"][s["file"]]["scope"] for s in units)),
        "tests": sum(s["test"] for s in inv["symbols"].values()),
        "dependencies": sum(f["analysis"] == "dependency" for f in inv["files"].values()),
        "resources": sum(f["analysis"] == "resource" for f in inv["files"].values()),
    }


def metrics(up: dict, py: dict, rows: list, tests: list, report: dict) -> dict:
    result = {}

    def add(label, n, d, unit, evidence, limit):
        result[label] = {
            "numerator": n,
            "denominator": d,
            "unit": unit,
            "source": evidence,
            "limit": limit,
        }

    units = {k for k, s in up["symbols"].items() if s["unit"]}
    sdk = {k for k, s in py["symbols"].items() if s["unit"]}
    mapped = [
        r
        for r in rows
        if r["upstream"]
        and r["python"]
        and r["relationship"] not in ("missing", "unresolved", "host", "excluded", "python-only")
        and not r["stale"]
    ]
    for label, side, items in [("Upstream", "upstream", units), ("Python", "python", sdk)]:
        covered = {k for row in rows for k in row[side]}
        linked = {k for row in mapped for k in row[side]}
        add(
            label + " inventory dispositions",
            len(covered & items),
            len(items),
            "units",
            "mappings.json",
            "Selected production units only. Scope discovery is not an independent completeness proof.",
        )
        add(
            label + " mapped",
            len(linked & items),
            len(items),
            "units",
            "mappings.json",
            "Explicit bilateral responsibility links only. A name hint does not count.",
        )
    contracts = {k for row in mapped if row["contracts"] for k in row["upstream"]}
    add(
        "Contract coverage",
        len(contracts & units),
        len(units),
        "upstream units",
        "mappings.json",
        "Only explicit probe bindings count. Additional tests and indirectly called functions excluded.",
    )
    records = [r for r in rows if r["contracts"]]
    verified = sum(r["status"] == "EQUIVALENT_WITHIN_TESTED_SCOPE" for r in records)
    add(
        "All sampled cases agree",
        verified,
        len(records),
        "contracts",
        "observations.json",
        "All scheduled inputs for the contract must agree. Unsampled branches remain unknown.",
    )
    counts = report["classification"]["counts"]
    add(
        "Differential agreement",
        counts.get("MATCH", 0) + counts.get("RECHECK_RESOLUTION", 0),
        sum(counts.values()) + len(report["classification"]["missingCases"]),
        "cases",
        "observations.json",
        "Unavailable and missing cases remain in scope. Fixtures can have correlated failures.",
    )
    add(
        "Upstream test links",
        sum(bool(t["python"]) for t in tests),
        len(tests),
        "test definitions",
        "tests.json",
        "Includes partial or stale analogues. Parameter tables are counted by definition.",
    )
    by_status = Counter(r["status"] for r in rows if not r["id"].startswith("U-"))
    for status in STATUSES:
        add(
            status,
            by_status[status],
            sum(by_status.values()),
            "review or probe records",
            "mappings.json",
            "Purposive sample. Records can cover overlapping units and are not a population estimate.",
        )
    reviewed = {k for r in rows if r["status"] != "UNVERIFIED" for k in r["upstream"]}
    add(
        "Unverified upstream",
        len(units - reviewed),
        len(units),
        "units",
        "mappings.json",
        "No scoped review or executed comparison. A reviewed unit may still have untested branches.",
    )
    add(
        "Stale reviews",
        len(report["stale"]),
        len(report["findings"]),
        "source reviews",
        "report.json",
        "All historical source reviews expire when the measured scope changes.",
    )
    add(
        "Recorded adoption",
        sum(r["review_status"] == "ADOPTED" for r in report["evolution"]),
        len(report["evolution"]),
        "reviewed change groups",
        "audit/evolution/changes.json",
        "Only formally recorded adoptions. Partial matches and independent behavior excluded from numerator.",
    )
    cov = read(HERE / "baseline/coverage.json")
    data = cov["totals"]
    add(
        "Offline branch coverage",
        data["covered_branches"],
        data["num_branches"],
        "Python branches",
        "audit/baseline/coverage.json",
        "Historical coverage.py edges at "
        + cov["commit"]
        + " only. No TypeScript branches measured.",
    )
    return result


def upgrade_reviews() -> list:
    """Keep line references on the exact endpoints inspected for each upgrade."""
    return [
        {
            **row,
            "pythonCommit": PYTHON,
            "reference": REVISIONS[row["observed_at"]],
            "historical": True,
        }
        for row in read(HERE / "evolution/changes.json")
    ]


def action_items(report: dict, observations: list) -> list:
    triage = read(HERE / "probes/triage.json")
    records = []
    for key, row in report["findings"].items():
        if row["category"] != "aligned" or key in report["stale"]:
            records.append(
                {**row, "workstream": row["category"], "historical": key in report["stale"]}
            )
    for key, contract in report["contracts"].items():
        mismatches = {
            o["id"]: report["classification"]["cases"][o["id"]]
            for o in observations
            if o["contract"] == key and o["status"] == "MISMATCH"
        }
        if mismatches:
            item = triage.get(
                key,
                {
                    "severity": "unrated",
                    "impact": "New observable delta. Impact needs review.",
                    "recommendation": "Inspect the paired outputs and upstream source before deciding.",
                    "regression": "Replay all inputs and inspect error paths.",
                    "complexity": "unknown",
                },
            )
            records.append(
                {
                    **contract,
                    **item,
                    "id": "CASE-" + key,
                    "workstream": "differential follow-up",
                    "upstream": contract["symbols"]["upstream"],
                    "python": contract["symbols"]["python"],
                    "cases": mismatches,
                    "reproduction": "observations.json · "
                    + ", ".join(f"{k} ({v})" for k, v in mismatches.items()),
                }
            )
        for version, delta in report.get("versionCases", {}).items():
            changed = {
                k: v
                for k, v in delta["cases"].items()
                if k.startswith(key + "/") and v not in {"UNCHANGED", "NOW_ALIGNED"}
            }
            if changed:
                records.append(
                    {
                        **contract,
                        "id": "VERSION-" + version + "-" + key,
                        "workstream": "candidate review / " + version,
                        "upstream": contract["symbols"]["upstream"],
                        "python": contract["symbols"]["python"],
                        "cases": changed,
                        "severity": triage.get(key, {}).get("severity", "unrated"),
                        "complexity": "review",
                        "impact": "Changed or unavailable observations need a fresh contract review. The anchors below describe the primary reference.",
                        "recommendation": "Check removed or moved exports first. Compare raw inputs and results before adopting a candidate.",
                        "regression": "Execute every listed case on both versions. Require either paired evidence or a documented retirement decision.",
                        "reproduction": "report.json versionCases "
                        + version
                        + " · "
                        + ", ".join(f"{k} ({v})" for k, v in changed.items()),
                    }
                )
    for r in report["evolution"]:
        records.append(
            {
                **r,
                "impact": r["migration"],
                "regression": r["required_test"],
                "workstream": "upgrade / " + r["observed_at"],
            }
        )
    return sorted(records, key=lambda r: (r["severity"], r["domain"], r["id"]))


def backlog(items: list) -> str:
    lines = [
        "# Remediation queue",
        "",
        "Work in severity order. Combine overlapping review and case IDs before implementation. The same defect can produce several symptoms. Review each adoption against the named release. No item grants approval.",
        "",
        "## Delivery sequence",
        "",
        "1. Protect retained bytes, restore backed-up data where possible and gate destructive writes. Verify preview, apply, repeat, recovery and reindex.",
        "2. Check private-session admission, recall propagation and user isolation before any broader indexing.",
        "3. Reject ambiguous embedding batches before publication. Review cached vectors, repair invalid rows and test reopen.",
        "4. Align tools, prompts, source selection and lexical ranking together. Check full tool envelopes in a fresh and a reopened session.",
        "5. Resolve curation and backfill semantics before adding optional stores. Keep host authority and masking protections.",
        "6. Evaluate stable fixes and main-only changes individually. Maintain retained Dreaming with independent ownership and regression tests.",
        "",
    ]
    for n, row in enumerate(items, 1):
        provenance = ""
        if row.get("historical"):
            label = "Historical upgrade review" if "observed_at" in row else "STALE source review"
            provenance = f" / {label} at `{row['pythonCommit'][:12]}`"
        lines.extend(
            [
                f"## {n}. {row['id']} · {row['title']}",
                "",
                f"{row['severity']} / {row['domain']} / {row['workstream']} / {row['complexity']}"
                + provenance,
                "",
                row["impact"],
                "",
                row["recommendation"],
                "",
                "**Acceptance and regression checks**",
                "",
                row["regression"],
                "",
                "**Dependencies and source anchors**",
                "",
                *["- " + f"\x60{f}\x60" for f in row["upstream"] + row["python"]],
                "",
                row.get("reproduction", row.get("python_assessment", "")),
                "",
            ]
        )
    return "\n".join(lines)


def modules(up: dict, rows: list) -> dict:
    units = defaultdict(Counter)
    for s in up["symbols"].values():
        if s["unit"]:
            units[s["file"]]["units"] += 1
    for r in rows:
        for f in {up["symbols"][k]["file"] for k in r["upstream"]}:
            units[f][r["status"]] += 1
    return {k: dict(c) for k, c in sorted(units.items())}


def markdown(report: dict) -> str:
    lines = [
        "# Memory compatibility audit",
        "",
        f"Run \x60{report['id']}\x60 · {report['timestamp']} · tool {report['version']}",
        "",
        "**"
        + report["result"]
        + "**. This is an incomplete behavioral assessment. Findings, contracts, cases and units have different denominators. Matching the reference can reproduce a defect.",
        "",
        "[Explore the dashboard](dashboard.html) · [Remediation queue](backlog.md) · [Review details](findings.md) · [Module report](modules.md) · [Behavioral scope](scope.md) · [Machine report](report.json)",
        "",
        "## Source identities",
        "",
    ]
    for name, ref in report["refs"].items():
        url = URL["python" if name == "python" else "upstream"]
        lines.append(f"- {name} {ref.get('tag', '')} [{ref['commit']}]({url}/tree/{ref['commit']})")
    lines += ["", "## Priority source reviews", ""]
    if report["stale"]:
        lines += [
            "STALE entries describe earlier code. Recheck each risk against the current source and the paired evidence before acting.",
            "",
        ]
    for key, row in report["findings"].items():
        if row["severity"] == "P0" or key in ("LIFE-005", "SEARCH-003", "SEARCH-004", "HOST-001"):
            state = f" · STALE at {row['pythonCommit'][:12]}" if key in report["stale"] else ""
            lines.extend([f"**{key} · {row['title']}{state}**", "", row["impact"], ""])
    lines += [
        "## Evidence",
        "",
        f"Independent deletion checks {report['safety']}. A known unsafe result remains an open product risk. [Inspect bytes](safety.json).",
        "",
        f"Static trait comparisons {report['traits']}. Name-based candidates are hypotheses only. [Inspect pairs](traits.json).",
        "",
        f"Probe outcomes \x60{report['classification']['counts']}\x60. Reused observations {report['reused']}. Stale source reviews {len(report['stale'])}. Unresolved source anchors {len(report['unresolved'])}.",
        "",
        "| Measure | Count | Unit | Source | Scope and limitation |",
        "|---|---:|---|---|---|",
    ]
    for label, v in report["metrics"].items():
        lines.append(
            f"| {label} | {v['numerator']} / {v['denominator']} | {v['unit']} | {v['source']} | {v['limit']} |"
        )
    lines += ["", "## Version checks", ""]
    for key, item in report["changes"].items():
        lines.append(
            f"- [{key}]({key}.json) covers {item['files']} changed files and {item['symbols']} symbol changes. {item['units']} touch selected implementation units. {item['mapped']} bilateral links touch {item['pythonSymbols']} Python symbols. {item['unresolved']} unresolved records need review."
        )
    if report["changes"]:
        lines.extend(
            [
                "",
                "Affected links project the source manifest onto each earlier tree. Newer symbols with no original binding require separate review. A changed dependency can reach a large fraction of the graph.",
                "",
            ]
        )
    for key, item in report.get("versionCases", {}).items():
        lines.append(
            f"- {key} input comparison {item['counts']}. Counts refer to the same input and unchanged Python result."
        )
    for key, item in report["candidateResults"].items():
        lines.append(
            f"- {key} \x60{item['counts']}\x60. Candidate results are relative to the original observation register. An error has no parity verdict."
        )
    lines += [
        "",
        "## Remaining work",
        "",
        "Review unresolved mappings, dynamically resolved imports, newly changed production units and unmatched test definitions. Instrument native branches and run full paired interruption, concurrent-writer, provider and archive tests. A passing sampled contract does not establish universal equivalence.",
        "",
        "The source reviews and upgrade judgments refer to the revisions recorded inside the original review records. Use the raw change inventories for other references. Revalidate each affected judgment before adoption.",
        "",
    ]
    return "\n".join(lines)


def review_test_links(report: dict, review: dict) -> list[tuple[str, str]]:
    """Use the source pair from the review and the current run for audit artifacts."""
    upstream = review.get("lastVerified", {}).get("upstream") or review["reference"]
    tests = list(review.get("tests", []))
    tests.extend("upstream:" + t for t in review.get("related_upstream_tests", []))
    links = []
    for test in tests:
        path = test.removeprefix("upstream:")
        if test.startswith("upstream:"):
            target = f"{URL['upstream']}/blob/{upstream}/{path}"
        elif path.startswith("audit/"):
            # The original SDK revision predates the audit harness.
            revision = report["refs"]["python"]["commit"]
            target = f"{URL['python']}/blob/{revision}/{path}" if revision != PYTHON else ""
            for evidence in report.get("recordedEvidence", {}).values():
                if evidence["source"] == path:
                    target = evidence["file"]
                    break
        else:
            target = f"{URL['python']}/blob/{review['pythonCommit']}/{path}"
        links.append((path, target))
    return links


def details(report: dict) -> str:
    lines = ["# Source reviews", ""]
    for key, r in sorted(report["findings"].items(), key=lambda item: item[1]["severity"]):
        lines.extend(
            [
                f"## {key} · {r['title']}",
                "",
                f"{r['severity']} / {r['domain']} / {r['status']} / {r['confidence']} confidence"
                f" / {r['decision']} / complexity {r['complexity']}"
                + (" / STALE" if key in report["stale"] else ""),
                "",
            ]
        )
        for side, commit in (("upstream", r["reference"]), ("python", r["pythonCommit"])):
            for entry in r[side]:
                path = entry.split("#")[0]
                lines.append(
                    f"- [{entry}]({URL[side]}/blob/{commit}/{path}#L{entry.rsplit(':', 1)[1]})"
                )
        for field in (
            "trigger",
            "expected",
            "actual",
            "cause",
            "origin",
            "impact",
            "reproduction",
            "recommendation",
            "regression",
        ):
            lines += ["", "**" + field.title() + "**", "", r[field]]
        if r.get("reviewOutcome"):
            lines += ["", "**Review outcome · " + r["reviewOutcome"] + "**", "", r["verification"]]
        if r.get("records"):
            lines += ["", "**Historical evidence from the original studies**", ""]
            lines += [f"- [{record}]({record})" for record in r["records"]]
        lines += ["", "**Related tests**", ""]
        for path, url in review_test_links(report, r):
            lines.append(f"- [{path}]({url})" if url else f"- `{path}`")
        lines.append("")
    return "\n".join(lines)


# These checked-in measurements have independent boundaries and execution dates.
# Attach them to the relevant historical reviews without claiming a new execution.
SUPPLEMENTS = {
    "workspace": ("baseline/workspace.json", ["HOST-001", "HOST-002"]),
    "deletion": ("evolution/forget.json", ["RISK-001"]),
    "lifecycle": ("reviews/evidence/lifecycle.json", ["LIFE-001", "LIFE-002"]),
    "recall": ("probes/state/recall.json", ["LIFE-003", "LIFE-006"]),
    "privacy": ("privacy/evidence.json", ["LIFE-005", "PRIV-002"]),
    "search": (
        "reviews/evidence/search.json",
        ["SEARCH-001", "SEARCH-002", "SEARCH-003", "SEARCH-004", "SEARCH-006", "SEARCH-017"],
    ),
    "cache": ("provider/evidence.json", ["SEARCH-003"]),
    "flush": ("flush/observations.json", [f"FLUSH-{i:03d}" for i in range(1, 5)]),
    "smoke": ("history/smoke.json", ["PRIV-001"]),
    "prompts": ("history/prompts.json", ["HOST-005"]),
    "heartbeat": ("heartbeat/evidence.json", ["HOST-010"]),
    "automatic": ("automatic/observations.json", ["LIFE-008", "LIFE-009", "LIFE-017", "LIFE-020"]),
}


def supplements(folder, findings):
    index = {}
    for key, (path, links) in SUPPLEMENTS.items():
        if not findings:
            continue
        if set(links) - findings.keys():
            raise ValueError(f"Unbound historical evidence {path}")
        payload = read(HERE / path)
        name = "recorded-" + key + ".json"
        write(folder / name, payload)
        index[key] = dict(file=name, source="audit/" + path, digest=digest(payload), findings=links)
        for link in links:
            findings[link].setdefault("records", []).append(name)
    return index


def publish(
    folder: Path,
    report: dict,
    up: dict,
    py: dict,
    rows: list,
    tests: list,
    changes: dict,
    observations: list,
) -> None:
    subjects = scope.topics(report["findings"], report["contracts"]) if report["findings"] else []
    report["topics"] = dict(Counter(t["status"] for t in subjects))
    write(folder / "scope.json", subjects)
    write(folder / "scope.md", scope.markdown(subjects))
    report["recordedEvidence"] = supplements(folder, report["findings"])
    report["inventory"] = {"upstream": summary(up), "python": summary(py)}
    report["evolution"] = upgrade_reviews()
    report["metrics"] = metrics(up, py, rows, tests, report)
    report["modules"] = modules(up, rows)
    report["severity"] = dict(Counter(row["severity"] for row in report["findings"].values()))
    report["changes"] = {
        k: dict(
            files=len(d["files"]),
            symbols=len(d["symbols"]),
            units=sum(x["unit"] for x in d["symbols"]),
            kinds=d["kinds"],
            affected=len(d["affectedMappings"]),
            mapped=len(d["affectedBilateralMappings"]),
            unresolved=len(d["affectedUnresolved"]),
            pythonSymbols=len(d["affectedPythonSymbols"]),
            source=d["source"],
            target=d["target"],
        )
        for k, d in changes.items()
    }
    items = action_items(report, observations)
    write(folder / "backlog.json", items)
    write(folder / "backlog.md", backlog(items))
    write(folder / "report.json", report)
    write(folder / "report.md", markdown(report))
    write(folder / "findings.md", details(report))
    write(
        folder / "modules.md",
        "# Upstream modules\n\nCounts after units are mapping records. Overlap is possible.\n\n"
        + "\n".join(f"- \x60{f}\x60 {dict(v)}" for f, v in report["modules"].items())
        + "\n",
    )
    explicit = {
        side: {s for m in rows if m["method"] != "inventory" for s in m[side]}
        for side in ("upstream", "python")
    }
    locations = {}
    for side, inv in (("upstream", up), ("python", py)):
        locations[side] = {
            s: [v["line"], v["end"], v["kind"], v["signature"], inv["files"][v["file"]]["scope"]]
            for s, v in inv["symbols"].items()
            if v["unit"] or v["test"] or s in explicit[side]
        }
    ui_changes = {k: [s for s in d["symbols"] if s["unit"]] for k, d in changes.items()}
    candidate_cases = {
        key: read(folder / (key + "-observations.json")) for key in report["candidateResults"]
    }
    payload = dict(
        testLinks={
            row["id"]: review_test_links(report, row)
            for row in [
                *report["findings"].values(),
                *report["evolution"],
                *report.get("deviations", []),
            ]
        },
        experiments=candidate_cases,
        topics=subjects,
        guards=read(folder / "safety.json"),
        report=report,
        maps=rows,
        locations=locations,
        obs=observations,
        tests=tests,
        changes=ui_changes,
    )
    html = (HERE / "dashboard.html").read_text(encoding="utf-8")
    write(
        folder / "dashboard.html",
        html.replace("/* DATA */", encode(payload).decode().replace("<", r"\u003c")),
    )
