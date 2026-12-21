"""Check the frozen automatic Dreaming observations without re-running subprocesses."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from audit.automatic import replay

HERE = Path(__file__).resolve().parent
CAPTURE = json.loads((HERE / "observations.json").read_bytes())


def test_driver_and_baseline():
    driver = Path(replay.__file__).read_bytes()
    assert CAPTURE["driverSha256"] == sha256(driver).hexdigest()
    assert CAPTURE["sdk"]["commit"] == "d51d9a60553250748dfba890224b619aa3a6eadd"
    assert CAPTURE["sdk"]["sdkTree"] == "fe7c9774378de322eef4221e96c4cd3450100909"
    assert CAPTURE["input"] == {
        "fact": replay.FACT,
        "queries": list(replay.QUERIES),
        "wake": replay.WAKE,
    }
    assert len(CAPTURE["traces"]) == 7
    assert sum(len(rows) for rows in CAPTURE["traces"].values()) == 19


@pytest.mark.parametrize("name", ["close", "concurrent-1", "concurrent-2", "concurrent-3"])
def test_publication_and_reopen(name):
    batch, reopened = CAPTURE["traces"][name]
    replay.check_state(batch, 12, 1)
    assert batch["promotionEvents"] == 1
    assert batch["recordedQueries"] == sorted(replay.QUERIES)
    assert batch["disk"]["reports"] == {"light": 1, "rem": 1, "deep": 1}
    assert reopened["durableSearchHit"]
    assert reopened["disk"] == batch["disk"]
    if name == "close":
        assert batch["phases"] == replay.COMPLETE
    else:
        assert batch["phasesByHandle"] == [replay.COMPLETE] * 2
        assert batch["observerWarning"]


@pytest.mark.parametrize("name", ["exit", "rem-failure"])
def test_recovery_requires_another_signal(name):
    initial, idle, wake, read = CAPTURE["traces"][name]
    assert initial["exit"] == (replay.ABRUPT if name == "exit" else 0)
    assert initial["phases"] == ([] if name == "exit" else ["light:completed", "rem:failed"])
    assert initial["disk"]["dailySignals"] == int(name == "rem-failure")
    replay.check_state(initial, 12, 0)
    assert not idle["phases"]
    assert idle["disk"] == initial["disk"]
    assert wake["phases"] == replay.COMPLETE
    replay.check_state(wake, 13, 1)
    assert read["durableSearchHit"] and read["disk"] == wake["disk"]
    changed = dict(wake, disk=dict(wake["disk"], durableCopies=2))
    with pytest.raises(ValueError, match="Unexpected promotion"):
        replay.check_state(changed, 13, 1)


def test_index_failure_keeps_the_daily_write():
    failed, idle, wake = CAPTURE["traces"]["index-failure"]
    assert failed["receipt"] == {"action": "appended", "afterWriteError": True}
    assert failed["disk"]["indexedDurableChunks"] is None
    assert not failed["phases"] and not idle["phases"]
    replay.check_state(failed, 0, 0)
    replay.check_state(idle, 0, 0)
    replay.check_state(wake, 1, 0)
    assert wake["phases"] == replay.COMPLETE
    assert wake["disk"]["dailySignals"] == 1
