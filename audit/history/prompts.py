"""Replay the exact four-tool power set from the deleted prompt integration test."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import hashlib
import itertools
import json
import os
from pathlib import Path
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains.prompt_section import build_prompt_section

from .archive import record

ARCHIVE = "c3ed64f659411356e64abc80d62ffd4a62053122"
PATH = "tests/integration/test_openclaw_ts_oracle.py"
NAME = "test_real_openclaw_oracle_memory_prompt_section_matches_python"
PROBE = """
import { buildMemoryPromptSection } from "./extensions/memory-core/src/memory-tool-contract.ts";
import { readFileSync } from "node:fs";
const cases = JSON.parse(readFileSync(0, "utf8"));
const observations = cases.map(({ availableTools, citationsMode }) =>
  buildMemoryPromptSection({ availableTools: new Set(availableTools), citationsMode })
);
process.stdout.write(JSON.stringify(observations));
"""


def scenarios(source: bytes) -> list[dict]:
    function = next(
        n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == NAME
    )
    assignments = {s.targets[0].id: s.value for s in function.body if isinstance(s, ast.Assign)}
    tools = ast.literal_eval(assignments["tools"])
    modes = ast.literal_eval(assignments["scenarios"].generators[-1].iter)
    if len(set(tools)) != len(tools) or len(tools) != 4 or modes != ("on", "off"):
        raise ValueError("Unexpected historical prompt matrix")
    return [
        {"availableTools": list(subset), "citationsMode": mode}
        for size in range(len(tools) + 1)
        for subset in itertools.combinations(tools, size)
        for mode in modes
    ]


def replay(reference: Path, node: Path) -> dict:
    source = record(ARCHIVE, PATH)
    inputs = scenarios(source)
    target = _validate_reference(reference, node, PIN)
    if target["tree"] != PIN["tree"] or target["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    identity = check_sdk()
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(
            [node, "--import=tsx", "--input-type=module", "-e", PROBE],
            cwd=reference,
            input=json.dumps(inputs),
            stdout=subprocess.PIPE,
            text=True,
            check=True,
            timeout=120,
            env={"PATH": str(node.parent) + os.pathsep + os.defpath, "HOME": home, "TZ": "UTC"},
        )
    rows = {}
    for case, native in zip(inputs, json.loads(result.stdout), strict=True):
        tools = case["availableTools"]
        mode = case["citationsMode"]
        key = "+".join(tools or ["none"]) + "/" + mode
        sdk = build_prompt_section(set(tools), citations_mode=mode)
        rows[key] = {
            "input": case,
            "openclaw": native,
            "sdk": sdk,
            "status": "matched" if _same_json(native, sdk) else "mismatched",
        }
    if check_sdk() != identity or len(rows) != 32:
        raise ValueError("Inconsistent SDK identity or prompt matrix")
    return {
        "archive": ARCHIVE,
        "file": PATH,
        "test": NAME,
        "sourceSha256": hashlib.sha256(source).hexdigest(),
        "driverSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "target": target,
        "sdk": identity,
        "totals": dict(Counter(row["status"] for row in rows.values())),
        "observations": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    results = replay(args.reference.resolve(), args.node.resolve())
    args.output.write_text(json.dumps(results, indent=2, ensure_ascii=True) + "\n", "ascii")
    print(json.dumps(results["totals"]))
    return int(bool(results["totals"].get("mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
