"""Only the reviewed Python recovery action is an accepted worker difference."""

from copy import deepcopy

from audit import model, pr_gate, probes
from audit.sources import HERE, read
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

BASELINE = HERE / "baseline"
WORKER = "search-unavailable/worker"
CONTRACT = "search-unavailable"


def _worker_pair():
    history = read(BASELINE / "initial/evidence.json.gz")
    original = model.unique(history["observations"])[WORKER]
    target = probes.contracts()[CONTRACT]["symbols"]["python"][0]
    fixture = probes.cases()[CONTRACT]["worker"]
    assert fixture == original["input"]
    current = {**original, "python": probes.observe(CONTRACT, target, fixture)}
    return original, current


def test_worker_approval_is_limited_to_the_two_action_fields():
    decision = model.unique(read(HERE / "deviations.json"))["DEV-SEARCH-007"]
    assert decision["decision"] == "APPROVED"
    assert decision["mappings"] == ["SEARCH-007"]
    assert decision["contracts"] == [CONTRACT]
    assert decision["scope"] == {"case": WORKER, "fields": ["action", "debug.action"]}
    original, current = _worker_pair()
    assert decision["upstream"] == original["upstream"]["action"]
    assert decision["python"] == current["python"]["action"]
    review = model.reviews()["SEARCH-007"]
    assert review["status"] == "INTENTIONAL_DEVIATION"
    assert review["decision"] == "APPROVED"


def test_worker_decision_keeps_the_full_default_mismatch_visible():
    original, current = _worker_pair()
    active = read(BASELINE / "open.json")
    target = probes.contracts()[CONTRACT]["symbols"]["python"][0]
    upstream = original["upstream"]
    compatible = probes.observe(
        CONTRACT, target, original["input"], runtime_identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY
    )
    assert probes.equal(compatible, upstream)
    expected = deepcopy(upstream)
    expected["action"] = expected["debug"]["action"] = (
        "Reopen the memory store or restart the host, then retry memory_search. "
        "A failed search can stay cached for up to one minute in the same process."
    )
    assert probes.equal(current["python"], expected)
    assert not probes.equal(expected, upstream)
    assert model.observation_hash(current) == active[WORKER]

    def classify(row):
        return model.classify([row], probes.contracts(), active)["cases"][WORKER]

    assert classify(current) == "OPEN"
    assert classify(original) == "REGRESSION"
    assert classify({**current, "python": upstream, "status": "MATCH"}) == "RECHECK_RESOLUTION"
    for path in ("action", "debug.action", "warning", "debug.warning"):
        changed = deepcopy(current)
        result = changed["python"]
        if path.startswith("debug."):
            result = result["debug"]
        result[path.split(".")[-1]] += "!"
        assert classify(changed) == "REGRESSION"


def test_parent_gate_rejects_the_original_provider_diagnosis():
    original, current = _worker_pair()
    contracts = {CONTRACT: probes.contracts()[CONTRACT]}
    active = read(BASELINE / "open.json")
    safety = pr_gate.guards.replay()
    parent = {"identity": {"commit": "a" * 40}, "observations": [current], "safety": safety}
    baseline = read(BASELINE / "inputs.json")
    frozen = {name: {WORKER: baseline[name][WORKER]} for name in ("cases", "oracle")}
    known = {WORKER: active[WORKER]}
    change = pr_gate.comparison(parent, [original], safety, frozen, contracts, known)
    assert change["newOrChanged"] == [WORKER]
    assert pr_gate.gate_code(0, "OPEN_FINDINGS", {}, {}, change) == 1
