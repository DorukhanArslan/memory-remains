"""Tests for the historical evidence pipeline. No network access required."""

from collections import Counter
import json
from pathlib import Path

import pytest

from equivalence.harness import _same_json
from equivalence.targets.current.coverage import summarize

from . import focused
from .replay import contract, eligible, transport

HERE = Path(__file__).resolve().parent


def test_historical_condition_counts_and_replay_dispositions():
    report = json.loads((HERE / "crosswalk.json").read_bytes())
    conditions = report["conditions"]
    assert len(conditions) == 128
    assert sum(row["septemberVerified"] for row in conditions.values()) == 125
    assert (
        Counter(row["december3"]["status"] for row in conditions.values())
        == report["december3"]["conditions"]
    )
    assert all(row["unverified"] for row in conditions.values())
    replay = json.loads((HERE / "replay.json").read_bytes())
    seen = set()
    totals = Counter()
    for case in replay["observations"]:
        assert case["id"] not in seen
        seen.add(case["id"])
        left = contract(case["operation"], case["openclaw"], sdk=False)
        right = contract(case["operation"], case["sdk"], sdk=True)
        status = "matched" if _same_json(left, right) else "mismatched"
        assert status == case["status"]
        totals[status] += 1
    assert totals == replay["totals"]
    transcripts = json.loads((HERE / "transcripts.json").read_bytes())
    for key, case in transcripts["observations"].items():
        assert key not in seen
        seen.add(key)
        totals["mismatched" if case["differences"]["sdk"] else "matched"] += 1
    discovery = json.loads((HERE / "discovery.json").read_bytes())
    for key, case in discovery["observations"].items():
        assert key not in seen
        seen.add(key)
        status = "matched" if _same_json(case["openclaw"], case["sdk"]) else "mismatched"
        assert status == case["status"]
        totals[status] += 1
    contracts = json.loads((HERE / "contracts.json").read_bytes())
    for key, case in contracts["observations"].items():
        assert key not in seen
        seen.add(key)
        status = "mismatched" if case["differences"] else "matched"
        assert status == case["status"]
        totals[status] += 1
    vectors = json.loads((HERE / "vectors.json").read_bytes())
    for key, case in vectors["observations"].items():
        assert key not in seen
        seen.add(key)
        status = "matched" if _same_json(case["openclaw"], case["sdk"]) else "mismatched"
        assert status == case["status"]
        totals[status] += 1
    assert totals == report["december4"]["inputReplay"]


def test_no_input_manufactured_for_obsolete_selector_contract():
    assert not eligible({"operation": "hybrid-scoring", "input": {"kind": "select"}})
    assert not eligible({"operation": "mmr", "input": {"enabled": False}})


def test_malformed_utf16_is_reversible_and_does_not_alias_replacement():
    value = {"x": ["a\ud800", "\ufffd"]}
    encoded = transport(value)
    assert encoded == {"x": [{"codePoints": [97, 55296]}, "\ufffd"]}


def test_focused_probe_keeps_failure_and_requires_a_spec(monkeypatch, tmp_path):
    project = tmp_path / "test/vitest/vitest.agents-core.config.ts"
    project.parent.mkdir(parents=True)
    project.touch()
    spec = tmp_path / "src/agents/a.test.ts"

    def rejected(command, cwd, env):
        assert "--no-passWithNoTests" in command
        assert str(project) in command
        assert Path(command[-1]) == spec.relative_to(cwd)
        raise RuntimeError("probe failed")

    monkeypatch.setattr(focused, "_original", rejected)
    with pytest.raises(RuntimeError, match="probe failed"):
        focused.run(["node", "vitest.mjs", "run", str(spec)], tmp_path, {})


def test_existing_gate_checks_presence_by_module_only(tmp_path):
    # Reproduce a gap. One surviving case still satisfies the current module check.
    path = tmp_path / "results.xml"
    path.write_text(
        '<testsuites><testsuite><testcase classname="tests.integration.test_example" '
        'name="surviving_case"/></testsuite></testsuites>',
        "utf-8",
    )
    summary = summarize(path, {"group": ["example"]}, [])
    assert summary["group"]["passed"]
    assert len(summary["group"]["suites"]["example"]) == 1


