"""The selected memory plugin owns the complete Dreaming declaration."""

from __future__ import annotations

from copy import deepcopy
import json
from types import MappingProxyType

import pytest

from equivalence.automation_job_dreaming_inputs import NOW, dreaming_input
from memory_remains.automation import FileAutomationStore
from memory_remains.consolidation.dreaming_automation import (
    KEY,
    reconcile_dreaming_jobs,
    repair_dreaming_jobs,
)
from memory_remains.consolidation.policy import resolve_deep_dreaming_policy


CORE = {
    "enabled": False,
    "frequency": "8 2 * * *",
    "timezone": "UTC",
    "phases": {"deep": {"limit": 41}},
}
OWNER = {
    "enabled": True,
    "frequency": "17 4 * * *",
    "timezone": "Europe/Istanbul",
    "phases": {"deep": {"limit": 6, "minScore": 0.4}},
}


def _config(owner, *, slot="custom", core=CORE, plugin_id="custom"):
    return {
        "plugins": {
            "slots": {"memory": slot},
            "entries": {
                plugin_id: {"config": owner},
                "memory-core": {"config": {"dreaming": core}},
            },
        },
        "agents": {"defaults": {"userTimezone": "Asia/Tokyo"}},
    }


def _seed(store, rows):
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(json.dumps({"version": 1, "jobs": rows, "scratch": {}}), encoding="utf-8")


def _jobs(store):
    return json.loads(store.path.read_bytes())["jobs"]


@pytest.mark.parametrize(
    "config,enabled,limit",
    [
        (_config({"dreaming": {"enabled": False}}, core=OWNER), False, 10),
        (_config({"dreaming": {"enabled": "\ufeffFaLsE "}}, core=OWNER), False, 10),
        (_config({"dreaming": OWNER}), True, 6),
        (_config({"dreaming": {"phases": {"deep": {"enabled": False}}}}, core=OWNER), False, 10),
        (
            _config(
                {"dreaming": {"enabled": False, "phases": {"deep": {"enabled": True}}}}, core=OWNER
            ),
            False,
            10,
        ),
        (_config({"dreaming": OWNER}, slot=" \ufeffcustom\t"), True, 6),
        (_config({"dreaming": OWNER}, slot="Custom"), False, 41),
        (_config({"dreaming": OWNER}, slot="missing"), False, 41),
        (_config({"unrelated": True}), False, 41),
        (_config(None), False, 41),
        (_config({"dreaming": {}}), True, 10),
        (_config({"dreaming": None}), True, 10),
        (_config({"dreaming": []}), True, 10),
        (_config({"dreaming": OWNER}, slot="none", plugin_id="none"), False, 41),
        (_config({"dreaming": OWNER}, slot=" NoNe ", plugin_id="NoNe"), False, 41),
        (_config({"dreaming": OWNER}, slot="  ", plugin_id=""), False, 41),
        (_config({"dreaming": OWNER}, slot=None), False, 41),
        (_config({"dreaming": OWNER}, slot=False), False, 41),
        (
            {
                "plugins": {
                    "slots": {"memory": "custom"},
                    "entries": {"custom": {"config": {"dreaming": CORE}}},
                }
            },
            False,
            41,
        ),
        ({"plugins": {"entries": {"memory-core": {"config": {"dreaming": CORE}}}}}, False, 41),
        (
            _config(
                {"dreaming": CORE}, slot="another-memory", plugin_id="another-memory", core=OWNER
            ),
            False,
            41,
        ),
        ({"plugins": {}, "dreaming": CORE}, True, 10),
        ({"dreaming": CORE}, False, 41),
        ({}, True, 10),
    ],
    ids=[
        "owner-off",
        "owner-text-off",
        "owner-on",
        "deep-off",
        "parent-off",
        "trimmed",
        "case-sensitive",
        "missing-owner",
        "missing-settings",
        "malformed-owner",
        "empty-block",
        "null-block",
        "non-record-block",
        "none",
        "mixed-none",
        "blank",
        "null-slot",
        "non-string-slot",
        "no-core",
        "default-slot",
        "another-owner",
        "mixed-root",
        "direct",
        "defaults",
    ],
)
def test_resolve_policy_and_reconcile_the_same_owner(tmp_path, config, enabled, limit):
    original = deepcopy(config)
    policy = resolve_deep_dreaming_policy(config)
    assert (policy.enabled, policy.limit) == (enabled, limit)
    store = FileAutomationStore(tmp_path)
    ordinary = dreaming_input()["scenarios"][0]["jobs"][0]
    _seed(store, [ordinary])
    reconcile_dreaming_jobs(store, config, now_ms=NOW)
    jobs = _jobs(store)
    assert jobs[0] == ordinary
    assert len(jobs) == 1 + int(enabled)
    if enabled:
        assert jobs[1]["declarationKey"] == KEY
        assert f"limit={limit}," in jobs[1]["description"]
    before = store.path.read_bytes()
    assert reconcile_dreaming_jobs(FileAutomationStore(tmp_path), config, now_ms=NOW + 1) == []
    assert store.path.read_bytes() == before and config == original


