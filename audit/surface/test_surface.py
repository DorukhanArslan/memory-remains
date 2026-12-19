"""Small source fixtures for static export resolution and review invalidation."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from audit.surface import __main__ as surface


class SurfaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pkg = self.root / "memory_remains"
        self.pkg.mkdir()
        self.sources = {
            "__init__.py": "from .other import Handle as Client\n__all__=['Client']\n",
            "other.py": "raise RuntimeError('must not import')\n__all__=['Handle']\nclass Handle:\n    def lookup(self): pass\n",
        }
        self.inventory = {"language": "python", "files": {}, "symbols": {}}
        for name, data in self.sources.items():
            self.put(name, data)
        self.key = "memory_remains/other.py#Handle"
        for name, kind in [("Handle", "class"), ("Handle.lookup", "method")]:
            self.inventory["symbols"]["memory_remains/other.py#" + name] = {
                "file": "memory_remains/other.py",
                "line": 3,
                "end": 4,
                "qualified": name,
                "kind": kind,
                "name": name.split(".")[-1],
                "signature": name,
                "unit": kind == "method",
            }
        self.reviews = {
            "groups": [
                {
                    "id": "A1",
                    "role": "adapter",
                    "targets": [self.key],
                    "evidence": ["memory_remains/other.py#L3"],
                }
            ],
            "fingerprints": {
                "memory_remains/other.py": sha256(self.sources["other.py"].encode()).hexdigest()
            },
        }

    def put(self, name, text):
        (self.pkg / name).write_text(text)
        self.inventory["files"]["memory_remains/" + name] = {
            "hash": sha256(text.encode()).hexdigest()
        }

    def scan(self):
        with patch.object(surface, "GUIDE", {}):
            return surface.build(self.root, self.inventory, self.reviews)

    def test_reexport_preserves_alias_and_member_without_import(self):
        index = self.scan()
        self.assertEqual(len(index["endpoints"]), 2)
        rows = index["endpoints"]
        self.assertEqual(rows[self.key]["role"], "adapter")
        method = rows[self.key + ".lookup"]
        self.assertEqual(method["role"], "unresolved")
        self.assertEqual(
            {r["name"] for r in method["routes"]},
            {"memory_remains.Client.lookup", "memory_remains.other.Handle.lookup"},
        )

    def test_changed_file_drops_previous_role(self):
        self.put("other.py", self.sources["other.py"] + "# changed\n")
        row = self.scan()["endpoints"][self.key]
        self.assertEqual(row["role"], "unresolved")
        self.assertEqual(row["reviewRequired"], ["memory_remains/other.py"])

    def test_unresolved_and_dynamic_exports_are_visible(self):
        self.put("__init__.py", "__all__=['missing']\n__all__.extend([])\n")
        self.assertEqual(len(self.scan()["issues"]), 2)

    def test_mismatched_inventory_stops(self):
        (self.pkg / "other.py").write_text("")
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.scan()