def test_catalog_detects_partial_module_loss_and_duplicate_cases():
    from .check_cases import changes

    expected = {"test_file::one", "test_file::two"}
    assert changes(expected, ["test_file::two", "test_file::two", "test_file::new"]) == {
        "removed": ["test_file::one"],
        "duplicate": ["test_file::two"],
        "added": ["test_file::new"],
    }


def test_archived_prompt_capture_preserves_the_full_power_set():
    import itertools

    prompts = json.loads((HERE / "prompts.json").read_bytes())
    tools = ("memory_search", "memory_get", "sessions_search", "sessions_history")
    expected = {
        (subset, mode)
        for size in range(5)
        for subset in itertools.combinations(tools, size)
        for mode in ("on", "off")
    }
    rows = prompts["observations"].values()
    assert len(rows) == len(expected) == 32
    counts = Counter()
    for row in rows:
        case = row["input"]
        expected.remove((tuple(case["availableTools"]), case["citationsMode"]))
        status = "matched" if _same_json(row["openclaw"], row["sdk"]) else "mismatched"
        assert row["status"] == status
        counts[status] += 1
    assert counts == prompts["totals"]


def test_archived_driver_digests_are_current():
    from hashlib import sha256

    replay = json.loads((HERE / "replay.json").read_bytes())
    prompts = json.loads((HERE / "prompts.json").read_bytes())
    assert replay["sdk"] == prompts["sdk"]
    assert replay["target"] == prompts["target"]
    digests = {**replay["driverSha256"], "prompts.py": prompts["driverSha256"]}
    assert digests.keys() == {"replay.py", "replay.mjs", "archive.py", "prompts.py"}
    for name, digest in digests.items():
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest


def test_smoke_capture_recomputes_observations_and_redaction_independently():
    from equivalence.targets.current.compare import (
        OBSERVATIONS,
        observation_status,
        provider_results_masked,
    )

    capture = json.loads((HERE / "smoke.json").read_bytes())
    observations = capture["observations"]
    assert capture["mode"] == "smoke"
    assert not capture["fullScopePassed"]
    assert set(observations) == set(OBSERVATIONS)
    for name, row in observations.items():
        assert row["status"] == observation_status(name, row["openclaw"], row["sdk"])
    for runtime in ("openclaw", "sdk"):
        rows = {name: row[runtime] for name, row in observations.items()}
        assert provider_results_masked(rows) == capture["providerToolResultsMasked"][runtime]


def test_transcript_field_projection_preserves_omitted_keys_and_boolean_types():
    from .transcripts import compare, privacy_witness

    left = {"entry": {"content": "line", "extra": None}, "prefixHashChecks": [False]}
    right = {"entry": {"content": "line"}, "prefixHashChecks": [0]}
    assert compare(left, right) == ["entry.extra", "prefixHashChecks"]
    message = {"content": "name=marker"}
    witness = privacy_witness(
        {
            "input": {"jsonl": json.dumps({"message": message})},
            "sdk": {"observed": [{"message": message}], "entry": {"content": "hidden"}},
        }
    )
    assert witness["sdk"]["observedAllOriginalMessages"]
    assert not witness["sdk"]["firstSyntheticValueRetainedInContent"]


def test_transcript_capture_driver_and_diagnostic_count():
    from hashlib import sha256

    capture = json.loads((HERE / "transcripts.json").read_bytes())
    rows = capture["observations"]
    assert len(rows) == 79
    assert sum(bool(row["historicalPoints"]) for row in rows.values()) == 73
    for name, digest in capture["driverSha256"].items():
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest
    for runtime, expected in capture["totals"].items():
        measured = Counter(
            "mismatched" if row["differences"][runtime] else "matched" for row in rows.values()
        )
        assert measured == expected


