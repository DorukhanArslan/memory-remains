"""Resolve dry-run inputs against local GitHub Actions fixtures."""

import json

import pytest

from scripts import resolve_release_runs as resolver


REPO = "owner/repo"
SHA = "a" * 40
PACKAGE = "offline.yml"
COMPARISON = "equivalence-december.yml"
FULL = {"mode": "full", "sdk": {"commit": SHA}, "fullScopePassed": True}


def run(workflow, run_id, **changes):
    return {
        "id": run_id,
        "path": f".github/workflows/{workflow}",
        "head_sha": SHA,
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
        "event": "workflow_dispatch",
        "created_at": "2026-01-02T00:00:00Z",
    } | changes


@pytest.fixture
def actions(monkeypatch):
    workflows, reports, unavailable = {}, {}, set()

    def runs(repo, sha, workflow):
        assert (repo, sha) == (REPO, SHA)
        return workflows[workflow]  # A manual input must never trigger a lookup.

    def available(repo, run_id, artifact):
        assert repo == REPO and isinstance(run_id, int)
        names = {"checked-distributions": PACKAGE, "current-memory-comparison": COMPARISON}
        assert any(row["id"] == run_id for row in workflows[names[artifact]])
        return run_id not in unavailable

    def download_report(repo, run_id, directory):
        assert repo == REPO and run_id not in unavailable
        report = reports[run_id]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "comparison.json").write_text(
            report if isinstance(report, str) else json.dumps(report)
        )

    monkeypatch.setattr(resolver, "runs", runs)
    monkeypatch.setattr(resolver, "available", available)
    monkeypatch.setattr(resolver, "download_report", download_report)
    return workflows, reports, unavailable


def test_blank_inputs_select_newest_eligible_runs(actions):
    workflows, reports, unavailable = actions
    workflows[PACKAGE] = [
        run(PACKAGE, 99, created_at="2026-01-01T00:00:00Z"),
        run(PACKAGE, 11),
        run(PACKAGE, 12, event="push"),
        run(PACKAGE, 13),
        run(PACKAGE, 14, head_branch="feature"),
        run(PACKAGE, 15, head_sha="b" * 40),
        run(PACKAGE, 16, event="pull_request"),
        run(PACKAGE, 17, conclusion="failure"),
        run(PACKAGE, 18, status="in_progress"),
        run(PACKAGE, 19, path=".github/workflows/release-dry-run.yml"),
    ]
    workflows[COMPARISON] = [run(COMPARISON, i) for i in range(20, 28)]
    workflows[COMPARISON].append(run(COMPARISON, 28, event="push"))
    unavailable.update({13, 27})
    reports.update(
        {
            20: FULL,
            21: FULL,
            22: FULL | {"fullScopePassed": False},
            23: FULL | {"fullScopePassed": "true"},
            24: FULL | {"sdk": {"commit": "b" * 40}},
            25: FULL | {"mode": "smoke"},
            26: "{invalid",
            28: FULL,
        }
    )
    assert resolver.resolve(REPO, SHA, "", "  ") == ("12", "21")


@pytest.mark.parametrize("package,comparison", [("51", "52"), ("", "52"), ("51", "")])
def test_explicit_ids_are_preserved_without_lookup(actions, package, comparison):
    workflows, reports, _ = actions
    if not package:
        workflows[PACKAGE] = [run(PACKAGE, 61)]
    if not comparison:
        workflows[COMPARISON] = [run(COMPARISON, 62)]
        reports[62] = FULL
    assert resolver.resolve(REPO, SHA, package, comparison) == (package or "61", comparison or "62")


@pytest.mark.parametrize("package,comparison", [("0", "2"), ("-1", "2"), ("1", "2.0"), ("1", "x")])
def test_invalid_ids_are_never_replaced_by_automatic_choices(actions, package, comparison):
    with pytest.raises(ValueError):
        resolver.resolve(REPO, SHA, package, comparison)


@pytest.mark.parametrize("package,comparison", [("", "52"), ("51", "")])
def test_missing_package_or_no_passing_full_report_fails(actions, package, comparison):
    workflows, reports, _ = actions
    workflows[PACKAGE] = []
    workflows[COMPARISON] = [run(COMPARISON, 62)]
    reports[62] = FULL | {"mode": "smoke"}
    with pytest.raises(ValueError):
        resolver.resolve(REPO, SHA, package, comparison)


def test_selection_outputs_and_links_distinguish_the_manual_id(actions, tmp_path, monkeypatch):
    workflows, _, _ = actions
    workflows[PACKAGE] = [run(PACKAGE, 100, event="push")]
    output = tmp_path / "output"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("PACKAGE_RUN", raising=False)
    monkeypatch.setenv("COMPARISON_RUN", "111")
    resolver.main()
    assert output.read_text().splitlines() == ["package_run=100", "comparison_run=111"]
    assert f"{REPO}/actions/runs/100) (automatic)" in summary.read_text()
    assert f"{REPO}/actions/runs/111) (manual)" in summary.read_text()


def test_artifact_must_match_the_name_and_still_be_available(monkeypatch):
    rows = [
        {"name": "checked-distributions", "expired": True},
        {"name": "other", "expired": False},
    ]
    monkeypatch.setattr(
        resolver.subprocess, "check_output", lambda cmd: json.dumps({"artifacts": rows})
    )
    assert not resolver.available(REPO, 110, "checked-distributions")
    rows[0]["expired"] = False
    assert resolver.available(REPO, 110, "checked-distributions")
