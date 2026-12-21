"""Replay portable archived cases against the pinned source and SDK."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains.index.chunking import chunk_markdown
from memory_remains.index.fts import bm25_rank_to_score, build_fallback_fts_query, build_fts_query
from memory_remains.index.hybrid import (
    HybridKeywordResult,
    HybridVectorResult,
    merge_hybrid_results,
    select_hybrid_search_results,
)
from memory_remains.index.keyword_search import prepare_exact_path_matcher
from memory_remains.index.mmr import apply_mmr_to_hybrid_results, tokenize
from memory_remains.index.temporal_decay import (
    TemporalDecayConfig,
    apply_temporal_decay_to_hybrid_results,
)

from .archive import DEC, definitions


@dataclass(frozen=True)
class Hit:
    path: str
    score: float
    source: str
    snippet: str
    startLine: int = 1


def eligible(row: dict) -> bool:
    op, data = row["operation"], row["input"]
    if op == "mmr":
        return data["enabled"]
    if op == "markdown-chunking":
        return "kind" not in data
    if op == "exact-path-priority":
        return data["kind"] == "matcher"
    if op == "hybrid-scoring":
        # The retired selector fixtures omit the new eligibility scores.
        return data["kind"] in {"merge", "merge-select"}
    return op in {"fts-query", "tokenization", "bm25", "temporal-decay"}


def hybrid(data: dict, workspace: str | None) -> dict:
    def fields(row: dict) -> dict:
        return {re.sub("[A-Z]", lambda m: "_" + m[0].lower(), k): v for k, v in row.items()}

    vector = [HybridVectorResult(**fields(row)) for row in data["vector"]]
    keyword = [HybridKeywordResult(**fields(row)) for row in data["keyword"]]
    mmr, decay = data.get("mmr", {}), data.get("temporalDecay", {})
    merged = merge_hybrid_results(
        vector=vector,
        keyword=keyword,
        vector_weight=data["vectorWeight"],
        text_weight=data["textWeight"],
        mmr_enabled=mmr.get("enabled", False),
        mmr_lambda=mmr.get("lambda", 0.7),
        temporal_decay=TemporalDecayConfig(
            decay.get("enabled", False), decay.get("halfLifeDays", 30)
        ),
        workspace_dir=workspace,
        is_non_text_media_path=data["mediaPaths"].__contains__ if "mediaPaths" in data else None,
        now_ms=data.get("nowMs"),
        active_project_keys=data.get("activeProjectKeys"),
        memory_source_mtimes=data.get("memorySourceMtimes"),
        session_source_mtimes=data.get("sessionSourceMtimes"),
    )
    result = {"merged": [entry.to_payload() for entry in merged]}
    if data["kind"] == "merge-select":
        selected = select_hybrid_search_results(
            merged=merged,
            keyword=keyword,
            vector_candidates=vector,
            max_results=data["maxResults"],
            min_score=data["minScore"],
        )
        result["selected"] = [entry.to_payload() for entry in selected]
    return result


def sdk_observe(case: dict):
    op, data = case["operation"], case["input"]
    if op == "fts-query":
        return [build_fts_query(data["text"]), build_fallback_fts_query(data["text"])]
    if op == "tokenization":
        return sorted(tokenize(data["text"]))
    if op == "bm25":
        return bm25_rank_to_score(float(data["rank"]))
    if op == "mmr":
        result = apply_mmr_to_hybrid_results(
            [Hit(**entry) for entry in data["items"]], enabled=True, lambda_=data["lambda"]
        )
        return [asdict(hit) for hit in result]
    if op == "temporal-decay":
        hits = apply_temporal_decay_to_hybrid_results(
            [Hit(**entry) for entry in data["results"]],
            temporal_decay=TemporalDecayConfig(data["enabled"], data["halfLifeDays"]),
            session_source_mtimes=data.get("sessionSourceMtimes"),
            now_ms=data["nowMs"],
        )
        values = []
        for hit in hits:
            value = asdict(hit)
            del value["startLine"]  # Constructor default absent from these archived inputs.
            if math.isnan(hit.score):
                value["score"] = {"number": "NaN"}
            values.append(value)
        return values
    if op == "exact-path-priority":
        return list(map(prepare_exact_path_matcher(data["query"]), data["paths"]))
    if op == "markdown-chunking":
        text = data["content"] if "content" in data else "".join(map(chr, data["contentUnits"]))
        return [
            asdict(chunk)
            for chunk in chunk_markdown(
                data["path"],
                text,
                target_tokens=data["tokens"],
                overlap_tokens=data["overlap"],
                per_entry=data.get("perEntry", False),
            )
        ]
    if op == "hybrid-scoring":
        return hybrid(data, case.get("workspaceDir"))
    raise ValueError(op)


def contract(op: str, raw, *, sdk: bool):
    if op == "tokenization":
        return sorted(raw)
    if op == "markdown-chunking":
        fields = (
            ("start_line", "end_line", "entry_start_line", "entry_end_line", "text")
            if sdk
            else ("startLine", "endLine", "entryStartLine", "entryEndLine", "text")
        )
        return [[row.get(key) for key in fields] for row in raw]
    return raw


def prepare_workspace(root: Path, row: dict) -> None:
    for file in row["input"].get("workspaceFiles", []):
        target = root / file["path"]
        if not target.resolve().is_relative_to(root):
            raise ValueError("Fixture path outside temporary workspace")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file.get("text", ""), encoding="utf-8")
        timestamp = file["mtimeMs"] / 1000
        os.utime(target, (timestamp, timestamp))
        row["workspaceDir"] = str(root)


def replay(reference: Path, node: Path) -> dict:
    upstream = _validate_reference(reference, node, PIN)
    if upstream["tree"] != PIN["tree"] or upstream["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    sdk = check_sdk()
    rows = [row for row in definitions() if eligible(row)]
    script = Path(__file__).with_suffix(".mjs")
    with tempfile.TemporaryDirectory(prefix="replay-") as tmp:
        for index, row in enumerate(rows):
            prepare_workspace(Path(tmp).resolve() / str(index), row)
        env = {
            "PATH": str(node.parent) + os.pathsep + os.defpath,
            "HOME": tmp,
            "TZ": "UTC",
            "LANG": "en_US.UTF-8",
        }
        result = subprocess.run(
            [node, "--import=tsx", script],
            input=json.dumps(rows),
            text=True,
            stdout=subprocess.PIPE,
            cwd=reference,
            env=env,
            check=True,
            timeout=180,
        )
        native = json.loads(result.stdout)
        if set(native) != {r["id"] for r in rows} or not rows:
            raise ValueError("Incomplete upstream observations")
        outcomes = []
        for case in rows:
            upstream_value = native[case["id"]]
            sdk_value = sdk_observe(case)
            op = case["operation"]
            passed = _same_json(
                contract(op, upstream_value, sdk=False), contract(op, sdk_value, sdk=True)
            )
            outcomes.append(
                {
                    "id": case["id"],
                    "operation": op,
                    "historicalPoints": case.get("covers", []),
                    "input": case["input"],
                    "openclaw": upstream_value,
                    "sdk": sdk_value,
                    "status": "matched" if passed else "mismatched",
                }
            )
    if _validate_reference(reference, node, PIN) != upstream or check_sdk() != sdk:
        raise ValueError("Source changed during replay")
    return {
        "inputArchive": DEC,
        "target": upstream,
        "sdk": sdk,
        "python": platform.python_version(),
        "runtime": {"timezone": "UTC", "locale": "en_US.UTF-8"},
        "driverSha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [script, Path(__file__), script.with_name("archive.py")]
        },
        "totals": dict(Counter(r["status"] for r in outcomes)),
        "observations": outcomes,
    }


def transport(value):
    """Tag malformed strings by code point for strict JSON readers."""
    if isinstance(value, str) and re.search("[\ud800-\udfff]", value):
        return {"codePoints": list(map(ord, value))}
    if isinstance(value, list):
        return [transport(entry) for entry in value]
    if isinstance(value, dict):
        return {key: transport(entry) for key, entry in value.items()}
    return value


def ascii_evidence(data: dict) -> str:
    """Escape every UTF-16 unit of mixed-script fixtures, including their ASCII portions."""
    encoded = json.dumps(transport(data), ensure_ascii=True, allow_nan=False, separators=(",", ":"))

    def encode_string(match: re.Match) -> str:
        token = match[0]
        if r"\u" not in token:
            return token
        value = json.loads(token)
        units = value.encode("utf-16-be", errors="surrogatepass").hex()
        return '"' + "".join(r"\u" + units[i : i + 4] for i in range(0, len(units), 4)) + '"'

    return re.sub(r'"(?:[^"\\]|\\.)*"', encode_string, encoded) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "node", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    data = replay(args.reference.resolve(), args.node.resolve())
    args.output.write_text(ascii_evidence(data), "ascii")
    print(json.dumps(data["totals"]))
    return int(bool(data["totals"].get("mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
