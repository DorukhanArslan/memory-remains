"""Source review scope remains independent of the historical runtime evidence."""

from collections import Counter

from audit import engine, model, reports
from audit.sources import HERE, read


def test_reviewed_source_pair_keeps_original_behavioral_inputs_and_decisions():
    frozen = read(HERE / "baseline/initial/evidence.json.gz")["inputRegister"]
    register = read(HERE / "baseline/inputs.json")
    assert register == {
        **frozen,
        "python": "d063a72bc829df8cd502e6d1ba93293859b5f2a29a2bcf23a27db9555af7f450",
        "sdkCommit": "9722e4df3e84901dab14436ae50b1c77aeb7b1f7",
    }
    rows = model.review_metadata(model.reviews())
    assert len(rows) == 71
    assert Counter(r["reviewOutcome"] for r in rows.values()) == {
        "corrected": 30,
        "aligned": 15,
        "decision": 13,
        "approved": 1,
        "safeguard": 5,
        "optional": 5,
        "extension": 2,
    }
    for row in rows.values():
        assert row["verification"].strip()
        assert row["pythonCommit"] == register["sdkCommit"]
        assert row["reference"] == frozen["acceptedPinCommit"]
        assert row["tests"]
    for (key, old), targets in model.SUCCESSORS.items():
        assert old not in rows[key]["python"]
        assert set(targets) <= {ref.rsplit(":", 1)[0] for ref in rows[key]["python"]}
    deviations = read(HERE / "deviations.json")
    assert {r["id"]: r["decision"] for r in deviations} == {
        "DEV-PRIV-001": "APPROVED",
        "DEV-HOST-004": "NEEDS_REVIEW",
        "DEV-HOST-010": "NEEDS_REVIEW",
        "DEV-LIFE-008": "PROPOSED",
        "DEV-HOST-011": "PROPOSED",
        "DEV-SEARCH-007": "APPROVED",
    }
    for row in deviations:
        assert row["pythonCommit"] == row["lastVerified"]["reviewedAt"] == register["sdkCommit"]
        assert row["lastVerified"]["upstream"] == frozen["acceptedPinCommit"]


def test_changed_inputs_expire_even_previously_aligned_reviews():
    register = read(HERE / "baseline/inputs.json")
    rows = model.review_metadata(model.reviews())
    inputs = {side: register[side] for side in ("python", "upstream")}
    assert not engine.stale_reviews(rows, inputs, register, True)
    assert engine.stale_reviews(rows, inputs, register, False) == set(rows)
    for side in inputs:
        stale = engine.stale_reviews(rows, {**inputs, side: "changed"}, register, True)
        assert stale == set(rows)
    report = {"findings": rows, "stale": list(stale), "contracts": {}, "evolution": []}
    assert {item["id"] for item in reports.action_items(report, []) if item["historical"]} == stale
    report["stale"] = []
    assert {item["id"] for item in reports.action_items(report, [])} == {
        key for key, row in rows.items() if row["category"] != "aligned"
    }