@pytest.mark.parametrize(
    "owner,expected",
    [
        ({"dreaming": OWNER}, {"kind": "cron", "expr": "17 4 * * *", "tz": "Europe/Istanbul"}),
        (
            {"dreaming": {"enabled": True}},
            {"kind": "cron", "expr": "0 3 * * *", "tz": "Asia/Tokyo"},
        ),
        ({}, {"kind": "cron", "expr": "8 2 * * *", "tz": "UTC"}),
    ],
    ids=["owner-schedule", "agent-timezone", "core-fallback"],
)
def test_schedule_and_thresholds_change_together_on_the_existing_job(tmp_path, owner, expected):
    store = FileAutomationStore(tmp_path)
    reconcile_dreaming_jobs(store, {"dreaming": {"frequency": "20 1 * * *"}}, now_ms=NOW)
    (initial,) = _jobs(store)
    config = _config(owner, core={**CORE, "enabled": True})
    reconcile_dreaming_jobs(store, config, now_ms=NOW + 1)
    (settled,) = _jobs(store)
    assert settled["id"] == initial["id"]
    assert settled["schedule"] == expected
    assert settled["state"]["nextRunAtMs"] != initial["state"]["nextRunAtMs"]
    if owner.get("dreaming") == OWNER:
        assert "minScore=0.400" in settled["description"]
    assert not reconcile_dreaming_jobs(store, config, now_ms=NOW + 2)


@pytest.mark.parametrize("paused", [True, False])
def test_owner_opt_out_retires_only_managed_jobs_even_while_paused(tmp_path, paused):
    store = FileAutomationStore(tmp_path)
    rows = dreaming_input()["scenarios"][1]["jobs"]
    _seed(store, rows)
    config = _config({"dreaming": {"enabled": False}}, core=OWNER)
    reconcile_dreaming_jobs(store, config, now_ms=NOW, scheduler_enabled=not paused)
    assert _jobs(store) == [rows[-1]]
    enabled = _config({"dreaming": OWNER})
    assert reconcile_dreaming_jobs(store, enabled, now_ms=NOW + 1, scheduler_enabled=False) == []
    assert _jobs(store) == [rows[-1]]


@pytest.mark.parametrize("enabled", [False, True])
def test_repair_preview_and_backup_use_the_selected_plugin(tmp_path, enabled):
    store = FileAutomationStore(tmp_path)
    rows = dreaming_input()["scenarios"][-1]["jobs"]
    _seed(store, rows)
    config = _config({"dreaming": {"enabled": enabled}}, core={"enabled": not enabled})
    source = store.path.read_bytes()
    preview = repair_dreaming_jobs(store, config, preview=True)
    assert "Repair 1" in preview["preview"][0]
    assert store.path.read_bytes() == source and not list(store.path.parent.glob("*.bak"))
    result = repair_dreaming_jobs(store, config)
    assert len(result["changes"]) == 1
    (backup,) = store.path.parent.glob("*.bak")
    assert backup.read_bytes() == source
    jobs = _jobs(store)
    assert jobs[-2:] == rows[-2:]
    assert len(jobs) == 2 + int(enabled)
    if enabled:
        assert jobs[0]["id"] == rows[0]["id"] and jobs[0]["declarationKey"] == KEY
    assert not repair_dreaming_jobs(FileAutomationStore(tmp_path), config)["changes"]


def test_nested_read_only_settings_preserve_the_explicit_opt_out():
    def readonly(value):
        return (
            MappingProxyType({k: readonly(v) for k, v in value.items()})
            if isinstance(value, dict)
            else value
        )

    config = readonly(_config({"dreaming": {"enabled": False}}, core=OWNER))
    assert not resolve_deep_dreaming_policy(config).enabled
