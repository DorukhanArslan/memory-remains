"""Inspect a local OpenClaw revision without checking it out or changing the pin."""

import argparse
import hashlib
import json
import os
import sys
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
    parser.add_argument(
        "--verify", action="store_true", help="Run paired tests against the pinned checkout"
    )
    parser.add_argument(
        "--report-dir", type=Path, help="Save source status and paired test results"
    )
    args = parser.parse_args()
    if args.verify and args.revision != "HEAD":
        parser.error("--verify executes the checked out release and requires HEAD")
    report = compare_sources(args.checkout, args.revision)
    output = json.dumps(report, indent=2)
    print(output, flush=True)
    options = []
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / "active-sources.json").write_text(output + "\n")
        options.append(f"--junitxml={args.report_dir.resolve() / 'active-memory.xml'}")
    if any(value != "unchanged" for value in report["files"].values()):
        return 1
    if not args.verify:
        return 0
    if report["candidate"] != report["reference"]:
        print("The checkout must match the pinned commit for paired tests.", file=sys.stderr)
        return 1
    root = Path(__file__).resolve().parents[1]
    tests = sorted((root / "tests/unit").glob("test_active_*.py"))
    tests += sorted((root / "tests/integration").glob("test_active_*.py"))
    tests += [
        root / "tests/integration" / f"test_{name}.py"
        for name in (
            "memory_tool_contract_source",
            "optional_trigger_source",
            "host_tool_authority",
            "managed_active_memory",
            "memory_get_source",
            "session_visibility_source",
            "hybrid_ranking_source",
        )
    ]
    return subprocess.call(
        [sys.executable, "-m", "pytest", "-q", *options, *tests],
        cwd=root,
        env=dict(os.environ, OPENCLAW_ORACLE_REPO=str(args.checkout.resolve())),
    )


if __name__ == "__main__":
    raise SystemExit(main())