def test_discovery_compares_order_and_confines_fixture_files(tmp_path):
    from .discovery import normalize, prepare

    a = normalize({"files": ["/tmp/a", "/tmp/b"]}, "/tmp")
    b = normalize({"files": ["/copy/b", "/copy/a"]}, "/copy")
    assert not _same_json(a, b)
    with pytest.raises(ValueError, match="leaves its private root"):
        prepare(tmp_path / "case", {"id": "unsafe", "input": {"files": {"../../bad": ""}}})
    assert not (tmp_path / "bad").exists()


def test_discovery_retains_runtime_errors_and_records_fault_delivery():
    from hashlib import sha256

    report = json.loads((HERE / "discovery.json").read_bytes())
    rows = report["observations"]
    for name, digest in report["driverSha256"].items():
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest
    assert len(rows) == 76
    for runtime in ("sdk", "openclaw"):
        assert rows["discovery-root-operational-error"][runtime]["actions"] == ["scan"]
        assert rows["discovery-extra-pattern-pruning-failure"][runtime]["actions"] == []
        snapshot = rows["discovery-memory-stat-operational-error"][runtime]["snapshots"][0]
        assert snapshot["error"]["cause"]["code"] == "EIO"


def test_contract_capture_does_not_hide_runtime_specific_differences():
    from hashlib import sha256

    from .contracts import diff

    report = json.loads((HERE / "contracts.json").read_bytes())
    for name, digest in report["driverSha256"].items():
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest
    rows = report["observations"]
    assert len(rows) == 175
    for row in rows.values():
        if row["status"] == "mismatched":
            values = row["example"]
            assert diff(values["openclaw"], values["sdk"]) == row["differences"]
            if "sdkCompat" in values:
                assert diff(values["openclaw"], values["sdkCompat"]) == row["compatDifferences"]
    assert diff({"warning": None}, {}) == ["warning"]
    assert diff({"rows": [1, 2]}, {"rows": [2, 1]}) == ["rows"]


def test_every_historical_conflict_has_a_replacement_or_recheck():
    points = json.loads((HERE / "crosswalk.json").read_bytes())["conditions"]
    reviews = [row for row in points.values() if row["december3FrozenRule"] == "contradicted-rule"]
    assert len(reviews) == 31
    for row in reviews:
        decision = row["replacementReview"]
        assert decision["replacement"] and decision["archivedObservation"]
        assert decision["disposition"] in {"obsolete-input", "superseded", "recheck"}


def test_vector_capture_exercises_cancellation_and_writer_visibility():
    from hashlib import sha256

    report = json.loads((HERE / "vectors.json").read_bytes())
    for name, digest in report["driverSha256"].items():
        assert sha256((HERE / name).read_bytes()).hexdigest() == digest
    rows = report["observations"]
    for runtime in ("openclaw", "sdk"):
        assert len(rows["vector-abort-after-full-batch"][runtime]["scanned"]) == 256
        assert rows["vector-abort-before-scan"][runtime]["scanned"] == []
        witness = rows["vector-external-wal-payload-snapshot"][runtime]
        assert witness["changed"]
        assert witness["external"][0]["text"] != witness["rows"][0]["snippet"]


def test_replay_comparison_separates_open_new_and_resolved_outcomes():
    from .verify import comparison, result_code

    def evidence(entries: dict):
        rows = {
            key: {"status": "matched" if value == 1 else "mismatched", "openclaw": 1, "sdk": value}
            for key, value in entries.items()
        }
        return {
            "sdk": {"tree": "product", "comparisonTree": "comparison"},
            "observations": rows,
            "totals": dict(Counter(row["status"] for row in rows.values())),
        }

    original = evidence({"known": 2, "resolved": 2, "new": 1, "lost": 1, "changed": 2})
    current = evidence({"known": 2, "resolved": 1, "new": 2, "added": 1, "changed": 3})
    result = comparison("vectors", original, current)
    assert result["review"] == {
        "known": "knownOpen",
        "resolved": "resolved",
        "new": "newDifference",
        "lost": "missing",
        "added": "newMatch",
        "changed": "reviewDifference",
    }
    assert result_code({"vectors": result}) == 5
    assert result_code({"vectors": {"identityChanges": [], "counts": {"resolved": 1}}}) == 1
    assert result_code({"vectors": {"identityChanges": [], "counts": {"knownOpen": 2}}}) == 1
    assert result_code({"vectors": {"identityChanges": [], "counts": {"matched": 1}}}) == 0
    assert result_code({"vectors": {"error": "driverFailed"}}) == 3
    current["sdk"]["tree"] = "another-version"
    assert comparison("vectors", original, current)["review"]["known"] == "reviewDifference"


