"""Wait for the two exact Actions runs selected or started for a release dry run."""

import os
import re
import time

from scripts.resolve_release_runs import ACTIVE, COMPARISON, PACKAGE, get_run, matches


def wait_for_runs(repo: str, sha: str, package_run: str, comparison_run: str) -> None:
    pending = {PACKAGE: package_run, COMPARISON: comparison_run}
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in pending.values()):
        raise ValueError("Expected both package and comparison run IDs")

    deadline = time.monotonic() + 100 * 60  # The full comparison can take up to 90 minutes.
    while pending:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for {pending}")
        for workflow, run_id in list(pending.items()):
            run = get_run(repo, run_id)
            if str(run["id"]) != run_id or not matches(run, sha, workflow):
                raise ValueError(f"Run {run_id} does not match {workflow} on main at {sha}")
            if run["status"] in ACTIVE:
                continue
            if run["status"] != "completed" or run["conclusion"] != "success":
                raise ValueError(f"{workflow} run {run_id} ended with {run['conclusion']}")
            print(f"{workflow} run {run_id} succeeded", flush=True)
            del pending[workflow]
        if pending:
            time.sleep(30)


if __name__ == "__main__":
    try:
        wait_for_runs(
            os.environ["GITHUB_REPOSITORY"],
            os.environ["GITHUB_SHA"],
            os.environ["PACKAGE_RUN"],
            os.environ["COMPARISON_RUN"],
        )
    except (ValueError, TimeoutError) as exc:
        raise SystemExit(f"::error::{exc}") from exc
