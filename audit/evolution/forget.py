"""Check selective deletion after an unheaded Session ID line, with a real Python apply."""

import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger

from .frozen import PYTHON, REVISIONS, verify_product

BOUNDARIES = {
    "paragraph": "\n",
    "spaces": "  \n",
    "rule": "---\n",
    "bullet": "- ",
    "numbered": "1. ",
    "heading-control": "## Other\n",
    "session-control": "Session ID: other\n",
}


def execute(content: str) -> dict:
    """Use an isolated, new workspace with no caller data or historical evidence."""
    with TemporaryDirectory() as base:
        root = Path(base)
        target = root / "MEMORY.md"
        target.write_bytes(content.encode())
        result = {}
        for phase in ("preview", "apply", "repeat"):
            report = forget_memory_entries(
                config=MemoryConfig(root),
                agent_id="main",
                origins=MemoryEntryOriginLedger(lambda _: root / "ledger.sqlite"),
                session_ids=["target"],
                dry_run=phase == "preview",
                now_ms=1760000000000,
            )
            result[phase] = {"file": target.read_bytes().decode(), "report": asdict(report)}
        return result


def replay(roots: list[str]) -> dict:
    verify_product()
    cases = []
    for label, separator in BOUNDARIES.items():
        for ending in ("\n", "\r\n"):
            suffix = (separator + "Keep this note.\n").replace("\n", ending)
            content = ending.join(["Session ID: target", "Remove this note.", suffix])
            cases.append({"case": label, "ending": ending, "content": content, "retained": suffix})
    for (label, sha), root in zip(REVISIONS.items(), roots, strict=True):
        output = subprocess.check_output(
            ["node", Path(__file__).with_suffix(".cjs"), root, sha, label],
            input=json.dumps(cases),
            text=True,
            timeout=45,
        )
        for case, item in zip(cases, json.loads(output), strict=True):
            case[label] = item
    for case in cases:
        observations = execute(case["content"])
        case["python"] = observations
        case["preserves_suffix"] = {
            **{label: case[label]["content"] == case["retained"] for label in REVISIONS},
            "python": observations["apply"]["file"] == case["retained"],
        }
    return {"openclaw": REVISIONS, "python": PYTHON, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs=3, metavar="ROOT", help="Pinned, stable, main Git checkouts")
    parser.add_argument(
        "--check", action="store_true", help="Exit 1 on Python evidence of data loss"
    )
    args = parser.parse_args()
    results = replay(args.roots)
    print(json.dumps(results, indent=2))
    if args.check and not all(case["preserves_suffix"]["python"] for case in results["cases"]):
        raise SystemExit(1)
