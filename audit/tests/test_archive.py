"""The first review remains independently readable after future upgrades."""

from collections import Counter

from audit import model, versions
from audit.sources import HERE, digest, read

INITIAL = HERE / "baseline/initial"


def test_historical_dispositions_and_endpoints():
    frozen = read(INITIAL / "mappings.json.gz")
    evidence = read(INITIAL / "evidence.json.gz")
    assert frozen["run"] == evidence["report"]["id"] == evidence["manifest"]["id"]
    assert frozen["references"] == evidence["report"]["refs"]
    assert (
        frozen["references"]["upstream"]["commit"] == evidence["inputRegister"]["acceptedPinCommit"]
    )
    inventories = frozen["endpoints"]
    model.validate_mappings(frozen["mappings"], inventories["upstream"], inventories["python"])
    for side, inv in inventories.items():
        assert (
            sum(bool(s["unit"]) for s in inv["symbols"].values())
            == evidence["report"]["inventory"][side]["units"]
        )
        for m in frozen["mappings"]:
            if m["method"] == "inventory":
                continue
            for key in m[side]:
                endpoint = inv["symbols"][key]
                assert endpoint["signature_hash"] == digest_text(endpoint["signature"])
                assert inv["files"][endpoint["file"]]["dependencyHash"]


def digest_text(value):
    from hashlib import sha256

    return sha256(value.encode()).hexdigest()


def test_archived_outcomes_and_live_tip_are_separate():
    data = read(INITIAL / "evidence.json.gz")
    report = data["report"]
    assert digest(data["observations"]) == report["evidenceHash"]
    assert Counter(t["status"] for t in data["safety"]) == report["safety"]
    runs = {"pin": data["observations"], **data["candidates"]}
    for label, rows in runs.items():
        model.validate_observations(data["inputRegister"], rows, label == "pin")
        measured = model.classify(rows, report["contracts"], data["open"])
        saved = report["classification"] if label == "pin" else report["candidateResults"][label]
        assert all(measured[field] == saved[field] for field in measured)
    for key, expected in report["versionCases"].items():
        a, b = key.split("-")
        assert versions.compare_cases(runs[a], runs[b]) == expected
    later = read(HERE / "baseline/tip.json.gz")
    assert digest(runs["main"]) == later["previousHash"]
    assert digest(later["observations"]) == later["hash"]
    assert later["comparison"] == versions.compare_cases(runs["main"], later["observations"])
    assert later["reference"]["commit"] != report["refs"]["main"]["commit"]