def test_replay_verifier_rejects_forged_status_and_no_oracle(tmp_path):
    from .verify import records, run

    with pytest.raises(ValueError, match="Inconsistent outcome"):
        records(
            "vectors", {"observations": {"a": {"openclaw": True, "sdk": 1, "status": "matched"}}}
        )
    with pytest.raises(FileNotFoundError):
        run(tmp_path, tmp_path / "missing", tmp_path / "results")
    with pytest.raises(ValueError, match="separate"):
        run(tmp_path, tmp_path / "missing", HERE)


def test_historical_captures_have_separate_denominators():
    from .verify import GROUPS, comparison

    totals = Counter()
    for group in GROUPS:
        snapshot = json.loads((HERE / f"{group}.json").read_bytes())
        measured = comparison(group, snapshot, snapshot)
        if group == "prompts":
            assert measured["counts"] == {"matched": 8, "knownOpen": 24}
        else:
            totals.update(measured["counts"])
    assert totals == {"matched": 572, "knownOpen": 10}


def test_changing_an_input_cannot_resolve_a_historical_difference():
    import copy

    from .verify import comparison

    baseline = json.loads((HERE / "prompts.json").read_bytes())
    fresh = copy.deepcopy(baseline)
    key = "memory_search/on"
    row = fresh["observations"][key]
    row.update(
        {
            "input": {"availableTools": [], "citationsMode": "on"},
            "openclaw": [],
            "sdk": [],
            "status": "matched",
        }
    )
    fresh["totals"] = {"matched": 9, "mismatched": 23}
    assert comparison("prompts", baseline, fresh)["review"][key] == "changedInput"


def test_multilingual_fixtures_escape_ascii_fragments_without_changing_json():
    from .replay import ascii_evidence

    value = {"payload": 'ascii"\u00e9 \\ \U0001f600 and \n', "other": "Readable English"}
    encoded = ascii_evidence(value)
    assert json.loads(encoded) == value
    assert "ascii" not in encoded and "and" not in encoded
    assert "Readable English" in encoded
    assert "\\ud83d\\ude00" in encoded


def test_mixed_script_archived_strings_are_escaped_in_full():
    import re

    source = (HERE / "replay.json").read_text("ascii")
    escaped = 0
    for token in re.findall(r'"(?:[^"\\]|\\.)*"', source):
        if "\\u" in token:
            assert re.fullmatch(r'"(?:\\u[0-9a-f]{4})+"', token)
            escaped += 1
    assert escaped


def test_release_case_review_rejects_a_passing_summary_with_a_missing_case(monkeypatch):
    from . import release

    monkeypatch.setattr(release, "SUITES", {"sample": ("jobs",)})
    key = "tests/integration/test_jobs.py::"
    catalog = {key + "one": "sdk_only", key + "two": "both_runtimes"}
    cases = [{"test": "one", "status": "passed"}]
    coverage = {
        "passed": True,
        "open": [],
        "groups": {"sample": {"passed": True, "missing": [], "suites": {"jobs": cases}}},
    }
    result = release.review(coverage, catalog)
    assert not result["passed"]
    assert result["caseChanges"]["removed"] == [key + "two"]
    cases.append({"test": "two", "status": "passed"})
    assert release.review(coverage, catalog)["passed"]
    cases[1]["status"] = "skipped"
    assert not release.review(coverage, catalog)["passed"]


