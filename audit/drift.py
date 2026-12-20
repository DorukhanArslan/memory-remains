"""Recheck moving upstream tips and identify post-freeze changes without executing them."""

from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .engine import stamp
from .impact import changes, closure, graph
from .inventory import _record, _typescript
from .sources import CACHE, REFS, REMOTE, cmd, git, read, resolve, write


def prefetch(repo: Path, revisions: list[str], paths: list[str]) -> None:
    """Batch the selected missing blobs to avoid a round trip for every changed file."""
    if not paths:
        return
    blobs = {
        line.split()[2]
        for rev in revisions
        for line in git(repo, "ls-tree", "-r", rev, "--", *paths).splitlines()
        if line.startswith(("100644 blob ", "100755 blob "))
    }
    info = subprocess.check_output(
        ["git", "cat-file", "--batch-check"],
        cwd=repo,
        input="".join(k + "\n" for k in sorted(blobs)),
        text=True,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
        timeout=120,
    )
    missing = [line.split()[0] for line in info.splitlines() if line.endswith(" missing")]
    for start in range(0, len(missing), 100):
        subprocess.run(
            [
                "git",
                "fetch",
                "--quiet",
                "--filter=blob:none",
                "--no-tags",
                "--no-write-fetch-head",
                "--stdin",
                "origin",
            ],
            input="".join(k + "\n" for k in missing[start : start + 100]),
            cwd=repo,
            check=True,
            text=True,
            timeout=300,
        )


def subset(repo: Path, revision: str, paths: list[str]) -> dict:
    """Read blobs from Git, skipping symlinks and all unrelated repository content."""
    with tempfile.TemporaryDirectory(dir=CACHE) as folder:
        source = Path(folder)
        tracked = git(repo, "ls-tree", "-r", revision, "--", *paths).splitlines()
        blobs = [
            row.split("\t", 1)
            for row in tracked
            if row.startswith(("100644 blob ", "100755 blob "))
        ]
        for header, name in blobs:
            if name not in paths or not (source / name).resolve().is_relative_to(source):
                raise ValueError("Invalid changed path")
            target = source / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(
                subprocess.check_output(
                    ["git", "cat-file", "blob", header.split()[2]], cwd=repo, timeout=120
                )
            )
        result = {"language": "typescript", "files": {}, "symbols": {}}
        files = [name for _, name in blobs]
        if files:
            for item in _typescript(source, files, files):
                _record(source, item, result)
        return result


def review(repo: Path, folder: Path) -> dict:
    report = read(folder / "report.json")
    refs = report["refs"]
    previous = refs["main"]["commit"]
    current = resolve("live-main")["commit"]
    stable = resolve("latest")
    sdk = cmd("git", "ls-remote", "--exit-code", "origin", "refs/heads/main").split()[0]
    pin = resolve(REFS["pinned"]["tag"])
    result = {
        "at": stamp(),
        "pinned": pin["commit"],
        "frozen": previous,
        "main": current,
        "stable": stable,
        "python": sdk,
        "pythonChanged": sdk != REFS["python"]["commit"],
        "stableChanged": stable["commit"] != refs["stable"]["commit"],
    }
    if previous == current:
        return result
    if git(repo, "remote", "get-url", "origin") != REMOTE:
        raise ValueError("Expected an OpenClaw history checkout")
    git(repo, "fetch", "--no-tags", "--filter=blob:none", "origin", current)
    git(repo, "merge-base", "--is-ancestor", previous, current)
    changed = git(repo, "diff", "--no-renames", "--name-only", previous, current).splitlines()
    history = git(
        repo, "log", "--reverse", "--format=%H %cI", previous + ".." + current
    ).splitlines()
    old = read(folder / "main.json.gz")
    paths = [
        f
        for f in changed
        if f.endswith((".ts", ".tsx", ".js", ".mjs", ".cjs"))
        and (f in old["files"] or f.startswith(("src/", "extensions/", "packages/")))
    ]
    prefetch(repo, [previous, current], paths)
    prior = subset(repo, previous, paths) if paths else {"files": {}, "symbols": {}}
    latest = subset(repo, current, paths) if paths else prior
    delta = changes(prior, latest)
    affected = closure(graph(old["files"])[1], set(changed))
    impacted = [
        r["id"]
        for r in read(folder / "mappings.json")
        if r["method"] != "inventory" and any(k.split("#")[0] in affected for k in r["upstream"])
    ]
    result.update(
        commits=history,
        files=changed,
        inspected=paths,
        changedSymbols=delta["symbols"],
        affectedEarlierPaths=len(affected),
        reviewMappings=impacted,
        unbound=[f for f in changed if f not in old["files"]],
        rerun=sorted(report["contracts"]),
        method="Changed-file AST and previous import closure. No candidate execution.",
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "history", type=Path, help="Filtered OpenClaw history containing the frozen main commit"
    )
    parser.add_argument("run", type=Path, help="Completed full audit directory")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = review(args.history, args.run)
    write(args.out, data)
    print(
        json.dumps({k: data[k] for k in ("at", "main", "python", "pythonChanged", "stableChanged")})
    )
