"""Fail-closed behavior and mutation tests for isolated paired observations."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit import probes
from audit.model import classify, observation_hash


class ProbeTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_inputs_stable_and_every_contract_has_cases(self):
        from audit.probes.state import imports

        before = probes.cases()
        self.assertEqual(before.keys(), probes.contracts().keys())
        self.assertEqual(json.dumps(before, allow_nan=False), json.dumps(probes.cases()))
        ids = [f"{k}/{case}" for k, values in before.items() for case in values]
        self.assertTrue(all(before.values()))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("search-arguments/limit", ids)
        self.assertIn("embedding-order/duplicate", ids)
        self.assertIn("recall-prompt/both-auto", ids)
        self.assertIn("keywords/mixed-script", ids)
        self.assertCountEqual(ids, [spec["id"] for spec in imports.requests()])
        self.assertIn("await load(source)", imports.import_driver())

    def test_embedding_code_and_diagnostic_are_both_compared(self):
        name = "embedding-order"
        target = probes.contracts()[name]["symbols"]["python"][0]
        rows = probes.cases()[name]["duplicate"]
        observed = probes.observe(name, target, rows)
        expected = {
            "error": "INVALID_EMBEDDING_RESPONSE",
            "message": "openai embeddings failed: duplicate index 0 at position 1",
        }
        self.assertEqual(observed, expected)
        projected = probes.project(name, observed, "python")
        self.assertEqual(projected["message"], "fixture: duplicate index 0 at position 1")
        self.assertEqual(observed, expected)
        self.assertEqual(probes.project(name, projected, "upstream"), projected)
        with self.assertRaisesRegex(ValueError, "Unexpected SDK embedding error context"):
            probes.project(name, projected, "python")
        for key, value in [("message", observed["message"] + "!"), ("error", "OTHER")]:
            mutation = probes.project(name, {**observed, key: value}, "python")
            self.assertFalse(probes.equal(mutation, projected))
        for changed in (dict(expected, error="ValueError"), dict(expected, message="duplicate")):
            with self.subTest(changed=changed):
                self.assertFalse(probes.equal(observed, changed))

    def test_runtime_identity_is_opt_in_and_keeps_full_diagnostics(self):
        keys = ["intent-expiry", "search-unavailable"]
        pinned = {
            "intent-expiry/rollover": {"expiresAt": 1898683200000},
            "intent-expiry/basic": {"error": "expiresAt must be a future ISO 8601 timestamp"},
            "search-unavailable/worker": {
                "results": [],
                "disabled": True,
                "unavailable": True,
                "error": "closed",
                "warning": "Memory search is unavailable because its storage scope closed.",
                "action": "Run openclaw plugins reload memory-core, or restart the Gateway, then retry memory_search.",
            },
        }
        worker = pinned["search-unavailable/worker"]
        worker["debug"] = {k: worker[k] for k in ("warning", "action", "error")}
        fixtures = {
            k: {c: v for c, v in probes.cases()[k].items() if f"{k}/{c}" in pinned}
            for k in keys
        }

        def oracle(root, inputs):
            return [{"id": x["id"], "value": pinned[x["id"]]} for x in inputs]

        with (
            patch.object(probes, "contracts", return_value={k: probes.contracts()[k] for k in keys}),
            patch.object(probes, "cases", return_value=fixtures),
            patch.object(probes, "_oracle", side_effect=oracle),
        ):
            ordinary = probes.run(self.root)
            compat = probes.run(self.root, openclaw_compat=True)
            self.assertEqual(probes.run(self.root), ordinary)
            self.assertEqual({r["id"] for r in compat}, pinned.keys())
            self.assertTrue(all(r["status"] == "MISMATCH" for r in ordinary))
            self.assertTrue(all("runtimeIdentity" not in r for r in ordinary))
            for row in compat:
                self.assertEqual(row["runtimeIdentity"], "OPENCLAW_COMPAT_RUNTIME_IDENTITY")
                self.assertEqual(row["status"], "MATCH")
                self.assertEqual(row["python"], pinned[row["id"]])
            worker["debug"]["action"] = "changed guidance"
            changed = probes.run(self.root, openclaw_compat=True)
            self.assertEqual([r["id"] for r in changed if r["status"] == "MISMATCH"],
                             ["search-unavailable/worker"])

    def test_known_cases_have_actionable_triage(self):
        known = json.loads((probes.HERE.parent / "baseline/open.json").read_text())
        triage = json.loads((probes.HERE / "triage.json").read_text())
        # Keep guidance for regressions even after a reviewed case leaves the open set.
        ledger = probes.HERE.parent / "baseline/2026-12-21/resolutions.json"
        resolved = {row["id"] for row in json.loads(ledger.read_text())["cases"]}
        self.assertEqual({case.split("/")[0] for case in known.keys() | resolved}, triage.keys())
        for item in triage.values():
            self.assertIn(item["severity"], ("P0", "P1", "P2", "P3"))
            for field in ("impact", "recommendation", "complexity", "regression"):
                self.assertTrue(item[field])

    def test_recall_store_evidence_matches_driver_and_all_inputs(self):
        from audit.probes.state import recall

        driver = Path(recall.__file__)
        evidence = json.loads(driver.with_suffix(".json").read_text(encoding="ascii"))
        self.assertEqual(evidence["driverSha256"], hashlib.sha256(driver.read_bytes()).hexdigest())
        self.assertEqual(evidence["nowMs"], recall.WHEN)
        self.assertEqual([r["id"] for r in evidence["observations"]], list(recall.FIXTURES))
        for row in evidence["observations"]:
            self.assertEqual(
                (row["input"]["path"], row["input"]["snippet"]), recall.FIXTURES[row["id"]]
            )
            for side in ("upstream", "python"):
                self.assertIsInstance(row[side], list)
                self.assertTrue(all(isinstance(item, str) for item in row[side]))
            same = probes.equal(row["upstream"], row["python"])
            self.assertEqual(row["status"], "MATCH" if same else "MISMATCH")

    def test_comparison_preserves_missing_null_boolean_and_order(self):
        self.assertTrue(probes.equal({"a": 1, "b": 2.0}, {"b": 2, "a": 1.0}))
        self.assertFalse(probes.equal({}, {"missing": None}))
        self.assertFalse(probes.equal({"value": True}, {"value": 1}))
        self.assertFalse(probes.equal([1, 2], [2, 1]))
        self.assertFalse(probes.equal(0.1 + 0.2, 0.3))
        self.assertFalse(probes.equal("a\n", "a"))

    def test_narrow_projection_keeps_declared_fields_and_raw_observations(self):
        key = "chunks"
        raw_ts = [{"startLine": 1, "endLine": 2, "text": "x", "hash": "abc"}]
        raw_py = [{"startLine": 1, "endLine": 2, "text": "x", "id": "xyz"}]
        with (
            patch.object(probes, "contracts", return_value={key: probes.contracts()[key]}),
            patch.object(probes, "cases", return_value={key: {"case": {}}}),
            patch.object(probes, "_oracle", return_value=[{"id": "chunks/case", "value": raw_ts}]),
            patch.object(probes, "observe", return_value=raw_py),
        ):
            (result,) = probes.run(self.root)
        self.assertEqual(result["status"], "MATCH")
        self.assertEqual(result["raw"], {"upstream": raw_ts, "python": raw_py})
        self.assertNotEqual(
            probes.project(key, [{**raw_py[0], "entryEndLine": 2}], "python"), result["upstream"]
        )
        with self.assertRaises(KeyError):
            probes.project("dream-policy", {"enabled": True}, "upstream")
        self.assertEqual(probes.project("flush-plan", {"model": "x"}, "python"), {"model": "x"})

    def test_no_oracle_or_unknown_contract_cannot_pass(self):
        result = probes.run(self.root / "missing", ["reset"])
        self.assertEqual(len(result), len(probes.cases()["reset"]))
        self.assertTrue(all(row["status"] == "UNAVAILABLE" and row["error"] for row in result))
        with self.assertRaisesRegex(ValueError, "Unknown contracts"):
            probes.run(self.root, ["nonexistent"])
        self.assertEqual(probes.run(self.root, []), [])

    def test_invalid_oracle_replies_and_timeouts_cannot_become_matches(self):
        replies = [
            CompletedProcess([], 1, "", "failed"),
            CompletedProcess([], 0, "not JSON", ""),
            CompletedProcess([], 0, "[]", ""),
            CompletedProcess([], 0, '[{"id":"reset/absent","error":"bad","state":"MATCH"}]', ""),
            CompletedProcess([], 0, '[{"id":"unexpected","value":1}]', ""),
            TimeoutExpired([], 90),
        ]
        for reply in replies:
            with (
                self.subTest(reply=reply),
                patch.object(
                    probes, "contracts", return_value={"reset": probes.contracts()["reset"]}
                ),
                patch.object(probes, "cases", return_value={"reset": {"absent": []}}),
                patch.object(probes.subprocess, "run", side_effect=[reply]),
            ):
                (row,) = probes.run(self.root)
                self.assertEqual(row["status"], "ERROR")
                self.assertTrue(row["error"])

    def test_typescript_dependency_mutation_changes_the_observation(self):
        # Toy output for the harness only. No SDK or upstream file is edited.
        contract = "session-text"
        location = self.root / probes.contracts()[contract]["upstream"][0]
        location.parent.mkdir(parents=True)
        location.write_text(
            'import { value } from "./fixture.js";\n'
            "export function collectRawSessionText(_input: unknown) { return value; }\n",
            encoding="utf-8",
        )
        dep = location.with_name("fixture.ts")
        dep.write_text('export const value = "raw";\n', encoding="utf-8")
        first = probes.run(self.root, [contract])
        original = next(r for r in first if r["id"] == "session-text/string")
        self.assertEqual(original["status"], "MATCH", original["error"])
        dep.write_text('export const value = "changed";\n', encoding="utf-8")
        second = probes.run(self.root, [contract])
        mutated = next(r for r in second if r["id"] == original["id"])
        self.assertEqual(mutated["status"], "MISMATCH")
        known = {r["id"]: observation_hash(r) for r in first if r["status"] == "MISMATCH"}
        classified = classify(second, {contract: {}}, known)
        self.assertEqual(classified["cases"][mutated["id"]], "REGRESSION")
        dep.write_text('throw new Error("broken dependency");\n', encoding="utf-8")
        third = probes.run(self.root, [contract])
        self.assertTrue(
            all(r["status"] == "ERROR" and "broken dependency" in r["error"] for r in third)
        )

    def test_python_exception_is_infrastructure_failure(self):
        key = "claim"
        with (
            patch.object(probes, "contracts", return_value={key: probes.contracts()[key]}),
            patch.object(probes, "cases", return_value={key: {"case": ""}}),
            patch.object(probes, "_oracle", return_value=[{"id": "claim/case", "value": None}]),
            patch.object(probes, "observe", side_effect=RuntimeError("adapter failure")),
        ):
            (row,) = probes.run(self.root)
        self.assertEqual(row["status"], "ERROR")
        self.assertIn("adapter failure", row["error"])
