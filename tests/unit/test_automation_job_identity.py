"""Compare and save exactly the automation jobs whose identities were checked."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import pytest

from memory_remains.automation import AutomationJob, AutomationJobConflictError, FileAutomationStore
from memory_remains.heartbeat_migration import migrate_heartbeat_tasks
from memory_remains.heartbeat_retirement import retire_heartbeat

NOW = 2_000_000_000_000
SOURCE = """# Instructions
tasks:
  - name: inbox
    interval: 1h
    prompt: Check the inbox
  - name: calendar
    interval: 2h
    prompt: Check the calendar
"""


def _job(name="first", key=None, agent="main"):
    return AutomationJob(name, name, agent, 60_000, name, declaration_key=key)


def test_migrated_secondary_tasks_are_independently_editable(tmp_path):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    result = retire_heartbeat(store, agent_id="research", now_ms=NOW)
    assert not result.warnings and len(result.jobs) == 3
    inbox = next(job for job in result.jobs if job.name == "inbox")
    assert inbox.declaration_key is None and inbox.session_target == "session:agent:research:main"
    updated = replace(inbox, agent_turn={**inbox.agent_turn, "message": "Check primary inbox"})
    store.save_jobs([updated], expected_jobs=[(inbox, updated)])
    reopened = FileAutomationStore(tmp_path)
    assert reopened.list_jobs() == [updated if job == inbox else job for job in result.jobs]
    assert not retire_heartbeat(reopened, agent_id="research", now_ms=NOW + 1).changes


@pytest.mark.parametrize("declared", [True, False])
@pytest.mark.parametrize("new", [True, False])
@pytest.mark.parametrize("agent", ["main", "research"])
def test_an_unrelated_job_does_not_block_a_guarded_save(tmp_path, declared, new, agent):
    store = FileAutomationStore(tmp_path)
    first, other = _job(key="first" if declared else None), _job("second", agent=agent)
    store.save_jobs([other] if new else [other, first])
    edited = replace(first, name="Renamed", every_ms="30000.75")
    store.save_jobs([edited], expected_jobs=[(None if new else first, edited)])
    assert store.list_jobs() == [other, replace(edited, every_ms=30000)]


@pytest.mark.parametrize("key", [None, "task"])
@pytest.mark.parametrize("agent", ["main", "research"])
@pytest.mark.parametrize("case", ["other-id", "unused-id", "other-owner", "renamed-key", "other-write", "extra-write",
                                   "extra-copy", "missing-write", "remove", "different-write", "stale"])
def test_bad_guard_does_not_commit_jobs_or_scratch(tmp_path, key, agent, case):
    store = FileAutomationStore(tmp_path)
    first, other = _job(key=key), _job("other", "sibling", agent)
    store.save_jobs([first, other])
    store.write_scratch("main", "Retain", now_ms=NOW)
    edit = replace(first, name="Edited")
    proposed = {
        "other-id": replace(edit, id=other.id),
        "unused-id": replace(edit, id="missing"),
        "other-owner": replace(edit, agent_id="new-agent"),
        "renamed-key": replace(edit, declaration_key="changed"),
    }.get(case, edit)
    extra = replace(other, name="Wrong")
    writes = {"other-write": [extra], "extra-write": [edit, extra], "extra-copy": [edit, edit],
              "missing-write": [], "different-write": [replace(edit, text="Changed")]}.get(case, [proposed])
    if case == "stale":
        FileAutomationStore(tmp_path).save_jobs([replace(first, description="Newer")])
    before = store.path.read_bytes()
    with pytest.raises(AutomationJobConflictError):
        store.save_jobs(
            writes, expected_jobs=[(first, proposed)], remove=[first.id] if case == "remove" else [],
            scratch_agent_id="main", scratch_content="Do not commit",
            scratch_expected_revision=store.read_scratch("main").current_revision, now_ms=NOW + 2,
        )
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("case", ["absent-agent", "stored-agent", "stored-key"])
def test_guard_checks_the_persisted_owner_and_declaration(tmp_path, case):
    store = FileAutomationStore(tmp_path)
    first = _job(agent="research")
    store.save_jobs([first])
    proposed = {
        "absent-agent": replace(first, has_agent_id=False),
        "stored-agent": replace(first, has_agent_id=False, options={"agentId": "another"}),
        "stored-key": replace(first, options={"declarationKey": "another"}),
    }[case]
    before = store.path.read_bytes()
    with pytest.raises(AutomationJobConflictError):
        store.save_jobs([proposed], expected_jobs=[(first, proposed)])
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("case", ["stored-id", "stored-key", "proposed-id", "proposed-key", "unknown-payload"])
def test_ambiguous_identities_refuse_the_whole_batch(tmp_path, case):
    store = FileAutomationStore(tmp_path)
    first = _job(key="first")
    second = _job("second", "second")
    store.save_jobs([first])
    if case.startswith("stored") or case == "unknown-payload":
        doc = json.loads(store.path.read_text())
        if case == "unknown-payload":
            doc["jobs"][0]["payload"]["kind"] = "opaque"
        else:
            extra = replace(second, id=first.id) if case == "stored-id" else replace(second, declaration_key="first")
            doc["jobs"].append(extra.to_json())
        store.path.write_text(json.dumps(doc))
    if case == "proposed-id":
        second = replace(second, id="new")
    if case == "proposed-key":
        second = replace(second, declaration_key="new")
    third = _job("new", "new")
    changed = replace(first, text="new text")
    before = store.path.read_bytes()
    with pytest.raises(AutomationJobConflictError):
        store.save_jobs([changed, second, third], expected_jobs=[(first, changed), (None, second), (None, third)])
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("key", [None, "one"])
def test_concurrent_updates_check_the_prior_snapshot_under_the_store_lock(tmp_path, key):
    store = FileAutomationStore(tmp_path)
    original, other = _job(key=key), _job("other")
    store.save_jobs([original, other])

    def write(name):
        edited = replace(original, name=name)
        try:
            FileAutomationStore(tmp_path).save_jobs([edited], expected_jobs=[(original, edited)])
        except AutomationJobConflictError:
            return None
        return edited

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ["A", "B"]))
    winner, = [result for result in results if result is not None]
    assert store.list_jobs() == [winner, other]


def test_unchanged_task_snapshots_remain_conditions_on_scratch_only_commit(tmp_path):
    store = FileAutomationStore(tmp_path)
    store.write_scratch("main", SOURCE, now_ms=NOW)
    initial = migrate_heartbeat_tasks(store, now_ms=NOW)
    assert initial.changes and len(initial.jobs) == 2
    store.write_scratch("main", SOURCE, now_ms=NOW + 1)
    rerun = migrate_heartbeat_tasks(store, now_ms=NOW + 2)
    assert rerun.changes and not rerun.warnings
    assert store.list_jobs() == list(initial.jobs)
    assert "tasks:" not in store.read_scratch("main").content


@pytest.mark.parametrize("key", [None, "declared"])
@pytest.mark.parametrize("scratch", [False, True])
@pytest.mark.parametrize("change", ["boolean", "schedule", "payload", "missing", "typed-write"])
def test_lossy_comparison_does_not_replace_new_raw_values(tmp_path, key, scratch, change):
    store = FileAutomationStore(tmp_path)
    initial = replace(_job(key=key), options={"policy": {"flags": [True, "retained"]}})
    store.save_jobs([initial])
    store.write_scratch("main", "Keep", now_ms=NOW)
    edited = replace(initial, name="New name")
    actual = edited
    doc = json.loads(store.path.read_text())
    row, = doc["jobs"]
    if change == "boolean":
        row["policy"]["flags"][0] = 1
    elif change == "typed-write":
        actual = replace(edited, options={"policy": {"flags": [1, "retained"]}})
    elif change == "missing":
        del row["enabled"]
    else:
        row[change]["extra"] = "future field"
    store.path.write_text(json.dumps(doc))
    before = store.path.read_bytes()
    args = {"scratch_agent_id": "main", "scratch_content": "New"} if scratch else {}
    with pytest.raises(AutomationJobConflictError):
        store.save_jobs([actual], expected_jobs=[(initial, edited)], **args)
    assert store.path.read_bytes() == before


def test_field_order_and_equal_json_numbers_do_not_prevent_a_guarded_update(tmp_path):
    store = FileAutomationStore(tmp_path)
    previous = replace(_job(), options={"policy": {"ratio": 1.0, "enabled": True}})
    store.save_jobs([previous])
    document = json.loads(store.path.read_text())
    store.path.write_text(json.dumps(document, sort_keys=True))
    changed = replace(previous, description="changed")
    store.save_jobs([changed], expected_jobs=[(previous, changed)])
    assert store.list_jobs() == [changed]


@pytest.mark.parametrize("agent", ["main", "research"])
@pytest.mark.parametrize("kind", ["system", "explicit", "unrecognized"])
def test_session_job_edit_cannot_leave_an_unrunnable_payload(tmp_path, agent, kind):
    store = FileAutomationStore(tmp_path)
    (tmp_path / "HEARTBEAT.md").write_text(SOURCE)
    result = retire_heartbeat(store, agent_id=agent, now_ms=NOW)
    original = next(job for job in result.jobs if job.name == "inbox")
    payload = {
        "system": None,
        "explicit": {"kind": "systemEvent", "text": "Priority"},
        "unrecognized": {"kind": "unknown", "message": "Priority"},
    }[kind]
    changed = replace(original, agent_turn=payload, text="Priority")
    before = store.path.read_bytes()
    with pytest.raises(AutomationJobConflictError):
        store.save_jobs([changed], expected_jobs=[(original, changed)])
    assert store.path.read_bytes() == before
    assert original in FileAutomationStore(tmp_path).list_jobs()
