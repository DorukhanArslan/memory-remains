"""SEARCH-020 uses live SDK searches at the recorded publication boundaries."""

from copy import deepcopy
import json
import sys

import pytest

from audit.reviews import replay_reopen
from audit.sources import HERE, read


@pytest.fixture(scope="module")
def observed():
    return read(HERE / "reviews/evidence/reopen.json"), replay_reopen.sdk()


def test_reopened_search_pending_refused_and_recovered(observed):
    results = replay_reopen.check(*observed)
    assert results["fullResultMatches"] == 21
    assert results["exactBarrierMatches"] == 9
    assert results["allPhaseEnvelopeMatches"] == 18
    assert set(results["diagnosticDifferences"]) == {
        "reopenedUnchanged/witness",
        "reopenedUnchanged/before",
        "reopenedUnchanged/after",
    }


@pytest.mark.parametrize("stage", ["first", "reopenedUnchanged", "completed"])
def test_missing_synchronous_queries_cannot_pass(observed, stage):
    capture, samples = deepcopy(observed)
    del samples["synchronous"][stage]["queries"]
    with pytest.raises(AssertionError, match=stage):
        replay_reopen.check(capture, samples)


def test_previous_report_cannot_override_fresh_sdk_evidence(
    observed, tmp_path, monkeypatch, capsys
):
    capture, samples = observed
    report = tmp_path / "previous.json"
    report.write_text(
        json.dumps(
            {
                **capture,
                "sdkCommit": "old",
                "checks": {},
                "nativeReplayed": True,
                "sdk": {},
            }
        )
    )
    monkeypatch.setattr(sys, "argv", ["replay_reopen", "--pin", str(report)])

    def fresh_checkout(root, command, ref, *args):
        if command == "status":
            return ""
        return {"HEAD": "current-commit", "HEAD:memory_remains": "current-tree"}[ref]

    monkeypatch.setattr(replay_reopen, "git", fresh_checkout)
    monkeypatch.setattr(replay_reopen, "sdk", lambda: samples)
    replay_reopen.main()
    result = json.loads(capsys.readouterr().out)
    assert result["sdkCommit"] == "current-commit"
    assert result["sdkTree"] == "current-tree"
    assert result["nativeReplayed"] is False
    assert result["checks"]["exactBarrierMatches"] == 9
    assert result["sdk"] == samples
