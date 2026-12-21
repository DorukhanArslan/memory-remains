"""Offline parity checks, read-only upstream discovery and evidence replay."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import guards, model, probes
from .engine import run_audit, verify_output
from .sources import HERE, PIN, IdentityError, checkout, package, read, resolve


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "discover", help="resolve official latest and live-main without editing locks"
    )
    commands.add_parser("check", help="validate review records and the accepted probe catalog")
    verify = commands.add_parser(
        "verify", help="verify archived evidence, dispositions and JSON comparisons"
    )
    verify.add_argument("folder", type=Path)
    acquire = commands.add_parser(
        "fetch", help="obtain and verify a source checkout and release package"
    )
    acquire.add_argument("--target", default="pinned")
    for command in ("compare", "incremental", "full", "diff", "upgrade", "monitor"):
        sub = commands.add_parser(
            command,
            help={
                "compare": "inventory, map, execute and report the locked comparison",
                "incremental": "compare with prior evidence and schedule reevaluation",
                "full": "compare, verify packages, inspect stable and main and run candidate probes",
                "diff": "inspect one target against the reference",
                "upgrade": "diff one target, verify release and run its probes separately",
                "monitor": "discover latest and main and compute static impact only on remote sources",
            }[command],
        )
        sub.add_argument(
            "--reference", "--from", default="pinned", help="pinned, stable, main or a version tag"
        )
        sub.add_argument("--upstream", type=Path, help="existing checkout matching the reference")
        sub.add_argument("--out", type=Path, help="new artifact directory")
        sub.add_argument("--previous", type=Path, required=command == "incremental")
        sub.add_argument("--archive", type=Path, help="verify existing npm archive")
        sub.add_argument("--fresh", action="store_true", help="force fresh observations")
        sub.add_argument(
            "--gate", action="store_true", help="allow review-only warnings for an ordinary PR"
        )
        if command == "compare":
            sub.add_argument(
                "--pr-base", help="also run the pinned probes against the CI merge's first parent"
            )
            sub.add_argument(
                "--pr-head", help="check the event head and allow an ancestor as the event base"
            )
        if command in ("full", "monitor"):
            sub.add_argument("--stable", type=Path)
            sub.add_argument("--main", type=Path)
        if command in ("diff", "upgrade"):
            sub.add_argument("--target", "--to", required=True)
            sub.add_argument("--candidate", type=Path)
    return cli


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    code = 0
    try:
        if args.command == "discover":
            result = {
                "pinned": resolve(PIN["tag"]),
                "latest": resolve("latest"),
                "main": resolve("live-main"),
            }
        elif args.command == "fetch":
            path, ref = checkout(resolve(args.target))
            result = {
                "path": str(path),
                "ref": ref,
                "package": None if ref["tag"] == "main" else package(ref),
            }
        elif args.command == "verify":
            report = verify_output(args.folder)
            model.validate_mappings(
                read(args.folder / "mappings.json"),
                read(args.folder / "upstream.json.gz"),
                read(args.folder / "python.json.gz"),
            )
            from .versions import compare_cases

            frozen = read(args.folder / "inputs.json")
            known = read(args.folder / "open.json")
            primary = read(args.folder / "observations.json")
            groups = {"upstream": primary}
            for name, expected in {
                "upstream": report["classification"],
                **report["candidateResults"],
            }.items():
                if name != "upstream":
                    groups[name] = read(args.folder / (name + "-observations.json"))
                data = groups[name]
                model.validate_observations(
                    frozen, data, report["refs"][name]["commit"] == frozen["acceptedPinCommit"]
                )
                observed = model.classify(data, report["contracts"], known)
                base = set(frozen["cases"]) if name == "upstream" else {r["id"] for r in primary}
                observed["missingCases"] = sorted(base - observed["cases"].keys())
                if observed != expected:
                    raise ValueError(f"Observation classification changed for {name}")
            safety = read(args.folder / "safety.json")
            guards.validate(safety)
            if "pullRequest" in report:
                from .pr_gate import comparison, verify_decision

                if report["refs"]["upstream"]["commit"] != PIN["commit"]:
                    raise ValueError("PR replay requires the accepted pin")
                observed = comparison(
                    read(args.folder / "base-replay.json"), primary,
                    safety, frozen, report["contracts"], known,
                )
                verify_decision(
                    report, observed, safety, read(args.folder / "product-changes.json")
                )
            for name, expected in report["versionCases"].items():
                left, right = name.split("-")
                if (
                    compare_cases(groups["upstream" if left == "pin" else left], groups[right])
                    != expected
                ):
                    raise ValueError(f"Version classification changed for {name}")
            result = {"integrity": "valid", "id": report["id"], "originalResult": report["result"]}
        elif args.command == "check":
            guards.controls()
            rows = model.reviews()
            model.validate_reviews(rows)
            model.validate_deviations(read(HERE / "deviations.json"), rows, probes.contracts())
            count = model.validate_cases(
                read(HERE / "baseline/inputs.json"),
                probes.cases(),
                read(HERE / "baseline/open.json"),
            )
            from .scope import topics

            result = {
                "schema": "valid",
                "findings": len(rows),
                "cases": count,
                "topics": len(topics(rows, probes.contracts())),
            }
        else:
            result, code = run_audit(args)
    except (IdentityError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        result = {
            "error": str(exc),
            "result": "INVALID_IDENTITY" if isinstance(exc, IdentityError) else "INVALID_EVIDENCE",
        }
        code = 2
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        result, code = {"error": str(exc), "result": "DEPENDENCY_UNAVAILABLE"}, 4
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        result, code = {"error": str(exc), "result": "INFRASTRUCTURE_FAILURE"}, 3
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
