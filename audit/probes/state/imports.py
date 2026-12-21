"""Compare the isolated source loader with full ESM imports under the release Node."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from audit import probes
from audit.sources import CACHE, PIN, verify
from equivalence.harness import _validate_reference

# The load hook adds the same two private exports as the isolated loader.
# Everything else, including transitive imports, goes through Node and tsx.
PREAMBLE = r"""
import fs from 'node:fs';
import { registerHooks } from 'node:module';
import { pathToFileURL } from 'node:url';
const root = process.cwd();
const base = pathToFileURL(root + '/');
const helpers = new Map([
  [new URL('extensions/memory-core/src/memory-tool-contract.ts', base).href, 'resolveMemorySourceContract'],
  [new URL('extensions/memory-core/src/standing-intents-tool.ts', base).href, 'parseExpiry'],
]);
registerHooks({
  load(url, context, nextLoad) {
    const result = nextLoad(url, context);
    if (!helpers.has(url)) return result;
    if (!result.source || result.format !== 'module') throw new Error('Unexpected module format');
    const source = Buffer.from(result.source).toString('utf8') + '\nexport { ' + helpers.get(url) + ' };\n';
    return {...result, source};
  },
});
const load = source => import(new URL(source, base));
"""


def digest(data: Any) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def requests() -> list[dict]:
    catalog, fixtures = probes.contracts(), probes.cases()
    if not catalog or catalog.keys() != fixtures.keys() or not all(fixtures.values()):
        raise ValueError("Incomplete probe catalog")
    result = []
    for key in sorted(catalog):
        source, symbol = catalog[key]["symbols"]["upstream"][0].split("#")
        for case, value in fixtures[key].items():
            result.append(
                dict(id=f"{key}/{case}", contract=key, input=value, source=source, symbol=symbol)
            )
    return result


def import_driver() -> str:
    source = (probes.HERE / "oracle.cjs").read_text()
    adapter = source[source.index("async function observe(") :]
    if adapter.count("const mod = load(source);") != 1:
        raise ValueError("Review the changed adapter before comparing loaders")
    return PREAMBLE + adapter.replace(
        "const mod = load(source);", "const mod = await load(source);"
    )


def compare(source: Path, raw: bool) -> dict:
    node_command = shutil.which("node")
    if not node_command:
        raise FileNotFoundError("Node is required")
    node = Path(node_command).resolve()
    reference = _validate_reference(source, node, PIN)
    verify(source, PIN)
    if reference["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Put the pinned release Node first on PATH")
    specs = requests()
    isolated = probes._oracle(source, specs)
    script = import_driver()
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        env = dict(
            HOME=tmp,
            TZ="UTC",
            LANG="en_GB.UTF-8",
            LC_ALL="en_GB.UTF-8",
            PATH=str(node.parent) + os.pathsep + os.defpath,
            OPENCLAW_STATE_DIR=str(Path(tmp) / "state"),
        )
        results = subprocess.check_output(
            [node, "--import=tsx", "--input-type=module", "-e", script],
            cwd=source,
            env=env,
            input=json.dumps(specs, allow_nan=False).encode(),
            timeout=180,
        )
    native = json.loads(results)
    if not isinstance(native, list):
        raise ValueError("Expected native results as an array")
    differences = []
    for spec, a, b in zip(specs, isolated, native, strict=True):
        for row in (a, b):
            if (
                not isinstance(row, dict)
                or row.get("id") != spec["id"]
                or set(row) != {"id", "value"}
            ):
                raise ValueError("Failed or incomplete observation for " + spec["id"])
        if not probes.equal(a, b):
            differences.append(dict(id=spec["id"], isolated=a["value"], native=b["value"]))
    verify(source, PIN)
    return {
        "reference": reference,
        "driverSha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "oracleSha256": hashlib.sha256((probes.HERE / "oracle.cjs").read_bytes()).hexdigest(),
        "adapterSha256": hashlib.sha256(script.encode()).hexdigest(),
        "requestsSha256": digest(specs),
        "isolatedSha256": digest(isolated),
        "nativeSha256": digest(native),
        "contracts": len(probes.contracts()),
        "cases": len(specs),
        "differences": differences,
        **({"isolated": isolated, "native": native} if raw else {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("--raw", action="store_true", help="Include both complete output arrays")
    args = parser.parse_args()
    try:
        result = compare(args.upstream.resolve(), args.raw)
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as error:
        print(f"Loader check failed ({type(error).__name__}) {str(error)[:200]}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(bool(result["differences"]))


if __name__ == "__main__":
    raise SystemExit(main())
