"""Paired observations against an explicit OpenClaw source checkout."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from .catalog import contracts
from .fixtures import cases
from .python_side import observe

__all__ = ["contracts", "run"]
HERE = Path(__file__).resolve().parent
GATES = (
    "enabled",
    "limit",
    "minScore",
    "minRecallCount",
    "minUniqueQueries",
    "maxAgeDays",
    "recencyHalfLifeDays",
    "maxPromotedSnippetTokens",
    "maxPriorEntryLossFraction",
)


def project(contract: str, raw: Any, side: str) -> Any:
    """Narrow only contracts whose declared representation differs across runtimes."""
    if contract == "embedding-order" and side == "python" and "error" in raw:
        # The reference reader takes a caller label. The SDK adapter always
        # supplies its own. Require that exact label and retain the raw pair.
        label = "openai embeddings failed: "
        if not raw["message"].startswith(label):
            raise ValueError("Unexpected SDK embedding error context")
        return {**raw, "message": "fixture: " + raw["message"][len(label):]}
    if contract == "chunks":
        return [
            {
                "startLine": row["startLine"],
                "endLine": row["endLine"],
                "text": row["text"],
                "entryStartLine": row.get("entryStartLine"),
                "entryEndLine": row.get("entryEndLine"),
            }
            for row in raw
        ]
    if contract == "dream-policy":
        return {key: raw[key] for key in GATES}
    if (
        contract == "flush-plan"
        and side == "python"
        and raw is not None
        and raw.get("model") is None
    ):
        return {key: value for key, value in raw.items() if key != "model"}
    return raw


def equal(left: Any, right: Any) -> bool:
    """JSON equality with strict booleans, order-sensitive arrays and no score tolerance."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
    return left == right


def _oracle(root: Path, rows: list[dict]) -> list[dict]:
    node = shutil.which("node")
    if not node or not root.is_dir() or not (HERE.parent / "node_modules/typescript").is_dir():
        raise FileNotFoundError(
            "Node, audit TypeScript dependency or upstream checkout unavailable"
        )
    # Exclude provider keys, NODE_OPTIONS and unrelated host state. The reference
    # still needs to be trusted. Node permissions are not a security sandbox.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    env.update(TZ="UTC", LANG="en_GB.UTF-8", LC_ALL="en_GB.UTF-8")
    result = subprocess.run(
        [
            node,
            "--permission",
            f"--allow-fs-read={HERE.parent}",
            f"--allow-fs-read={root}",
            str(HERE / "oracle.cjs"),
            str(root),
        ],
        input=json.dumps(rows, allow_nan=False),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=90,
        env=env,
        cwd=HERE,
    )
    if result.returncode:
        diagnostic = result.stderr.replace(str(root), "<upstream>").replace(
            str(HERE.parent), "<audit>"
        )
        raise RuntimeError(f"Node exited {result.returncode} {diagnostic[:400]}")
    outputs = json.loads(result.stdout)
    if (
        not isinstance(outputs, list)
        or len(outputs) != len(rows)
        or any(
            not isinstance(row, dict)
            or row.get("id") != spec["id"]
            or set(row) not in ({"id", "value"}, {"id", "error"})
            or ("error" in row and (not isinstance(row["error"], str) or not row["error"]))
            for row, spec in zip(outputs, rows)
        )
    ):
        raise ValueError("Incomplete or misordered oracle results")
    return outputs


def run(
    upstream: Path, selected: Iterable[str] | None = None, *, openclaw_compat: bool = False
) -> list[dict[str, Any]]:
    """Run a full or named subset. Errors remain visible for each scheduled input."""
    catalog, fixtures = contracts(), cases()
    wanted = set(catalog if selected is None else selected)
    if wanted - catalog.keys():
        raise ValueError(f"Unknown contracts {sorted(wanted - catalog.keys())}")
    if catalog.keys() != fixtures.keys() or not all(fixtures.values()):
        raise ValueError("Contract and fixture catalog disagree")
    inputs = []
    for key in sorted(wanted):
        path, symbol = catalog[key]["symbols"]["upstream"][0].split("#")
        if key == "artifact-path" and not (upstream / path).exists():
            path = "src/memory/memory-artifact-path.ts"
        for case, value in fixtures[key].items():
            inputs.append(
                {
                    "id": f"{key}/{case}",
                    "contract": key,
                    "input": value,
                    "source": path,
                    "symbol": symbol,
                }
            )
    if not inputs:
        return []
    try:
        results = _oracle(upstream.resolve(), inputs)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
        state = "UNAVAILABLE" if isinstance(exc, FileNotFoundError) else "ERROR"
        results = [{"error": str(exc), "state": state} for _ in inputs]

    observations = []
    for spec, outcome in zip(inputs, results, strict=True):
        key = spec["contract"]
        row = {
            "id": spec["id"],
            "contract": key,
            "input": spec["input"],
            "upstream": None,
            "python": None,
            "status": "UNAVAILABLE" if outcome.get("state") == "UNAVAILABLE" else "ERROR",
            "error": outcome.get("error"),
        }
        options = {}
        if openclaw_compat and key in ("search-unavailable", "intent-expiry"):
            from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

            options["runtime_identity"] = OPENCLAW_COMPAT_RUNTIME_IDENTITY
            row["runtimeIdentity"] = "OPENCLAW_COMPAT_RUNTIME_IDENTITY"
        if "error" not in outcome:
            try:
                target = catalog[key]["symbols"]["python"][0]
                raw = {
                    "upstream": outcome["value"],
                    "python": observe(key, target, deepcopy(spec["input"]), **options),
                }
                json.dumps(raw, allow_nan=False)
                for side, value in raw.items():
                    row[side] = project(key, value, side)
                if key in ("chunks", "dream-policy", "flush-plan"):
                    row["raw"] = raw
                row["status"] = "MATCH" if equal(row["upstream"], row["python"]) else "MISMATCH"
            except Exception as exc:
                row["error"] = f"Python adapter {type(exc).__name__} {exc}"
                row["upstream"] = outcome["value"]
        observations.append(row)
    return observations
