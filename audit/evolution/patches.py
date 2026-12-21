"""Inspect residual path-limited Git diffs, including duplicated release-line changes."""

import argparse
import hashlib
import json
import os
import subprocess
from collections import defaultdict
from pathlib import Path

from .trace import EXTRA, ROOTS
from .triage import DIRECTORY


def compare(repo: Path, fetch_missing: bool = False) -> dict:
    def git(*args, data=None):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", repo, *args],
            input=data,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C"},
            timeout=300,
        )

    history = json.loads((DIRECTORY / "history.json").read_text())["commits"]
    triage = json.loads((DIRECTORY / "triage.json").read_text())["commits"]
    revisions = {}
    blobs = set()
    for sha, review in triage.items():
        if review["changes"]:
            continue
        raw = git(
            "diff-tree",
            "--no-commit-id",
            "--no-renames",
            "--raw",
            "-r",
            "--no-abbrev",
            sha,
            "--",
            *ROOTS,
            *EXTRA,
        ).decode()
        files = {}
        for line in raw.splitlines():
            metadata, path = line.split("\t")
            _, _, old, current, status = metadata.split()
            files[path] = (old, current, status)
            blobs.update(oid for oid in [old, current] if oid.strip("0"))
        if not files or len(files) != history[sha]["file_count"]:
            raise ValueError(f"File count changed for {sha}")
        revisions[sha] = files

    # Keep each request below server limits on object IDs during a blobless fetch.
    request = ("\n".join(sorted(blobs)) + "\n").encode()
    info = git("cat-file", "--batch-check", data=request).decode().splitlines()
    missing = [record.split()[0] for record in info if record.endswith(" missing")]
    if missing and not fetch_missing:
        raise ValueError(f"{len(missing)} source blobs unavailable. Use --fetch-missing.")
    for offset in range(0, len(missing), 200):
        git(
            "fetch",
            "--no-tags",
            "--no-write-fetch-head",
            "--filter=blob:none",
            "--stdin",
            "origin",
            data=("\n".join(missing[offset : offset + 200]) + "\n").encode(),
        )
    if missing and b" missing\n" in git("cat-file", "--batch-check", data=request):
        raise ValueError("Requested Git objects are still missing after fetch")

    def changed_lines(diff):
        in_hunk = False
        for line in diff.split(b"\n"):
            if line.startswith(b"diff --git "):
                in_hunk = False
                yield line
            elif line.startswith(b"@@ "):
                in_hunk = True
            elif in_hunk and line.startswith((b"+", b"-", b"\\")):
                yield line

    groups = defaultdict(list)
    commits = {}
    pairs = []
    pair_keys = []
    for sha, files in revisions.items():
        diff = git(
            "show",
            "--format=",
            "--no-color",
            "--no-textconv",
            "--no-ext-diff",
            "--no-renames",
            "--full-index",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--diff-algorithm=myers",
            "--indent-heuristic",
            "-U3",
            sha,
            "--",
            *ROOTS,
            *EXTRA,
        )
        patch = git("patch-id", "--stable", data=diff).decode().split()[0]
        changed = list(changed_lines(diff))
        if sum(line.startswith(b"diff --git ") for line in changed) != len(files):
            raise ValueError(f"Unexpected path header in {sha}")
        fingerprint = hashlib.sha256(b"\n".join(changed)).hexdigest()
        groups[fingerprint].append(sha)
        category = triage[sha]["category"]
        commits[sha] = {
            "paths": sorted(files),
            "patch_id": patch,
            "edits_sha256": fingerprint,
            "additions": sum(line.startswith(b"+") for line in changed),
            "deletions": sum(line.startswith(b"-") for line in changed),
        }
        if "comment" in category:
            for path, (old, current, status) in files.items():
                if status != "M" or not path.endswith((".ts", ".mjs")):
                    raise ValueError(f"Unexpected comment cleanup target in {sha}")
                pairs.append(
                    {
                        "file": path,
                        "old": git("cat-file", "blob", old).decode(),
                        "current": git("cat-file", "blob", current).decode(),
                    }
                )
                pair_keys.append((sha, path))
            commits[sha]["different_emission"] = []
            commits[sha]["different_syntax"] = []
    compiled = subprocess.check_output(
        ["node", DIRECTORY / "emission.cjs"],
        input=json.dumps(pairs).encode(),
        timeout=300,
    )
    output = json.loads(compiled)
    for (sha, path), match in zip(pair_keys, output["matches"], strict=True):
        if match != "identical":
            commits[sha]["different_emission"].append(path)
        if match == "syntax":
            commits[sha]["different_syntax"].append(path)
    for sha, entry in commits.items():
        entry["same_edits"] = [k for k in groups[entry["edits_sha256"]] if k != sha]
        if entry["same_edits"]:
            (other,) = entry["same_edits"]
            if entry["patch_id"] == commits[other]["patch_id"]:
                result = "same path edits and Git patch ID"
            else:
                result = "same path edits, different Git patch ID"
        elif "different_syntax" in entry:
            if entry["different_syntax"]:
                result = "changed emitted JavaScript syntax"
            elif entry["different_emission"]:
                result = "changed JavaScript layout, same parsed syntax"
            else:
                result = "identical emitted JavaScript"
        else:
            if any(
                ".test" not in path and not path.endswith("/test-helpers.ts")
                for path in entry["paths"]
            ):
                raise ValueError(f"Unclassified production edit in {sha}")
            result = "test or fixture change"
        entry["assessment"] = result
    return {"typescript": output["compiler"], "compiled_pairs": len(pairs), "commits": commits}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path, help="OpenClaw repository used for trace.py")
    parser.add_argument(
        "--fetch-missing", action="store_true", help="Fetch missing blobs from origin"
    )
    args = parser.parse_args()
    print(json.dumps(compare(args.history, args.fetch_missing), indent=2, sort_keys=True))
