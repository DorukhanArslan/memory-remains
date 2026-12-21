"""Black-box inventory examples for both language front ends."""

import subprocess
import tempfile
import unittest
from pathlib import Path

from audit.inventory import inventory


class InventoryTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")

    def test_python_relative_imports_nested_functions_and_resources(self):
        self.put("sdk/__init__.py", "")
        self.put("sdk/policy.py", "DEFAULT_WEIGHT = 0.7\n")
        self.put(
            "sdk/run.py",
            """from .policy import DEFAULT_WEIGHT

class Store:
    @staticmethod
    async def lookup(query, weight=DEFAULT_WEIGHT):
        def score(value):
            return value * weight
        if not query:
            raise ValueError("missing")
        return score(1)
""",
        )
        self.put("tests/test_sdk.py", "def test_search():\n    assert True\n")
        self.put("tests/fixtures/input.json", "{}")
        self.put("audit/ignored.py", "def ignored(): pass")
        result = inventory(self.root, "py")
        files, symbols = result["files"], result["symbols"]
        self.assertEqual(files["sdk/run.py"]["dependencies"], ["sdk/__init__.py", "sdk/policy.py"])
        self.assertNotIn("audit/ignored.py", files)
        self.assertEqual(files["tests/fixtures/input.json"]["analysis"], "resource")
        lookup = symbols["sdk/run.py#Store.lookup"]
        self.assertTrue(lookup["unit"])
        self.assertIn("error", lookup["features"])
        self.assertIn("staticmethod", lookup["features"])
        self.assertIn("score", lookup["calls"])
        self.assertTrue(symbols["sdk/run.py#Store.lookup.score"]["unit"])
        test = symbols["tests/test_sdk.py#test_search"]
        self.assertTrue(test["test"])
        self.assertFalse(test["unit"])

    def test_typescript_aliases_callables_and_transitive_platform_imports(self):
        self.put(
            "extensions/memory-core/src/tools.ts",
            """import { weight } from "openclaw/plugin-sdk/weights";
export interface Config { limit?: number }
export const select = (xs: number[]) => xs.map(x => Math.round(x * weight));
export class Tools {
    constructor(readonly name: string) {}
    static find() { return select([1]); }
}
export const extension = (name: string) => import(name);
""",
        )
        self.put("src/plugin-sdk/weights.ts", 'export { weight } from "./policy.js";')
        self.put("src/plugin-sdk/policy.ts", "export const weight = 0.3;")
        self.put("src/cron/service/timer-execution.ts", "export function settle() { return true; }")
        self.put("src/agents/bootstrap-budget.ts", "export const limit = 40;")
        self.put("src/unrelated.ts", "export const unrelated = true;")
        self.put(
            "extensions/memory-core/src/tools.test.ts",
            'describe("selection", () => { it("rounds", () => { select([1]); }); });',
        )
        result = inventory(self.root, "typescript")
        files = result["files"]
        self.assertNotIn("src/unrelated.ts", files)
        self.assertIn("src/agents/bootstrap-budget.ts", files)
        self.assertIn("src/cron/service/timer-execution.ts", files)
        path = "extensions/memory-core/src/tools.ts"
        self.assertEqual(files[path]["dependencies"], ["src/plugin-sdk/weights.ts"])
        self.assertTrue(files[path]["dynamic"])
        weights = files["src/plugin-sdk/weights.ts"]
        self.assertEqual(weights["dependencies"], ["src/plugin-sdk/policy.ts"])
        self.assertEqual(weights["analysis"], "dependency")
        symbols = result["symbols"]
        self.assertEqual(symbols[path + "#Config"]["kind"], "interface")
        self.assertTrue(symbols[path + "#select"]["public"])
        self.assertIn(path + "#Tools.constructor", symbols)
        self.assertIn("static", symbols[path + "#Tools.find"]["features"])
        self.assertIn("Math.round", symbols[path + "#select.<map>"]["calls"])
        tests = [unit for unit in symbols.values() if unit["test"]]
        self.assertEqual(len(tests), 1)
        self.assertIn("select", tests[0]["calls"])
        self.assertFalse(tests[0]["unit"])

    def test_type_script_tree_keeps_operators_and_default_values(self):
        def scan(text):
            self.put("ranking.ts", text)
            return next(iter(inventory(self.root, "ts")["symbols"].values()))

        a = scan("function f(x = 1){return -x;}")
        format_only = scan("// header\nfunction f(x=1) { return -x; }")
        self.assertEqual(a["ast"], format_only["ast"])
        self.assertNotEqual(a["hash"], format_only["hash"])
        self.assertEqual(a["body"], scan("function g(x = 1){return -x;}")["body"])
        self.assertNotEqual(a["ast"], scan("function f(x = 1){return +x;}")["ast"])
        self.assertNotEqual(a["ast"], scan("function f(x = 2){return -x;}")["ast"])

    def test_git_input_never_scans_untracked_oracles(self):
        self.put("module.py", "VALUE = 7")
        self.put("temporary_probe.py", "raise RuntimeError")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "module.py"], cwd=self.root, check=True)
        self.assertEqual(list(inventory(self.root, "python")["files"]), ["module.py"])

    def test_reject_invalid_input(self):
        self.put("invalid.py", "def :")
        with self.assertRaises(SyntaxError):
            inventory(self.root, "py")
        with self.assertRaises(ValueError):
            inventory(self.root, "unknown")


class ReviewedTestBindings(unittest.TestCase):
    def test_bindings_are_unique_and_describe_an_evidence_boundary(self):
        import json

        path = Path(__file__).resolve().parents[1] / "test-pairs.json"
        rows = json.loads(path.read_bytes())
        self.assertTrue(rows)
        self.assertEqual(len(rows), len({row["id"] for row in rows}))
        for row in rows:
            with self.subTest(binding=row["id"]):
                self.assertIn("#", row["id"])
                self.assertTrue(row["reason"].strip())
                self.assertIn(
                    row["coverage"], {"partial", "python-only", "stale", "paired", "missing"}
                )
                cases = row["python"]
                self.assertEqual(bool(cases), row["coverage"] != "missing")
                self.assertEqual(len(set(cases)), len(cases))
                for test in cases:
                    self.assertTrue(test.startswith("tests/"))
                    self.assertIn(".py#", test)


class ReviewedFunctionLinks(unittest.TestCase):
    def test_correspondences_have_explicit_and_distinct_endpoints(self):
        import json

        from audit.model import DOMAINS

        path = Path(__file__).resolve().parents[1] / "links.json"
        links = json.loads(path.read_bytes())
        self.assertTrue(links)
        self.assertEqual(len(links), len({link["id"] for link in links}))
        for link in links:
            with self.subTest(link=link["id"]):
                self.assertRegex(link["id"], r"^LINK-[0-9]+$")
                self.assertIn(link["domain"], DOMAINS)
                for field in ("responsibility", "limit"):
                    self.assertTrue(link[field].strip())
                for side in ("upstream", "python"):
                    endpoints = link[side]
                    self.assertIsInstance(endpoints, list)
                    self.assertTrue(endpoints)
                    self.assertEqual(len(endpoints), len(set(endpoints)))
                    for reference in endpoints:
                        file, _, name = reference.partition("#")
                        self.assertTrue(file and name)
                        self.assertFalse(Path(file).is_absolute())
                        self.assertNotIn("..", Path(file).parts)
