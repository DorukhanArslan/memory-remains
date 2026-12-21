"""Controlled mutations and negative checks for the audit itself."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from audit import engine, impact, model
from audit.__main__ import main
from audit.guards import check_files
from audit.inventory import inventory
from audit.reports import metrics, publish
from audit.sources import HERE, PIN, REFS, digest, read, write

SOURCE = """def search(query, weight=0.7, limit=5):
    if weight < 0.3:
        raise ValueError("unsupported")
    prompt = "Find a memory"
    alias = "maxResults"
    sql = "SELECT text FROM notes"
    return query, weight, limit, prompt, alias, sql
"""
CONTRACTS = {
    "core": {"python": ["entry.py"], "upstream": ["core.ts"], "closedGraph": True},
    "independent": {"python": ["other.py"], "upstream": ["other.ts"], "closedGraph": True},
}


def project(path: Path, source=SOURCE):
    for name, text in {
        "entry": "from reader import read\ndef consume(): return read()",
        "reader": "from config import search\ndef read(): return search('fixture')",
        "config": source,
        "other": "def separate(): return True",
    }.items():
        (path / (name + ".py")).write_text(text)
    return inventory(path, "python")


@pytest.mark.parametrize(
    "before,after",
    [
        ("limit=5", "limit=6"),
        ("weight=0.7", "weight=0.8"),
        ("0.3", "0.35"),
        ("Find a memory", "Search optional files"),
        ("maxResults", "limit"),
        ("SELECT text", "SELECT title"),
        ("unsupported", "denied"),
        ("ValueError", "RuntimeError"),
        ("return query", "return query.strip()"),
    ],
)
def test_transitive_invalidation(tmp_path, before, after):
    old = project(tmp_path)
    new = project(tmp_path, SOURCE.replace(before, after))
    result = impact.plan(old, new, CONTRACTS, "python")
    assert "entry.py" in result["affected"]
    assert "core" in result["rerun"]
    assert result["eligible"] == ["independent"]
    assert (
        impact.fingerprints(old["files"])["entry.py"]
        != impact.fingerprints(new["files"])["entry.py"]
    )
    assert result["symbols"][0]["change"] == "modified"


def test_deletion_relocation_and_change_of_signature(tmp_path):
    source = project(tmp_path)
    row = impact.changes(source, project(tmp_path, SOURCE.replace("search(", "lookup(")))
    assert row["symbols"][0]["renameCandidates"] == ["config.py#lookup"]
    assert [s["change"] for s in row["symbols"]] == ["removed", "added"]
    assert impact.changes(source, project(tmp_path, SOURCE.replace("limit=5", "limit=6")))[
        "symbols"
    ][0]["signatureChanged"]
    assert impact.changes(source, project(tmp_path, ""))["symbols"][0]["change"] == "removed"
    assert not impact.changes(source, source)["reviewRequired"]


def test_cycle_and_callers(tmp_path):
    inv = project(tmp_path, "import reader\n" + SOURCE)
    changed = project(tmp_path, "import reader\n" + SOURCE.replace("0.3", "0.4"))
    a, b = [impact.fingerprints(q["files"]) for q in [inv, changed]]
    assert all(a[p] != b[p] for p in ["entry.py", "reader.py", "config.py"])
    assert a["other.py"] == b["other.py"]
    changed["files"]["entry.py"]["hash"] = "new caller"
    result = impact.changes(inv, changed)
    assert "reader.py" in result["affected"]


def test_fixture_and_uncertain_dependencies(tmp_path):
    folder = tmp_path / "tests/fixtures"
    folder.mkdir(parents=True)
    fixture = folder / "seed.json"
    fixture.write_text('{"count":3}')
    old = project(tmp_path)
    fixture.write_text('{"count":4}')
    new = project(tmp_path)
    new["files"]["entry.py"]["dynamic"] = True
    result = impact.plan(old, new, CONTRACTS, "python")
    assert "tests/fixtures/seed.json" in result["files"]
    assert result["eligible"] == []
    assert not impact.plan(old, old, CONTRACTS, "python", True)["eligible"]


def case(status="MATCH"):
    return {
        "id": "one",
        "contract": "core",
        "input": 1,
        "upstream": 1,
        "python": 1 if status == "MATCH" else 0,
        "status": status,
    }


@pytest.mark.parametrize(
    "condition", ["fixture", "runtime", "normalization", "tool", "dependency", "environment"]
)
def test_old_evidence_invalidated(condition):
    evidence = [case()]
    key = {condition: "before"}
    old = {"inputs": key, "evidenceHash": digest(evidence)}
    assert engine.reuse(old, key, evidence, {"core": {}})
    assert not engine.reuse(old, {condition: "after"}, evidence, {"core": {}})
    assert not engine.reuse(old, key, [case("ERROR")], {"core": {}})
    assert not engine.reuse(old, key, [], {"core": {}})


def test_classification_and_resolution_review():
    bad = case("MISMATCH")
    saved = {"one": model.observation_hash(bad)}

    def classify(r):
        return model.classify([r], CONTRACTS, saved)["cases"]["one"]

    assert classify(bad) == "OPEN"
    assert classify(dict(bad, python=7)) == "REGRESSION"
    assert classify(dict(bad, input=2)) == "REGRESSION"
    assert classify(case()) == "RECHECK_RESOLUTION"
    for value in ["ERROR", "UNAVAILABLE", "SKIPPED"]:
        assert classify(case(value)) == value
    with pytest.raises(ValueError):
        classify(dict(bad, status="MATCH"))
    with pytest.raises(ValueError):
        model.classify([case(), case()], CONTRACTS, {})
    assert set(model.classify([], CONTRACTS, saved)["missingContracts"]) == set(CONTRACTS)


def test_registered_exception_cannot_hide_changes():
    reg = read(HERE / "deviations.json")
    model.validate_deviations(reg, model.reviews(), engine.probes.contracts())
    for key, value in [
        ("mappings", ["none"]),
        ("symbols", ["bad"]),
        ("tests", ["bad"]),
        ("contracts", ["unknown"]),
        ("decision", "AUTO_PASS"),
    ]:
        with pytest.raises(ValueError):
            model.validate_deviations(
                [{**reg[0], key: value}], model.reviews(), engine.probes.contracts()
            )
    assert model.classify([case("MISMATCH")], CONTRACTS, {})["counts"] == {"REGRESSION": 1}


def test_fail_closed_mappings(tmp_path):
    py = project(tmp_path)
    up = {"symbols": {}, "files": {}}
    rows, _ = model.mappings(up, py, {}, {}, set(), links=[])
    assert all(r["status"] == "UNVERIFIED" for r in rows)
    for bad in [
        rows[:-1],
        rows + rows[:1],
        [*rows, dict(rows[0], id="extra", python=["unknown"])],
        [*rows, dict(rows[0], id="extra", relationship="one-to-one")],
    ]:
        with pytest.raises(ValueError):
            model.validate_mappings(bad, up, py)


def test_byte_safety_regression():
    bad = {"preview": "whole", "apply": "", "repeat": ""}
    phases = {k: {"file": v} for k, v in bad.items()}
    assert check_files(phases, "whole", "keep", bad)["status"] == "KNOWN_UNSAFE"
    phases["preview"]["file"] = ""
    assert check_files(phases, "whole", "keep", bad)["status"] == "REGRESSION"


def test_report_and_integrity(tmp_path):
    inv = project(tmp_path)
    rows, _ = model.mappings(inv, inv, {}, {}, set(), links=[])
    report = dict(
        id="test",
        version="1",
        timestamp="test",
        result="OPEN_FINDINGS",
        classification={"counts": {"MATCH": 1}, "missingCases": []},
        refs={"upstream": PIN, "python": REFS["python"]},
        candidateResults={},
        evolution=[],
        stale=[],
        findings={},
        contracts={},
        unresolved={},
        reused=False,
        evidenceHash=digest([case()]),
        safety={},
        traits={},
    )
    values = metrics(inv, inv, rows, [], report)
    assert values["Differential agreement"]["numerator"] == 1
    assert values["Upstream mapped"]["numerator"] == 0
    assert values["Unverified upstream"]["numerator"] == values["Upstream mapped"]["denominator"]
    for name, value in [
        ("observations.json", [case()]),
        ("mappings.json", rows),
        ("upstream.json.gz", inv),
        ("python.json.gz", inv),
        ("safety.json", []),
    ]:
        write(tmp_path / name, value)
    publish(tmp_path, report, inv, inv, rows, [], {}, [dict(case(), input="</script>")])
    assert "Memory compatibility" in (tmp_path / "report.md").read_text()
    assert (tmp_path / "dashboard.html").read_text().count("</script>") == 1
    engine.seal(tmp_path, "test")
    assert engine.verify_output(tmp_path)["id"] == "test"
    write(tmp_path / "observations.json", [])
    with pytest.raises(ValueError):
        engine.verify_output(tmp_path)


def test_exit_codes_and_offline_check(tmp_path):
    assert main(["check"]) == 0
    assert main(["verify", str(tmp_path)]) == 4
    assert main(["fetch", "--target", "../../invalid"]) == 2
    assert main(["compare", "--upstream", str(tmp_path / "absent")]) == 4


def test_parameters_are_not_identity():
    a = case()
    b = copy.deepcopy(a)
    b["upstream"] = True
    with pytest.raises(ValueError):
        model.classify([b], CONTRACTS, {})


def test_locked_inputs_and_oracle():
    row = dict(case(), id="core/a")
    baseline = {"cases": {"core/a": digest(1)}, "oracle": {"core/a": digest([1, 1])}}
    assert model.validate_cases(baseline, {"core": {"a": 1, "new": 0}}, {}) == 2
    for suite in [{}, {"core": {"a": 7}}]:
        with pytest.raises(ValueError):
            model.validate_cases(baseline, suite, {})
    model.validate_observations(baseline, [row], True)
    drift = dict(row, upstream=9, python=9)
    model.validate_observations(baseline, [drift], False)
    for item in [drift, dict(row, input=2), dict(row, raw={"upstream": 0})]:
        with pytest.raises(ValueError):
            model.validate_observations(baseline, [item], True)


@pytest.mark.parametrize(
    "kind,a,b",
    [
        ("NEW_DIVERGENCE", case(), dict(case(), upstream=5, status="MISMATCH")),
        ("UNCHANGED", case(), case()),
        ("CHANGED_INPUT", case(), dict(case(), input=6)),
        ("CHANGED_DIVERGENCE", case("MISMATCH"), dict(case("MISMATCH"), upstream=5)),
        ("PYTHON_DRIFT", case(), case("MISMATCH")),
        ("NO_VERDICT", case(), case("ERROR")),
        ("NOW_ALIGNED", case("MISMATCH"), dict(case(), python=0, upstream=0)),
        ("MISSING_CASE", case(), None),
    ],
)
def test_changed_reference(kind, a, b):
    from audit.versions import compare_cases

    result = compare_cases([a], [b] if b else [])
    assert result == {"cases": {"one": kind}, "counts": {kind: 1}}


def test_reviewed_test_links_do_not_survive_removed_tests():
    up = {"symbols": {"native": {"test": True}}}
    py = {"symbols": {"sdk": {"test": True}}}
    pairs = [{"id": "native", "python": ["sdk"], "coverage": "partial"}]
    assert model.test_map(up, py, pairs) == pairs
    with pytest.raises(ValueError):
        model.test_map(up, {"symbols": {}}, pairs)


def test_cache_corruption_rebuilds_inventory(tmp_path, monkeypatch):
    from audit import sources

    monkeypatch.setattr(sources, "CACHE", tmp_path / "cache")
    folder = tmp_path / "sdk"
    folder.mkdir()
    project(folder)
    original = sources.snapshot(folder, {"tree": "mock"}, "python")
    cache = next((tmp_path / "cache/inventory").glob("*.json.gz"))
    write(cache, {"bad": True})
    assert sources.snapshot(folder, {"tree": "mock"}, "python") == original


def test_backlog_exposes_new_case_alongside_historical_case():
    from audit.reports import action_items

    key = "artifact-path"
    rows = [dict(case("MISMATCH"), id=key + "/" + name, contract=key) for name in ("old", "new")]
    report = {
        "contracts": {key: engine.probes.contracts()[key]},
        "findings": {},
        "evolution": [],
        "classification": {"cases": {key + "/old": "OPEN", key + "/new": "REGRESSION"}},
        "versionCases": {"pin-main": {"cases": {key + "/old": "NO_VERDICT"}}},
    }
    items = {r["id"]: r for r in action_items(report, rows)}
    assert items["CASE-" + key]["cases"][key + "/new"] == "REGRESSION"
    assert items["VERSION-pin-main-" + key]["cases"][key + "/old"] == "NO_VERDICT"


def test_isolated_run_detected_adapter_mutation():
    mutation = read(HERE / "baseline/mutation.json")
    old, new = mutation["previous"], mutation["current"]
    assert old["inputs"]["python"] == new["inputs"]["python"]
    assert old["inputs"]["upstream"] == new["inputs"]["upstream"]
    assert old["inputs"]["context"] != new["inputs"]["context"]
    assert not new["reused"] and new["case"] == "REGRESSION"
    assert new["counts"]["REGRESSION"] == 1
    assert mutation["case"]["status"] == "MISMATCH"
    assert all(mutation["case"]["contract"] in choices for choices in mutation["planned"].values())


def test_behavior_queue_retains_open_questions():
    from audit.scope import markdown, topics

    subjects = topics(model.reviews(), engine.probes.contracts())
    assert len(subjects) >= 338
    assert not any(t["status"] not in {"NO_LINK", "REVIEW_REQUIRED"} for t in subjects)
    assert {t["domain"] for t in subjects} == model.DOMAINS - {"other"}
    rendered = markdown(subjects)
    assert all(t["id"] in rendered and t["investigate"] in rendered for t in subjects)


def test_cli_output_codes_for_probe_failures(monkeypatch, capsys):
    from audit import __main__ as cli
    import json

    for result, code in [("NEW_DIFFERENCE", 1), ("INCOMPLETE_CANDIDATE", 5)]:
        monkeypatch.setattr(cli, "run_audit", lambda args: ({"result": result}, code))
        assert main(["compare"]) == code
        assert json.loads(capsys.readouterr().out)["result"] == result

    def timeout(args):
        raise RuntimeError("Controlled worker failure")

    monkeypatch.setattr(cli, "run_audit", timeout)
    assert main(["compare"]) == 3
    assert json.loads(capsys.readouterr().out)["result"] == "INFRASTRUCTURE_FAILURE"
