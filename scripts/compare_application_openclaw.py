"""Compare isolated, hash-checked OpenClaw functions with the imported Python SDK."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import subprocess
from pathlib import Path

from memory_remains.index.hybrid import HybridResult, select_hybrid_search_results
from memory_remains.session_visibility import is_incognito_session_key

HYBRID = "extensions/memory-core/src/memory/hybrid.ts"
KEYS = "packages/session-url-contract/src/session-key.ts"
MAIN = (
    "ed7ea715356cdb3d6b82c3cf0f05fbb558b7ec61056275618cab638468889569",
    "cf746161ee04f4a7fad0e5b72a3603a31374e16bf99927067deece6170813ac4",
)
SOURCES = {
    "ba32dcf00fb71074f3e8bac94d14c1cb009430a0": (
        "5b590a00ee4ee8db1f8e48e159d4f55ed1e6b6d8cd90c0d2bf5df353d9a38cf4",
        "93a7de9b0e2fe08a2e56f589eee3eea21d3246d4b61e5e0ce623aea29d31242c",
    ),
    "a4ebea809efcf45f90271b2f81104c665d8d1482": MAIN,
    "6ef1e0488eaefbdeed1bdefb5e54bc558b3531b3": MAIN,
    "4f2593ab507e9d46fc1586079277ec3a838dd8a7": MAIN,
}
KEY_CASES = [
    "agent:main:dashboard:incognito-test",
    " Agent:Main:Subagent:Incognito-Test ",
    "agent:main:internal-session-effects:incognito-test",
    "dashboard:incognito-test",
    "agent:main:dashboard:incognito-",
    "agent:main:direct:ordinary",
]


def read_source(path: Path, expected: str) -> str:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected TypeScript source at {path}")
    return data.decode()


def run_typescript(node: str, root: Path, hashes: tuple[str, str], cases: list[dict]) -> dict:
    # These functions have no runtime dependencies outside the extracted spans.
    # Run their actual TypeScript without loading the gateway or package imports.
    hybrid = read_source(root / HYBRID, hashes[0])
    keys = read_source(root / KEYS, hashes[1])
    selector = hybrid[hybrid.index("function hybridResultRangeKey") :]
    expression = keys[keys.index("const INCOGNITO_SESSION_RE") :]
    key_test = keys[keys.index("export function isIncognitoSessionKey") :]
    source = "\n".join(
        [
            selector,
            expression[: expression.index(";") + 1],
            key_test[: key_test.index("\n}") + 2],
            f"const inputs = {json.dumps(cases)};",
            f"const keys = {json.dumps(KEY_CASES)};",
            "console.log(JSON.stringify({hits:inputs.map(selectHybridSearchResults),"
            "private:keys.map(isIncognitoSessionKey)}))",
        ]
    )
    result = subprocess.run(
        [node, "--input-type=module-typescript"], input=source, capture_output=True, text=True
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("--node", default="node")
    options = parser.parse_args()
    print("Python selector", inspect.getsourcefile(select_hybrid_search_results))

    def entry(name: str, score: float, vector: float) -> HybridResult:
        return HybridResult(
            path=name,
            start_line=1,
            end_line=1,
            score=score,
            vector_score=vector,
            text_score=0 if vector else score,
            snippet=name,
            source="memory",
            eligibility_score=score,
        )

    strong = entry("strong", 1, 1)
    weak = entry("weak", 0.6942261173910383, 0)
    inputs = [
        ([weak], [weak], [], 1),
        ([weak], [], [], 1),
        ([strong, weak], [weak], [strong], 2),
        ([strong, weak], [weak], [strong], 1),
    ]
    cases, legacy, strict = [], [], []
    for merged, keyword, vectors, limit in inputs:
        kwargs = dict(
            merged=merged,
            keyword=keyword,
            vector_candidates=vectors,
            min_score=1,
            max_results=limit,
        )
        cases.append(
            {
                "merged": [row.to_payload() for row in merged],
                "keyword": [row.to_payload() for row in keyword],
                "vectorCandidates": [row.to_payload() for row in vectors],
                "minScore": 1,
                "maxResults": limit,
            }
        )
        legacy.append([row.to_payload() for row in select_hybrid_search_results(**kwargs)])
        if "strict_min_score" in inspect.signature(select_hybrid_search_results).parameters:
            selected = select_hybrid_search_results(**kwargs, strict_min_score=True)
            strict.append([row.path for row in selected])
    expected = {"hits": legacy, "private": [is_incognito_session_key(key) for key in KEY_CASES]}
    for ref, hashes in SOURCES.items():
        actual = run_typescript(options.node, options.source_dir / ref[:7], hashes, cases)
        if actual != expected:
            raise AssertionError({"revision": ref, "python": expected, "typescript": actual})
        print(f"{ref}  4/4 selectors  6/6 key checks")
    if strict and strict != [[], [], ["strong"], ["strong"]]:
        raise AssertionError(strict)
    print("Legacy", [[row["path"] for row in case] for case in legacy])
    print("Strict", strict or "unavailable")
    print("Private keys", expected["private"])


if __name__ == "__main__":
    main()
