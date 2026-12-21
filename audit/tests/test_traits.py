"""Small differential fixtures for the structural comparison."""

import copy
import tempfile
import unittest
from pathlib import Path

from audit.inventory import inventory
from audit.traits import compare


class TraitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.ts = Path(directory.name, "ts")
        cls.py = Path(directory.name, "py")
        cls.ts.mkdir()
        cls.py.mkdir()
        (cls.ts / "score.ts").write_text(
            """
const MAX_COUNT = 1_000;
export async function rankHits(queryText: string, limit = 10) {
  const nested = () => 8_888;
  // throw new Error("ignored"); if (limit < 222) ...
  if (limit > MAX_COUNT || limit <= -3) throw new Error("bad 444");
  try { return await loadRows(queryText, 0.25); }
  finally { close(); }
}
export const low = () => 1, high = () => 2;
""",
            encoding="utf-8",
        )
        (cls.py / "score.py").write_text(
            """
MAX_COUNT = 500

@decorator
def rank_hits(query_text: str, limit=10):
    '''if limit < 999: raise KeyError'''
    def nested():
        return 777
    if MAX_COUNT < limit or limit < -3:
        raise ValueError("bad 555")
    try:
        return load_rows(query_text, 0.25)
    except OSError:
        return None

def rank_more():
    return True
""",
            encoding="utf-8",
        )
        cls.upstream = inventory(cls.ts, "typescript")
        cls.python = inventory(cls.py, "python")
        cls.row = {
            "id": "CASE",
            "domain": "retrieval",
            "method": "source inspection",
            "upstream": ["score.ts#rankHits"],
            "python": ["score.py#rank_hits"],
            "status": "PARTIAL",
        }

    def inspect(self, rows):
        return compare(self.upstream, self.python, rows, self.ts, self.py)

    def test_literals_calls_and_control_flow_are_scope_local(self):
        (result,) = self.inspect([self.row])
        self.assertEqual(result["status"], "UNVERIFIED")
        self.assertEqual(result["basis"], "mapping")
        ts, py = result["upstream"][0], result["python"][0]
        self.assertIn("limit = 10", ts["signature"])
        self.assertEqual(ts["numbers"], ["-3", "0.25", "10"])
        self.assertEqual(py["numbers"], ts["numbers"])
        self.assertTrue(ts["async"])
        self.assertFalse(py["async"])
        self.assertEqual(ts["events"], {"await": 1, "finally": 1, "throw": 1, "return": 1})
        self.assertEqual(py["events"], {"catch": 1, "throw": 1, "return": 2})
        differences = result["comparison"]
        self.assertEqual(differences["errors"]["upstreamOnly"], ["Error"])
        self.assertEqual(differences["errors"]["pythonOnly"], ["ValueError"])
        self.assertEqual(differences["constants"]["upstreamOnly"], ["MAX_COUNT=1000"])
        self.assertEqual(differences["constants"]["pythonOnly"], ["MAX_COUNT=500"])
        self.assertEqual(differences["parameters"]["shared"], ["limit", "querytext"])
        self.assertIn("loadrows", differences["calls"]["shared"])
        self.assertEqual(
            differences["thresholds"],
            {"shared": ["> MAX_COUNT"], "upstreamOnly": ["<= -3"], "pythonOnly": ["< -3"]},
        )

    def test_ambiguous_hints_are_separate_from_group_mappings(self):
        choices = ["score.ts#low", "score.ts#high"]
        hints = dict(self.row, id="HINT", method="inventory", upstream=[], candidates=choices)
        missing = dict(self.row, id="GAP", python=[])
        unpaired = dict(hints, id="UNPAIRED", candidates=[])
        group = dict(self.row, id="GROUP", upstream=choices)
        rows = [hints, missing, unpaired, group]
        original = copy.deepcopy(rows)
        found = self.inspect(rows)
        self.assertEqual(original, rows)
        self.assertEqual(found, self.inspect(list(reversed(rows))))
        self.assertEqual(len(found), 4)
        self.assertEqual(len({r["id"] for r in found}), 4)
        variants = [x for x in found if x["basis"] == "candidate"]
        self.assertEqual(len(variants), 2)
        self.assertEqual({x["upstream"][0]["numbers"][0] for x in variants}, {"1", "2"})
        self.assertTrue(all(x["python"][0]["symbol"] == "score.py#rank_hits" for x in variants))
        self.assertEqual(next(x for x in found if x["mapping"] == "GAP")["comparison"], {})
        combined = next(x for x in found if x["mapping"] == "GROUP")
        self.assertEqual(len(combined["upstream"]), 2)
        self.assertEqual(combined["comparison"]["numbers"]["upstreamOnly"], ["1", "2"])
        self.assertEqual(self.inspect([unpaired]), [])

    def test_literal_edit_changes_observations_without_upgrading_status(self):
        original = self.inspect([self.row])[0]
        with tempfile.TemporaryDirectory() as temp:
            updated = (
                (self.py / "score.py")
                .read_text(encoding="utf-8")
                .replace("limit < -3", "limit <= -3")
            )
            root = Path(temp)
            (root / "score.py").write_text(updated, encoding="utf-8")
            current = compare(self.upstream, inventory(root, "py"), [self.row], self.ts, root)[0]
        self.assertEqual(original["id"], current["id"])
        self.assertIn("<= -3", current["comparison"]["thresholds"]["shared"])
        self.assertEqual(current["status"], "UNVERIFIED")

    def test_file_drift_stops_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            Path(temp, "score.ts").write_text("export const low = () => 99;", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after inventory"):
                compare(self.upstream, self.python, [self.row], Path(temp), self.py)
