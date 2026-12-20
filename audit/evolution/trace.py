"""Rebuild the historical reachability and release evidence for this frozen comparison."""

import argparse
import json
import re
import subprocess
from collections import Counter
from itertools import combinations
from pathlib import Path

from .frozen import REVISIONS

ROOTS = (
    "extensions/memory-core/src",
    "extensions/memory-core/index.ts",
    "extensions/memory-core/openclaw.plugin.json",
    "src/memory",
    "src/memory-host-sdk",
    "packages/memory-host-sdk",
)
EXTRA = (
    "src/auto-reply/reply/agent-runner-memory*.ts",
    "src/auto-reply/reply/memory-flush*.ts",
    "src/agents/embedded-agent-runner/run/memory*.ts",
    "src/hooks/bundled/session-memory",
    "src/agents/memory-search.ts",
)
TAGS = [
    *(f"v2026.12.{n}" for n in range(4, 17)),
    "v2026.12.6-1",
    "v2026.12.18-beta.1",
    "v2026.12.18-beta.2",
]


def trace(directory: Path) -> dict:
    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", directory, *args], text=True, timeout=240
        ).strip()

    shallow = Path(git("rev-parse", "--path-format=absolute", "--git-path", "shallow"))
    boundaries = set(shallow.read_text().splitlines()) if shallow.exists() else set()
    tags = {}
    for tag in [*TAGS, "head"]:
        ref = "refs/tags/" + tag if tag != "head" else REVISIONS["head"]
        sha = git("rev-parse", ref + "^{commit}")
        index = git("show", sha + ":extensions/memory-core/index.ts")
        tags[tag] = {
            "commit": sha,
            "entrypoint": git("rev-parse", sha + ":extensions/memory-core/index.ts"),
            "registers_dreaming": "registerShortTermPromotionDreaming(api)" in index,
            "dreaming_file": bool(git("ls-tree", sha, "extensions/memory-core/src/dreaming.ts")),
        }
    for key, tag in (("pinned", "v2026.12.4"), ("stable", "v2026.12.16")):
        if tags[tag]["commit"] != REVISIONS[key]:
            raise ValueError(f"Unexpected tag resolution for {tag}")

    pairs = {}
    commits = {}
    for (old, start), (new, end) in combinations(REVISIONS.items(), 2):
        label = f"{old}..{new}"
        delta = git("diff", "--no-renames", "--name-status", start, end, "--", *ROOTS)
        counts = Counter(line.split("\t")[0] for line in delta.splitlines())
        tests = Counter(
            line.split("\t")[0] for line in delta.splitlines() if line.endswith(".test.ts")
        )
        pairs[label] = {
            "merge_base": git("merge-base", start, end),
            "raw_file_delta": dict(counts),
            "test_ts_subset": dict(tests),
            "file_totals": {
                side: len(git("ls-tree", "-r", "--name-only", sha, "--", *ROOTS).splitlines())
                for side, sha in ((old, start), (new, end))
            },
        }
        if boundaries.intersection(git("rev-list", start + "..." + end).splitlines()):
            raise ValueError("Unexpected graph boundary")
        for left, right in ((start, end), (end, start)):
            region = label if left == start else f"{new}..{old}"
            lines = git(
                "log", "--format=%H%x09%cI%x09%s", left + ".." + right, "--", *ROOTS, *EXTRA
            )
            for line in lines.splitlines():
                sha, date, subject = line.split("\t", 2)
                match = re.search(r"\(#(\d+)\)", subject)
                commits.setdefault(
                    sha,
                    {
                        "subject": subject,
                        "pr": int(match[1]) if match else None,
                        "committed": date,
                        "reachable_only_on_right": [],
                    },
                )["reachable_only_on_right"].append(region)
    for sha, metadata in commits.items():
        paths = git(
            "diff-tree",
            "-r",
            "--name-only",
            "--no-renames",
            "--no-commit-id",
            sha,
            "--",
            *ROOTS,
            *EXTRA,
        ).splitlines()
        metadata["file_count"] = len(paths)
        metadata["test_ts_count"] = sum(path.endswith(".test.ts") for path in paths)
        metadata["test_support_count"] = sum(
            path.endswith((".test-support.ts", ".test-harness.ts", "/test-helpers.ts"))
            for path in paths
        )
        # Every object here occurs in A..B for some pair. For each such pair
        # B can reach the commit and A cannot. Check that all refs are classified.
        regions = [region.split("..") for region in metadata["reachable_only_on_right"]]
        included = {right for _, right in regions}
        excluded = {left for left, _ in regions}
        if included.intersection(excluded) or included | excluded != set(REVISIONS):
            raise ValueError(f"Ambiguous reachability for {sha}")
        metadata["reachable_from"] = sorted(included)
    return {
        "roots": ROOTS,
        "history_also_includes": EXTRA,
        "tags": tags,
        "pairs": pairs,
        "commits": commits,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "history", type=Path, help="OpenClaw repository with December tags and common ancestry"
    )
    print(json.dumps(trace(parser.parse_args().history), indent=2, sort_keys=True))
