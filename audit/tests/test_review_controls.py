"""Reproduce evidence gaps found during independent PR review."""

from copy import deepcopy

import pytest

from audit import guards, model, pr_gate
from audit.history.check_cases import CATALOG
from audit.sources import digest, read


def test_release_collection_includes_new_sdk_recovery_variants():
    from audit.history import check_cases

    archived = read(CATALOG)
    assert archived["sdk"].startswith("d51d9a60")
    assert len(archived["cases"]) == 92
    current = check_cases.catalog()
    assert current.items() >= archived["cases"].items()
    changes = set(current) - set(archived["cases"])
    paired = {name for name in changes if current[name] == "both_runtimes"}
    assert paired == {
        "tests/integration/test_active_hook_source.py::test_registered_active_memory_hook",
        "tests/integration/test_active_memory_source.py::test_active_memory_against_pinned_plugin",
    }
    changes -= paired
    assert len(changes) == 7
    assert all("test_queued_checkpoint_recovery" in name and current[name] == "sdk_only"
               for name in changes)


def test_module_level_owner_cannot_become_an_unrelated_method():
    path = "memory_remains/consolidation/session_repair.py"
    name = "repair_dreaming_artifacts"
    ref = f"{path}#{name}:64"
    moved = f"{path}#Legacy.{name}"
    attrs = dict(name=name, qualified=f"Legacy.{name}", file=path, line=60, end=70)
    inventory = {"symbols": {moved: attrs}}
    assert model.lookup(inventory)(moved + ":60") == moved
    assert model.lookup(inventory)(ref) is None


def paired():
    data = [dict(id="rule/1", contract="rule", input=1, upstream=2, python=2, status="MATCH")]
    frozen = {"cases": {"rule/1": digest(1)}, "oracle": {"rule/1": digest([2, 2])}}
    safety = guards.replay()
    parent = {
        "identity": {"commit": "b" * 40, "tree": "c" * 40},
        "observations": deepcopy(data),
        "safety": deepcopy(safety),
    }
    return parent, data, safety, frozen, {"rule": {}}, {}


@pytest.mark.parametrize("change", ["missing", "duplicate", "expected", "verdict", "name"])
def test_parallel_loss_or_mutation_of_both_safety_inputs_blocks(change):
    args = paired()
    for safety in (args[0]["safety"], args[2]):
        if change == "missing":
            safety.pop()
        elif change == "duplicate":
            safety.append(safety[0])
        elif change == "expected":
            safety[0]["required"]["repeat"] = "not the same"
        elif change == "name":
            safety[0]["id"] += "-alternate"
        else:
            safety[0]["observed"]["apply"] = "different"
            safety[0]["status"] = "PASS"
    with pytest.raises(ValueError):
        pr_gate.comparison(*args)


def test_guard_catalog_is_locked_independently_of_the_two_sdk_runs(monkeypatch):
    cases = list(guards._controls())
    monkeypatch.setattr(guards, "_controls", lambda: iter(cases[1:]))
    with pytest.raises(ValueError, match="Frozen deletion"):
        guards.replay()


@pytest.mark.parametrize("field", ["pullRequestExit", "frozenGateExit", "result", "safety"])
def test_recomputed_verdict_rejects_stale_or_inconsistent_exit_fields(field):
    args = paired()
    args[1][0].update(python=3, status="MISMATCH")
    change = pr_gate.comparison(*args)
    assert change["newOrChanged"] == ["rule/1"]
    report = dict(
        classification=model.classify(args[1], args[4], args[5]),
        pullRequest=change,
        result="NEW_DIFFERENCE",
        pullRequestExit=1,
        frozenGateExit=1,
        safety={"PASS": 15},
        unresolved={},
        stale=[],
        findings={},
    )
    pr_gate.verify_decision(report, change, args[2], {})
    report[field] = {"result": "REVIEW_REQUIRED", "safety": {"PASS": 14}}.get(field, 0)
    with pytest.raises(ValueError):
        pr_gate.verify_decision(report, change, args[2], {})


@pytest.mark.parametrize("variant", ["unsealed", "no-decision", "no-base", "missing-exit"])
def test_pr_artifact_set_must_be_complete(tmp_path, variant):
    from audit import engine
    from audit.sources import write

    report = {
        "id": "test",
        "evidenceHash": digest([]),
        "pullRequest": {},
        "pullRequestExit": 0,
        "frozenGateExit": 1,
    }
    if variant == "no-decision":
        for field in ("pullRequest", "pullRequestExit", "frozenGateExit"):
            del report[field]
    elif variant == "missing-exit":
        del report["frozenGateExit"]
    write(tmp_path / "report.json", report)
    for name in (
        "observations.json", "mappings.json", "upstream.json.gz", "python.json.gz",
        "safety.json", "inputs.json", "open.json", "product-changes.json",
    ):
        write(tmp_path / name, [])
    base = tmp_path / "base-replay.json"
    if variant not in ("unsealed", "no-base"):
        write(base, {})
    engine.seal(tmp_path, "test")
    if variant == "unsealed":
        write(base, {})
    with pytest.raises(ValueError, match="Incomplete PR evidence"):
        engine.verify_output(tmp_path)
