"""Explain which changing commits still require an individual semantic review."""

import json
from collections import Counter, defaultdict
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent
# All changed lines under ROOTS and EXTRA in these two patches were inspected
# with git show --no-renames -U0. The wider repository changes are out of scope.
COMMENT_EDITS = {
    "1d823ecb640480569c085fbe4706d194f4bd2001",
    "2ff32dbd6c1eacebdf93a6fc3c4921d6dc4e15ee",
}


def classify(history: dict, changes: list[dict]) -> dict:
    reviews = defaultdict(list)
    for change in changes:
        for commit in change["changes"]:
            reviews[commit["sha"]].append(change["id"])
    commits = history["commits"]
    pinned_prs = {
        item["pr"]
        for item in commits.values()
        if item["pr"] is not None and "pinned" in item["reachable_from"]
    }
    by_commit = {}
    for sha, item in commits.items():
        if sha in reviews:
            category = "linked to a change assessment"
        elif item["file_count"] > 0 and item["test_ts_count"] == item["file_count"]:
            category = "test files only within the scanned paths"
        elif item["file_count"] and (
            item["test_ts_count"] + item["test_support_count"] == item["file_count"]
        ):
            category = "tests and test support within the scanned paths"
        elif item["pr"] in pinned_prs:
            category = "pin-side PR reference, check patch equivalence"
        elif sha in COMMENT_EDITS:
            category = "lint and documentation comments inspected in the scanned paths"
        elif "source comments" in item["subject"]:
            category = "comment refactor by subject, semantic effect unverified"
        else:
            category = "unverified behavioral change"
        by_commit[sha] = {"category": category, "changes": reviews[sha]}
    totals = Counter(item["category"] for item in by_commit.values())
    return {"counts": totals, "commits": by_commit}


if __name__ == "__main__":
    history = json.loads((DIRECTORY / "history.json").read_text())
    changes = json.loads((DIRECTORY / "changes.json").read_text())
    print(json.dumps(classify(history, changes), sort_keys=True, indent=2))
