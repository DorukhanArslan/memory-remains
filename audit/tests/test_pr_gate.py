"""A PR must neither introduce new drift nor reintroduce a previously repaired case."""

from copy import deepcopy

import pytest

from audit import pr_gate
from audit.sources import IdentityError, digest


def _sample(answer):
    return {
        "id": "rule/sample",
        "contract": "rule",
        "input": {"x": 1},
        "upstream": 2,
        "python": answer,
        "status": "MATCH" if answer == 2 else "MISMATCH",
    }


def _compare(before, after, *, mutate=lambda value: None, registered=True):
    safety = pr_gate.guards.replay()
    parent = {
        "identity": {"commit": "a" * 40},
        "observations": [_sample(before)],
        "safety": deepcopy(safety),
    }
    mutate(parent)
    frozen = {"cases": {"rule/sample": digest({"x": 1})}, "oracle": {"rule/sample": digest([2, 2])}}
    known = {"rule/sample": pr_gate.model.observation_hash(_sample(0))} if registered else {}
    return pr_gate.comparison(parent, [_sample(after)], safety, frozen, {"rule": {}}, known)


def test_prior_discrepancy_is_not_approval():
    change = _compare(3, 3)
    assert change["unchangedOpen"] == ["rule/sample"]
    assert pr_gate.gate_code(1, "NEW_DIFFERENCE", {}, {}, change) == 0
    for result, code in (
        ("ORACLE_FAILURE", 3),
        ("MISSING_EVIDENCE", 5),
        ("REFERENCE_DIFFERENCE", 1),
    ):
        assert pr_gate.gate_code(code, result, {}, {}, change) == code
    assert pr_gate.gate_code(1, "NEW_DIFFERENCE", {"stale": ["missing"]}, {}, change) == 1
    assert pr_gate.gate_code(1, "NEW_DIFFERENCE", {}, {"REGRESSION": 1}, change) == 1


@pytest.mark.parametrize(
    "before,after,registered", [(3, 4, True), (2, 0, True), (2, 4, False), (4, 4, False)]
)
def test_new_changed_and_reintroduced_mismatches_fail(before, after, registered):
    change = _compare(before, after, registered=registered)
    assert change["newOrChanged"] == ["rule/sample"]
    assert pr_gate.gate_code(0, "OPEN_FINDINGS", {}, {}, change) == 1
    assert pr_gate.gate_code(1, "NEW_DIFFERENCE", {}, {}, change) == 1


def test_resolution_stays_under_review():
    assert _compare(3, 2)["recheckResolution"] == ["rule/sample"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["safety"].clear(),
        lambda p: p["safety"][0]["required"].clear(),
        lambda p: p["observations"].clear(),
        lambda p: p["observations"].extend(p["observations"]),
        lambda p: p["observations"][0].update(status="UNAVAILABLE"),
        lambda p: p["observations"][0].update(input={"x": 0}),
        lambda p: p["observations"][0].update(upstream=7),
    ],
)
def test_missing_or_mutated_parent_has_no_success_state(mutate):
    with pytest.raises(ValueError):
        _compare(3, 3, mutate=mutate)


def test_base_must_be_exact_parent(monkeypatch):
    monkeypatch.setattr(pr_gate, "git", lambda *a: "a" * 40)
    for ref in ("main", "HEAD^", "", "a" * 39, "b" * 40):
        with pytest.raises(IdentityError):
            pr_gate.base_identity(ref)
    assert pr_gate.base_identity("a" * 40)["commit"] == "a" * 40


@pytest.fixture
def proposal(tmp_path, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git("config", "user.name", "Integration fixture")
    git("config", "user.email", "test@example.invalid")
    tree = git("write-tree")

    def commit(title, *parents):
        return git("commit-tree", tree, "-m", title, *(arg for p in parents for arg in ("-p", p)))

    base = commit("initial")
    head = commit("topic", base)
    parent = commit("concurrent main update", base)
    merge = commit("proposed merge", parent, head)
    git("update-ref", "HEAD", merge)
    monkeypatch.setattr(pr_gate, "ROOT", tmp_path)
    return base, parent, head, merge, commit, git


def test_event_base_can_lag_but_only_the_actual_parent_is_replayed(proposal):
    base, parent, head, _, _, _ = proposal
    assert pr_gate.event_parent(base, head) == parent
    assert pr_gate.event_parent(parent, head) == parent
    # A direct --pr-base argument without a validated event head stays strict.
    with pytest.raises(IdentityError):
        pr_gate.base_identity(base)


def test_unrelated_reversed_and_malformed_event_refs_are_rejected(proposal):
    base, parent, head, merge, commit, _ = proposal
    for event_base, event_head in (
        (head, parent), (commit("other"), head), (commit("advanced", parent), head),
        (base, merge), (merge, head), (base, "HEAD"), ("", head), (parent[:8], head),
    ):
        with pytest.raises(IdentityError):
            pr_gate.event_parent(event_base, event_head)


def test_only_two_parent_merges_are_eligible(proposal):
    base, parent, head, _, commit, git = proposal
    for value in (parent, commit("multi", parent, head, commit("other"))):
        git("update-ref", "HEAD", value)
        with pytest.raises(IdentityError):
            pr_gate.event_parent(base, head)


def test_event_base_must_be_a_commit_object(proposal):
    base, _, head, _, _, git = proposal
    git("tag", "-a", "old-base", "-m", "points to a valid ancestor", base)
    with pytest.raises(IdentityError):
        pr_gate.event_parent(git("rev-parse", "refs/tags/old-base"), head)
