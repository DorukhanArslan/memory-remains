"""Replay the 50 reviewed resolutions and restore each historical failure."""

from collections import Counter

from audit import model, probes
from audit.sources import HERE, digest, read

BASELINE = HERE / "baseline"
REVIEW = BASELINE / "2026-12-21"


def test_reviewed_resolutions_preserve_inputs_oracles_and_detection():
    history = read(BASELINE / "initial/evidence.json.gz")
    ledger = read(REVIEW / "resolutions.json")
    pairs = read(REVIEW / "raw.json.gz")
    active = read(BASELINE / "open.json")
    original = model.unique(history["observations"])
    cases = model.unique(ledger["cases"])
    assert ledger["initialRun"] == history["run"]
    assert ledger["acceptedPinCommit"] == history["inputRegister"]["acceptedPinCommit"]
    assert ledger["sdkCommit"] == "5dcef2f97feb6b63288a1f1ccb63a7484d7840d7"
    assert ledger["rawHash"] == digest(pairs)
    assert cases.keys() == pairs.keys()
    assert len(cases) == 50
    retained = {k: h for k, h in history["open"].items() if k not in cases}
    # The separate SEARCH-007 decision replaced only the former provider diagnosis.
    assert active.keys() == retained.keys()
    assert {key for key in retained if active[key] != retained[key]} == {"search-unavailable/worker"}

    replay = []
    previous = []
    scopes = Counter()
    for key, entry in cases.items():
        old = original[key]
        assert old["status"] == "MISMATCH"
        assert model.observation_hash(old) == entry["previousHash"] == history["open"][key]
        assert entry["reason"].strip() and len(entry["fix"]) == 40
        path, test = entry["test"].split("::")
        assert f"def {test.split('[')[0]}(" in (HERE.parent / path).read_text(encoding="utf-8")
        contract = old["contract"]
        raw = pairs[key]
        upstream = probes.project(contract, raw["upstream"], "upstream")
        sdk = probes.project(contract, raw["python"], "python")
        assert probes.equal(upstream, old["upstream"])
        assert probes.equal(sdk, upstream)
        if probes.equal(raw["python"], raw["upstream"]):
            scope = "Raw"
        elif contract == "embedding-order":
            scope = "Caller label"
            assert sdk["message"].startswith("fixture: ")
            assert raw["python"] == {
                **upstream,
                "message": "openai embeddings failed: " + upstream["message"].removeprefix("fixture: "),
            }
        else:
            scope = "Declared fields"
            assert key == "dream-policy/custom-memory"
            assert len(upstream) == 9
        assert entry["scope"] == scope
        scopes[scope] += 1
        current = {**old, "python": sdk, "status": "MATCH"}
        assert model.observation_hash(current) == entry["matchHash"]
        replay.append(current)
        previous.append(old)
    assert scopes == {"Raw": 41, "Caller label": 8, "Declared fields": 1}
    contracts = probes.contracts()
    assert model.classify(replay, contracts, active)["counts"] == {"MATCH": 50}
    assert model.classify(previous, contracts, active)["counts"] == {"REGRESSION": 50}
