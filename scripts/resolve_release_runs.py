"""Select missing run IDs for a release rehearsal. Staging verifies both IDs again."""

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

from scripts.release_assets import passing_comparison


PACKAGE = "offline.yml"
COMPARISON = "equivalence-december.yml"
FULL_TITLE = "Current OpenClaw memory comparison (full)"
ACTIVE = {"requested", "queued", "pending", "waiting", "in_progress"}


def matches(run: dict, sha: str, workflow: str) -> bool:
    return (
        run["head_sha"] == sha
        and run["head_branch"] == "main"
        and run["path"] == f".github/workflows/{workflow}"
        and (
            run["event"] == "workflow_dispatch" or (workflow == PACKAGE and run["event"] == "push")
        )
    )


def runs(repo: str, sha: str, workflow: str) -> list[dict]:
    endpoint = f"repos/{repo}/actions/workflows/{workflow}/runs"
    # One JSON object per line keeps paginated responses separate.
    output = subprocess.check_output(
        [
            "gh",
            "api",
            f"{endpoint}?branch=main&head_sha={sha}&per_page=100",
            "--paginate",
            "--jq",
            ".workflow_runs[] | @json",
        ],
        text=True,
    )
    return [json.loads(line) for line in output.splitlines() if line]


def get_run(repo: str, run_id: str) -> dict:
    # Retry only status reads. Repeating a dispatch could start duplicate work.
    delays = iter((5, 10))
    while True:
        try:
            return json.loads(
                subprocess.check_output(
                    ["gh", "api", f"repos/{repo}/actions/runs/{run_id}"], timeout=30
                )
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            delay = next(delays, None)
            if delay is None:
                raise
            time.sleep(delay)


def available(repo: str, run_id: int, artifact: str) -> bool:
    endpoint = f"repos/{repo}/actions/runs/{run_id}/artifacts?name={artifact}"
    rows = json.loads(subprocess.check_output(["gh", "api", endpoint]))["artifacts"]
    return any(row["name"] == artifact and not row["expired"] for row in rows)


def download_report(repo: str, run_id: int, directory: Path) -> None:
    subprocess.run(
        [
            "gh",
            "run",
            "download",
            str(run_id),
            "--repo",
            repo,
            "--name",
            "current-memory-comparison",
            "--dir",
            str(directory),
        ],
        check=True,
    )


def full_comparison(repo: str, run_id: int, sha: str) -> bool:
    # Smoke and full runs publish the same artifact name. Inspect the actual report.
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        download_report(repo, run_id, directory)
        try:
            report = json.loads((directory / "comparison.json").read_bytes())
        except (FileNotFoundError, ValueError):
            return False
        return passing_comparison(report, sha)


def select_run(repo: str, sha: str, workflow: str, artifact: str, pinned: str) -> str:
    """Prefer a usable success, then an active check. Blank requests a new run."""
    active = ""
    if pinned:
        # Validate overrides before the other check can incur a new dispatch.
        candidates = [get_run(repo, pinned)]
    else:
        candidates = runs(repo, sha, workflow)
        candidates.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
    for run in candidates:
        if not matches(run, sha, workflow):
            continue
        run_id = run["id"]
        if pinned and str(run_id) != pinned:
            raise ValueError(f"Expected run {pinned}, got {run_id}")
        if run["status"] in ACTIVE:
            # Only an active comparison needs the title hint. Staging checks the report.
            if not active and (workflow == PACKAGE or run.get("display_title") == FULL_TITLE):
                active = str(run_id)
            continue
        if run["status"] != "completed" or run["conclusion"] != "success":
            continue
        if not available(repo, run_id, artifact):
            continue
        if workflow == PACKAGE or full_comparison(repo, run_id, sha):
            return str(run_id)
    if pinned and not active:
        raise ValueError(f"Run {pinned} is not a usable {workflow} run for main at {sha}")
    return active


def resolve(repo: str, sha: str, package_run: str, comparison_run: str) -> tuple[str, str]:
    package_run, comparison_run = package_run.strip(), comparison_run.strip()
    for name, value in [("package_run", package_run), ("comparison_run", comparison_run)]:
        if value and not re.fullmatch(r"[1-9][0-9]*", value):
            raise ValueError(f"Provide a positive numeric {name} ID or leave it blank.")
    return (
        select_run(repo, sha, PACKAGE, "checked-distributions", package_run),
        select_run(repo, sha, COMPARISON, "current-memory-comparison", comparison_run),
    )


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ["GITHUB_SHA"]
    inputs = {
        "package_run": os.getenv("PACKAGE_RUN", ""),
        "comparison_run": os.getenv("COMPARISON_RUN", ""),
    }
    try:
        selected = resolve(repo, sha, **inputs)
    except ValueError as exc:
        raise SystemExit(f"::error::{exc}") from exc

    base = f"{os.environ['GITHUB_SERVER_URL']}/{repo}/actions/runs"
    with (
        Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output,
        Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary,
    ):
        print(f"## Dry run inputs for `{sha}`\n", file=summary)
        for name, run_id in zip(inputs, selected, strict=True):
            source = "manual" if inputs[name].strip() else "automatic"
            print(f"{name}={run_id}", file=output)
            if run_id:
                print(f"- `{name}` [#{run_id}]({base}/{run_id}) ({source})", file=summary)
            else:
                print(f"- `{name}` needs a new workflow run.", file=summary)


if __name__ == "__main__":
    main()
