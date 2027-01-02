"""Inspect a local OpenClaw revision without checking it out or changing the pin."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

REFERENCE = Path(__file__).with_suffix(".json")


def observation_fingerprint(rows):
    encoded = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return {"rows": len(rows), "sha256": hashlib.sha256(encoded).hexdigest()}


def compare_sources(checkout: Path, revision: str) -> dict:
    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args])

    reference = json.loads(REFERENCE.read_bytes())
    commit = (
        git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    )
    tracked = reference["sourceSha256"] | reference.get("integrationSha256", {})
    plugin = "extensions/active-memory/"
    core = [path for path in tracked if not path.startswith(plugin)]
    paths = set(
        git("ls-tree", "-rz", "--name-only", commit, "--", plugin, *core).decode().split("\0")
    )
    files = {}
    for path, expected in tracked.items():
        if path not in paths:
            files[path] = "missing"
        else:
            digest = hashlib.sha256(git("show", f"{commit}:{path}")).hexdigest()
            files[path] = "unchanged" if digest == expected else "changed"
    for path in sorted(paths - tracked.keys()):
        if (
            path.startswith(plugin)
            and path.endswith(".ts")
            and not path.endswith((".test.ts", ".test-support.ts", ".spec.ts"))
            and not {"tests", "__tests__"}.intersection(Path(path).parts)
        ):
            files[path] = "added"
    return {"reference": reference["commit"], "candidate": commit, "files": files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("revision", nargs="?", default="HEAD")
    args = parser.parse_args()
    report = compare_sources(args.checkout, args.revision)
    print(json.dumps(report, indent=2))
    return int(any(value != "unchanged" for value in report["files"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
