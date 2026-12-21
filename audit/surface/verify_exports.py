"""Check a generated index against a trusted Python SDK in the active environment."""

from __future__ import annotations

import argparse
from collections import defaultdict
from importlib import import_module
import json
from pathlib import Path


def verify(index):
    if index["issues"]:
        raise ValueError("Resolve extraction issues before checking runtime imports")
    expected = defaultdict(set)
    for key, row in index["endpoints"].items():
        for route in row["routes"]:
            if route["kind"] not in ("root", "package", "module"):
                continue
            imported, _, alias = route["name"].rpartition(".")
            file, name = key.split("#", 1)
            defined = file.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
            for module_name in (imported, defined):
                if module_name.split(".")[0] != "memory_remains":
                    raise ValueError("Expected a canonical SDK module")
            expected[imported].add(alias)
            if getattr(import_module(imported), alias) is not getattr(import_module(defined), name):
                raise ValueError("Export identity differs for " + route["name"])
    for owner, names in expected.items():
        actual = import_module(owner).__all__
        if set(actual) != names or len(actual) != len(names):
            raise ValueError("Runtime exports differ in " + owner)
    if import_module("memory_core") is not import_module("memory_remains"):
        raise ValueError("Compatibility namespace has a separate SDK instance")
    return {
        "modules": len(expected),
        "exports": sum(map(len, expected.values())),
        "samePackage": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(json.loads(args.index.read_bytes())), sort_keys=True))