def test_repeat_execution_digests_match_every_reviewed_group():
    from hashlib import sha256

    from .verify import GROUPS, comparison, result_code

    summary = json.loads((HERE / "verification.json").read_bytes())
    assert summary["driverSha256"] == sha256((HERE / "verify.py").read_bytes()).hexdigest()
    assert set(summary["groups"]) == set(GROUPS)
    for group, record in summary["groups"].items():
        data = (HERE / f"{group}.json").read_bytes()
        assert sha256(data).hexdigest() == record["artifactSha256"]
        expected = comparison(group, json.loads(data), json.loads(data))
        assert {**expected, "artifactSha256": record["artifactSha256"]} == record
    assert result_code(summary["groups"]) == summary["exitCode"]


def test_release_run_matches_catalog_and_smoke_identity(monkeypatch):
    from hashlib import sha256

    from .release import CATALOG, review

    # Review the archived run against the suite membership from its own SDK commit.
    monkeypatch.setattr("audit.history.release.SUITES", json.loads((HERE / "release-suites.json").read_bytes()))

    smoke = json.loads((HERE / "smoke.json").read_bytes())
    actual = json.loads((HERE / "release.json").read_bytes())
    assert actual["sdk"] == smoke["sdk"]
    assert actual["target"] == {k: v for k, v in smoke["target"].items() if k != "tagObject"}
    assert actual["catalogSha256"] == sha256(CATALOG.read_bytes()).hexdigest()
    assert actual["focusedSha256"] == sha256((HERE / "focused.py").read_bytes()).hexdigest()
    expected = review(actual["releaseCoverage"], json.loads(CATALOG.read_bytes())["cases"])
    assert expected == actual["caseReview"]
    assert expected["passed"] and expected["totals"] == {"passed": 92}


@pytest.mark.parametrize("missing", [False, True])
def test_fresh_release_report_checks_every_current_recovery_variant(monkeypatch, missing):
    from hashlib import sha256

    from . import check_cases, release

    # Replay a passing result structure without running a native checkout.
    frozen = json.loads((HERE / "release.json").read_bytes())
    coverage = frozen["releaseCoverage"]
    original = json.loads(check_cases.CATALOG.read_bytes())["cases"]
    current = check_cases.catalog()
    # The two paired probes were added after the archived 92-case run.
    group = coverage["groups"]["reminders and pre-reply project memory"]
    probes = {
        "active_memory_source": "test_active_memory_against_pinned_plugin",
        "active_hook_source": "test_registered_active_memory_hook",
    }
    for name, test in probes.items():
        group["suites"][name] = [{"test": test, "status": "passed"}]
    variants = sorted(key for key in current.keys() - original.keys() if current[key] == "sdk_only")
    assert len(variants) == 7
    module = "queued_checkpoint_recovery"
    (cases,) = (
        group["suites"][module]
        for group in coverage["groups"].values()
        if module in group["suites"]
    )
    for name in variants[int(missing):]:
        assert name.startswith(f"tests/integration/test_{module}.py::")
        cases.append({"test": name.split("::", 1)[1], "status": "passed"})
    monkeypatch.setattr(release, "git", lambda *args: coverage["testTree"])
    value = release.report({"sdk": {"commit": "HEAD"}, "releaseCoverage": coverage}, {})
    summary = value["caseReview"]
    assert summary["passed"] == (not missing)
    assert summary["totals"] == {"passed": 101 - int(missing)}
    assert summary["caseChanges"] == {
        "added": [], "removed": variants[:int(missing)], "duplicate": [],
    }
    assert summary["byKind"]["sdk_only"]["passed"] == 39 - int(missing)
    assert summary["byKind"]["both_runtimes"] == {"passed": 34}
    assert value["caseCatalog"] == current
    payload = json.dumps(current, sort_keys=True, separators=(",", ":")).encode("ascii")
    assert value["catalogSha256"] == sha256(payload).hexdigest()

    if not missing:
        for name, test in probes.items():
            (case,) = group["suites"].pop(name)
            rejected = release.review(coverage, current)
            assert not rejected["passed"]
            assert rejected["caseChanges"]["removed"] == [f"tests/integration/test_{name}.py::{test}"]
            assert rejected["moduleChanges"]["reminders and pre-reply project memory"]["missing"] == [name]
            group["suites"][name] = [case]
            case["status"] = "skipped"
            assert not release.review(coverage, current)["passed"]
            case["status"] = "passed"
