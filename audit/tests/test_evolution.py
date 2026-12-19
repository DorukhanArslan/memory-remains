"""Validate frozen evidence consistency without running product or candidate code."""

import json
import unittest
from collections import Counter

from audit.evolution.frozen import PYTHON, REVISIONS
from audit.evolution.trace import TAGS
from audit.evolution.triage import DIRECTORY, classify


def read(name):
    return json.loads((DIRECTORY / f"{name}.json").read_text(encoding="utf-8"))


class EvolutionTest(unittest.TestCase):
    def test_history_covers_pairs_and_keeps_release_registration_evidence(self):
        history = read("history")
        self.assertEqual(set(history["tags"]), {*TAGS, "head"})
        for name, key in (("v2026.12.4", "pinned"), ("v2026.12.16", "stable"), ("head", "head")):
            self.assertEqual(history["tags"][name]["commit"], REVISIONS[key])
        for name, tag in history["tags"].items():
            self.assertEqual(tag["registers_dreaming"], name != "head")
            self.assertEqual(tag["dreaming_file"], name != "head")
        self.assertEqual(set(history["pairs"]), {"pinned..stable", "pinned..head", "stable..head"})
        for label, pair in history["pairs"].items():
            left, right = label.split("..")
            counts = Counter(pair["raw_file_delta"])
            totals = pair["file_totals"]
            self.assertEqual(totals[right] - totals[left], counts["A"] - counts["D"])
            self.assertLessEqual(Counter(pair["test_ts_subset"]), counts)

    def test_each_review_identifies_branch_date_evidence_and_tests(self):
        changes = read("changes")
        history = read("history")
        self.assertEqual(len({row["id"] for row in changes}), len(changes))
        for row in changes:
            with self.subTest(change=row["id"]):
                region = row["baseline"] + ".." + row["observed_at"]
                self.assertIn(region, history["pairs"])
                for field in (
                    "previous",
                    "new",
                    "trigger",
                    "python_assessment",
                    "recommendation",
                    "migration",
                    "classification",
                    "evidence_kind",
                    "required_test",
                    "related_upstream_tests",
                    "upstream",
                    "python",
                ):
                    self.assertTrue(row[field], field)
                self.assertIn(row["severity"], {"P0", "P1", "P2", "P3"})
                self.assertIn(row["complexity"], {"S", "M", "L", "XL"})
                for anchor in row["upstream"] + row["python"]:
                    self.assertRegex(anchor, r"^[^#]+#[^:]+:[1-9][0-9]*$")
                relevant = False
                for source in row["changes"]:
                    record = history["commits"][source["sha"]]
                    for field in ("committed", "pr", "reachable_from"):
                        self.assertEqual(source[field], record[field], field)
                    relevant |= region in record["reachable_only_on_right"]
                    self.assertEqual(
                        source["role"] == "endpoint commit",
                        row["observed_at"] in record["reachable_from"],
                    )
                self.assertTrue(relevant)
        self.assertEqual(classify(history, changes), read("triage"))

    def test_differential_summaries_are_derived_from_frozen_observations(self):
        for name in ("forget", "snippets", "retries"):
            data = read(name)
            self.assertEqual(data["openclaw"], REVISIONS)
            self.assertEqual(data["python"], PYTHON)
            self.assertTrue(data["cases"])
            for row in data["cases"]:
                with self.subTest(probe=name, case=row["case"]):
                    if name == "forget":
                        self.assertEqual(row["python"]["preview"]["file"], row["content"])
                        apply = row["python"]["apply"]["file"]
                        self.assertEqual(row["python"]["repeat"]["file"], apply)
                        observed = {key: row[key]["content"] for key in REVISIONS}
                        observed["python"] = apply
                        self.assertEqual(
                            row["preserves_suffix"],
                            {key: value == row["retained"] for key, value in observed.items()},
                        )
                    elif name == "snippets":
                        visible = {
                            key: row[key].get("displaySnippet", row[key]["snippet"])
                            for key in REVISIONS
                        }
                        self.assertEqual(
                            row["matches_python_visible_snippet"],
                            {
                                key: text == row["python"]["snippet"]
                                for key, text in visible.items()
                            },
                        )
                    else:
                        for key in (*REVISIONS, "python"):
                            self.assertEqual(row[key]["attempts"], 1 + len(row[key]["waits"]))
                        self.assertEqual(
                            row["matches_python"],
                            {key: row[key] == row["python"] for key in REVISIONS},
                        )

    def test_migration_selector_did_not_accept_the_unknown_schema_control(self):
        data = read("retirement")
        self.assertEqual(data["head"], REVISIONS["head"])
        self.assertEqual(data["python"], PYTHON)
        selected = data["recognized_for_retirement"]
        self.assertTrue(data["stores"])
        self.assertEqual(selected["sdk"], sorted(data["stores"]))
        self.assertEqual(selected["unknown_field_control"], [])
        for raw in data["stores"].values():
            self.assertNotIn("externalOwner", json.loads(raw))
