"""Replay bootstrap, memory_search and memory_get helper contracts from Git."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains.bootstrap import budget
from memory_remains.bootstrap.files import WorkspaceBootstrapFile
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_remains.tools import citations, common, memory_get, memory_search

from .archive import DEC, definitions
from .replay import transport

OPERATIONS = ("bootstrap-budget", "get-contract", "search-contract")


def bootstrap(x: dict) -> dict:
    files = [
        WorkspaceBootstrapFile(
            name=file.get("name"),
            path=file.get("path"),
            content=file.get("content"),
            missing=file["missing"],
            personal_user=file.get("personalUser", False),
        )
        for file in x["files"]
    ]
    if x.get("kind") == "stats":
        injected = [budget.ContextFile(**entry) for entry in x["injectedFiles"]]
        stats = budget.build_bootstrap_injection_stats(files, injected)
        return {"stats": [s.to_openclaw_report() for s in stats]}
    maximum = x.get("maxChars", budget.DEFAULT_BOOTSTRAP_MAX_CHARS)
    total = x.get("totalMaxChars", max(maximum, budget.DEFAULT_BOOTSTRAP_TOTAL_MAX_CHARS))
    injected = budget.build_bootstrap_context_files(files, max_chars=maximum, total_max_chars=total)
    stats = budget.build_bootstrap_injection_stats(files, injected.files)
    analysis = budget.analyze_bootstrap_budget(
        stats,
        bootstrap_max_chars=maximum,
        bootstrap_total_max_chars=total,
        near_limit_ratio=x.get("nearLimitRatio"),
    )
    previous = None
    transitions = []
    for step in x.get("warningSteps", [{}]):
        current = budget.build_bootstrap_prompt_warning(
            analysis,
            mode=step.get("mode", "always"),
            max_files=step.get("maxFiles"),
            previous_signature=previous.signature
            if previous and step.get("usePrevious")
            else step.get("previousSignature"),
            seen_signatures=previous.warning_signatures_seen
            if previous and step.get("useSeen")
            else step.get("seenSignatures"),
        )
        transitions.append(
            {
                "signature": current.signature,
                "warningShown": current.warning_shown,
                "lines": list(current.lines),
                "warningSignaturesSeen": list(current.warning_signatures_seen),
                "notice": budget.build_bootstrap_prompt_warning_notice(current.lines),
            }
        )
        previous = current
    return {
        "files": [
            {
                "path": f.path,
                "content": f.content,
                **({"personalUser": True} if f.personal_user else {}),
            }
            for f in injected.files
        ],
        "warnings": list(injected.warnings),
        "stats": [s.to_openclaw_report() for s in stats],
        "analysis": analysis.to_openclaw_report(),
        "warningTransitions": transitions,
    }


def keywords(options: dict) -> dict:
    def snake(name):
        return (
            "from_line" if name == "from" else re.sub("[A-Z]", lambda c: "_" + c[0].lower(), name)
        )

    return {snake(k): v for k, v in options.items()}


def observe(operation: str, x: dict, *, compat: bool = False) -> dict:
    if operation == "bootstrap-budget":
        return bootstrap(x)
    match x["kind"]:
        case "params":
            is_search = operation == "search-contract"
            key = "query" if is_search else "path"
            optional = ("maxResults", "minScore") if is_search else ("from", "lines")
            try:
                params = common.as_tool_params_record(x.get("params"))
                parsed = {key: common.read_string_param(params, key, required=True)}
                for name in optional:
                    reader = (
                        common.read_finite_number_param
                        if name == "minScore"
                        else common.read_positive_integer_param
                    )
                    value = reader(params, name)
                    if value is not None:
                        parsed[name] = value
                return {"params": parsed}
            except common.MemoryToolInputError as exc:
                return {"error": {"name": exc.name, "status": exc.status, "message": str(exc)}}
        case "presentation":
            mode = citations.resolve_memory_citations_mode(x.get("citationMode"))
            include = citations.should_include_citations(mode, x.get("sessionKey"))
            return {
                "citations": mode,
                "includeCitations": include,
                "results": citations.build_memory_search_presentation(x["results"], include),
            }
        case "unavailable":
            options = keywords(x["overrides"])
            if compat:
                options["runtime_identity"] = OPENCLAW_COMPAT_RUNTIME_IDENTITY
            return {
                "result": memory_search.build_memory_search_unavailable_result(
                    x.get("error"), **options
                )
            }
        case "read-result":
            return {"result": memory_get.build_memory_read_result(**keywords(x["options"]))}
        case "read-result-slice":
            return {
                "result": memory_get.build_memory_read_result_from_slice(**keywords(x["options"]))
            }
    raise ValueError("Unsupported archived input")


def diff(native: dict, sdk: dict) -> list[str]:
    return sorted(
        k
        for k in native.keys() | sdk.keys()
        if k not in native or k not in sdk or not _same_json(native[k], sdk[k])
    )


def replay(reference: Path, node: Path) -> tuple[dict, dict]:
    target = _validate_reference(reference, node, PIN)
    if target["tree"] != PIN["tree"] or target["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    identity = check_sdk()
    rows = [r for r in definitions() if r["operation"] in OPERATIONS]
    script = Path(__file__).with_suffix(".mjs")
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(
            [node, "--import=tsx", script],
            cwd=reference,
            env={"PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC", "HOME": home},
            input=json.dumps(rows),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
        )
    upstream = json.loads(result.stdout)
    if set(upstream) != {r["id"] for r in rows} or len(rows) != 175:
        raise ValueError("Incomplete contract observations")
    raw = {}
    observations = {}
    for row in rows:
        key = row["id"]
        operation = row["operation"]
        data = row["input"]
        native = upstream[key]
        sdk = observe(operation, data)
        values = {"input": data, "openclaw": native, "sdk": sdk}
        differences = diff(native, sdk)
        observation = {
            "operation": operation,
            "historicalPoints": row["covers"],
            "status": "mismatched" if differences else "matched",
            "differences": differences,
        }
        if data.get("kind") == "unavailable":
            values["sdkCompat"] = observe(operation, data, compat=True)
            observation["compatDifferences"] = diff(native, values["sdkCompat"])
        observation["sha256"] = {
            k: hashlib.sha256(
                json.dumps(
                    v, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
                ).encode("ascii")
            ).hexdigest()
            for k, v in values.items()
        }
        raw[key] = values
        if differences:
            observation["example"] = values
        observations[key] = observation
    if check_sdk() != identity or _validate_reference(reference, node, PIN) != target:
        raise ValueError("Source changed during contract measurement")
    return {
        "sdk": identity,
        "target": target,
        "archive": DEC,
        "python": platform.python_version(),
        "driverSha256": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (
                Path(__file__),
                script,
                script.with_name("archive.py"),
                script.with_name("replay.py"),
            )
        },
        "totals": dict(Counter(x["status"] for x in observations.values())),
        "observations": observations,
    }, raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--raw-output", type=Path)
    args = parser.parse_args()
    report, raw = replay(args.reference.resolve(), args.node.resolve())
    for destination, records in ((args.output, report), (args.raw_output, raw)):
        if destination:
            destination.write_text(
                json.dumps(
                    transport(records), ensure_ascii=True, allow_nan=False, separators=(",", ":")
                )
                + "\n",
                "ascii",
            )
    print(json.dumps(report["totals"]))
    return int(bool(report["totals"].get("mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
