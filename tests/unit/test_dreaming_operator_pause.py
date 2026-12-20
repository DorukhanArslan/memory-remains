"""Editing the managed Dreaming declaration must respect an operator's pause."""

import json

import pytest

from equivalence.automation_job_dreaming_inputs import NOW, dreaming_input
from memory_remains.automation import AutomationJob, FileAutomationStore, is_job_due
from memory_remains.consolidation.dreaming_automation import reconcile_dreaming_jobs


def _seed(store, rows):
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(json.dumps({"version": 1, "jobs": rows, "scratch": {}}), encoding="utf-8")


def _jobs(store):
    return json.loads(store.path.read_bytes())["jobs"]


def _settle(store, config):
    reconcile_dreaming_jobs(store, config, now_ms=NOW)
    saved = store.path.read_bytes()
    assert reconcile_dreaming_jobs(store, config, now_ms=NOW + 1) == []
    assert store.path.read_bytes() == saved
    return _jobs(store)


CORE = {"enabled": True, "frequency": "8 2 * * *", "timezone": "UTC"}
SELECTED = {"enabled": True, "frequency": "15 1 * * *", "timezone": "Europe/Istanbul"}
OFF = {"enabled": False}
DEFAULT = {"frequency": "0 3 * * *"}


@pytest.mark.parametrize("enabled", [False, True], ids=["paused", "active"])
@pytest.mark.parametrize("has_next", [False, True], ids=["unscheduled", "scheduled"])
@pytest.mark.parametrize(
    "slot,selected,core,expected",
    [
        ("team", {"dreaming": SELECTED}, OFF, SELECTED),
        ("team", {}, CORE, CORE),
        ("team", {"dreaming": None}, OFF, DEFAULT),
        ("team", {"dreaming": {"enabled": "\u0085false"}}, OFF, DEFAULT),
        (" nOnE ", {"dreaming": OFF}, CORE, CORE),
        ("\ufeffteam ", {"dreaming": {"enabled": "\ufeffFaLsE\u2000"}}, CORE, None),
        ("team", {"dreaming": {"phases": {"deep": {"enabled": "\ufeffFALSE"}}}}, CORE, None),
        ("Team", {"dreaming": SELECTED}, OFF, None),
    ],
    ids=[
        "explicit",
        "fallback",
        "null-owner",
        "next-line-prefix",
        "none",
        "owner-off",
        "deep-off",
        "core-off",
    ],
)
def test_owner_configures_or_removes_the_job_without_overriding_a_pause(
    tmp_path,
    enabled,
    has_next,
    slot,
    selected,
    core,
    expected,
):
    config = {
        "plugins": {
            "slots": {"memory": slot},
            "entries": {
                "team": {"config": selected},
                "memory-core": {"config": {"dreaming": core}},
            },
        }
    }
    store = FileAutomationStore(tmp_path)
    job, ordinary = dreaming_input()["scenarios"][1]["jobs"][::2]
    job["enabled"] = enabled
    if not has_next:
        job["state"].pop("nextRunAtMs")
    _seed(store, [job, ordinary])
    jobs = _settle(store, config)
    if expected is None:
        assert jobs == [ordinary]
        return
    settled, kept = jobs
    assert kept == ordinary
    assert settled["id"] == job["id"] and settled["enabled"] is enabled
    assert settled["schedule"]["expr"] == expected["frequency"]
    assert settled["schedule"].get("tz") == expected.get("timezone")
    assert settled["state"]["scheduleActivatedAtMs"] == NOW
    assert settled["state"]["lastRunAtMs"] == job["state"]["lastRunAtMs"]
    if enabled:
        assert settled["state"]["nextRunAtMs"] > NOW
    else:
        assert "nextRunAtMs" not in settled["state"]
    assert is_job_due(AutomationJob.from_json(settled), NOW + 2 * 86_400_000) is enabled


@pytest.mark.parametrize("has_next", [False, True])
@pytest.mark.parametrize("rename", [False, True])
def test_unchanged_paused_schedule_keeps_the_existing_state(tmp_path, has_next, rename):
    store = FileAutomationStore(tmp_path)
    config = {"dreaming": SELECTED}
    reconcile_dreaming_jobs(store, config, now_ms=NOW - 1)
    (paused,) = _jobs(store)
    paused["enabled"] = False
    if not has_next:
        paused["state"].pop("nextRunAtMs")
    if rename:
        paused["name"] = "Old managed name"
    _seed(store, [paused])
    before = store.path.read_bytes()
    (settled,) = _settle(store, config)
    assert not settled["enabled"]
    assert settled["state"] == paused["state"]
    assert not is_job_due(AutomationJob.from_json(settled), NOW + 2 * 86_400_000)
    if rename:
        assert settled["name"] != paused["name"]
    else:
        assert store.path.read_bytes() == before


def test_paused_job_still_validates_schedule_edits_before_publication(tmp_path):
    store = FileAutomationStore(tmp_path)
    job, ordinary = dreaming_input()["scenarios"][1]["jobs"][::2]
    job["enabled"] = False
    _seed(store, [job, ordinary])
    before = store.path.read_bytes()
    with pytest.raises(ValueError):
        reconcile_dreaming_jobs(store, {"dreaming": {"frequency": "bad cron"}}, now_ms=NOW)
    assert store.path.read_bytes() == before


def test_disabled_schedule_edit_discards_a_pending_occurrence(tmp_path):
    store = FileAutomationStore(tmp_path)
    job = dreaming_input()["scenarios"][1]["jobs"][0]
    job["enabled"] = False
    job["state"].update(
        queuedAtMs=NOW - 1,
        admissionDeferred={"retryAtMs": NOW + 1},
        startupCatchupAtMs=NOW + 2,
        pacedNextRunAtMs=NOW + 3,
        forcePreservedNextRunAtMs=NOW + 4,
    )
    _seed(store, [job])
    (settled,) = _settle(store, {"dreaming": SELECTED})
    assert settled["enabled"] is False
    assert settled["state"] == {
        "scheduleActivatedAtMs": NOW,
        "lastRunAtMs": job["state"]["lastRunAtMs"],
        "lastRunStatus": "ok",
    }


def test_metadata_update_restores_a_missing_next_time_only_for_an_active_job(tmp_path):
    store = FileAutomationStore(tmp_path)
    job = dreaming_input()["scenarios"][1]["jobs"][0]
    job["state"].pop("nextRunAtMs")
    _seed(store, [job])
    (settled,) = _settle(
        store, {"dreaming": {"frequency": job["schedule"]["expr"], "timezone": "UTC"}}
    )
    assert settled["enabled"] is True and settled["state"]["nextRunAtMs"] > NOW
    assert "scheduleActivatedAtMs" not in settled["state"]
