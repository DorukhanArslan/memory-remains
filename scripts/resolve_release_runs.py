"""Select missing run IDs for a release rehearsal. Staging verifies both IDs again."""

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from scripts.release_assets import passing_comparison


def runs(repo: str, sha: str, workflow: str) -> list[dict]:
    endpoint = f"repos/{repo}/actions/workflows/{workflow}/runs"
    # One JSON object per line keeps paginated responses separate.
    output = subprocess.check_output(
        [
            "gh",
            "api",
            f"{endpoint}?branch=main&head_sha={sha}&status=success&per_page=100",
            "--paginate",
            "--jq",
            ".workflow_runs[] | @json",
        ],
        text=True,
    )
    return [json.loads(line) for line in output.splitlines() if line]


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


def latest(repo: str, sha: str, workflow: str, artifact: str) -> str:
    package = workflow == "offline.yml"
    candidates = runs(repo, sha, workflow)
    for run in sorted(candidates, key=lambda r: (r["created_at"], r["id"]), reverse=True):
        if (
            run["head_sha"] != sha
            or run["head_branch"] != "main"
            or run["path"] != f".github/workflows/{workflow}"
            or run["status"] != "completed"
            or run["conclusion"] != "success"
            or not (run["event"] == "workflow_dispatch" or (package and run["event"] == "push"))
        ):
            continue
        run_id = run["id"]
        if not available(repo, run_id, artifact):
            continue
        if package or full_comparison(repo, run_id, sha):
            return str(run_id)

    action = (
        "Offline package checks" if package else "Current OpenClaw memory comparison with full=true"
    )
    raise ValueError(f"No usable {artifact} for {sha}. Run {action} on main and retry.")


def resolve(repo: str, sha: str, package_run: str, comparison_run: str) -> tuple[str, str]:
    package_run, comparison_run = package_run.strip(), comparison_run.strip()
    for name, value in [("package_run", package_run), ("comparison_run", comparison_run)]:
        if value and not re.fullmatch(r"[1-9][0-9]*", value):
            raise ValueError(f"Provide a positive numeric {name} ID or leave it blank.")
    return (
        package_run or latest(repo, sha, "offline.yml", "checked-distributions"),
        comparison_run
        or latest(repo, sha, "equivalence-december.yml", "current-memory-comparison"),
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
            print(f"- `{name}` [#{run_id}]({base}/{run_id}) ({source})", file=summary)


if __name__ == "__main__":
    main()
