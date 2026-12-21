"""The trusted host controls the diary callback deadline for each managed sweep."""

from contextlib import contextmanager
import json

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.light_phase import LightDreamingOptions
from memory_remains.consolidation.managed_dreaming import (
    DREAMING_EVENT_TEXT,
    DreamingWorkspace,
    ManagedDreamingOptions,
    run_managed_dreaming_turn,
)
from memory_remains.consolidation.policy import DeepDreamingPolicy

NOW = 1_797_076_800_000
FACT = "The cobalt archive stores the approved kestrel inventory for winter."
DIARY = "A cobalt kite above the city."


@contextmanager
def _target(root, owner="workspace-owner"):
    note = root / "memory/2026-12-12.md"
    note.parent.mkdir(parents=True)
    note.write_text(f"# 2026-12-12\n\n- {FACT}\n", encoding="utf-8")
    config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
    with Memory.from_workspace(root, config=config, initialize=False) as memory:
        yield DreamingWorkspace(config, memory.store, (owner,))


def _run(targets, trigger, options, complete, jobs):
    return run_managed_dreaming_turn(
        trigger=trigger, cleaned_body=DREAMING_EVENT_TEXT, workspaces=targets, options=options,
        agent_id="different-owner", complete=complete, submit_narrative=jobs.append, now_ms=lambda: NOW,
    )


@pytest.mark.parametrize("trigger", ["cron", "heartbeat"])
@pytest.mark.parametrize("fallback", [True, False])
@pytest.mark.parametrize("seconds,expected", [
    (None, 60_000), (1, 1_000), (60, 60_000), (180, 180_000), (172_800, 172_800_000),
    (0, 2_147_000_000), (2_147_000, 2_147_000_000), (2_147_001, 2_147_000_000),
])
def test_diary_callback_keeps_owner_and_timeout_on_fallback(tmp_path, trigger, fallback, seconds, expected):
    model = "offline-narrative" if fallback else None
    kwargs = {} if seconds is None else {"narrative_timeout_seconds": seconds}
    options = ManagedDreamingOptions(
        light=LightDreamingOptions(model=model), rem_limit=0,
        policy=DeepDreamingPolicy(min_score=1, min_recall_count=100), **kwargs,
    )
    calls, jobs = [], []

    def complete(request):
        calls.append(request)
        if "model" in request:
            raise RuntimeError("model unavailable")
        return {"text": DIARY}

    with _target(tmp_path) as target:
        result = _run([target], trigger, options, complete, jobs)
        assert result["handled"]
        if trigger == "cron":
            assert len(jobs) == 1 and not calls
            assert jobs[0]() == "completed"
        else:
            assert not jobs
    assert len(calls) == (2 if fallback else 1)
    request = calls[-1]
    assert set(request) == {"message", "agentId", "timeoutMs", "extraSystemPrompt"}
    assert request["agentId"] == "workspace-owner" and request["timeoutMs"] == expected
    assert FACT in request["message"] and "dream diary" in request["extraSystemPrompt"]
    if fallback:
        assert calls[0] == {**request, "model": model}
    assert DIARY in (tmp_path / "DREAMS.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [-1, 1.5, True, False, "180", None])
def test_timeout_is_a_nonnegative_integer(value):
    with pytest.raises(ValueError, match="narrative_timeout_seconds"):
        ManagedDreamingOptions(narrative_timeout_seconds=value)


def test_changing_the_narrative_timeout_keeps_the_deep_consolidation_timeout(tmp_path):
    calls = []

    def complete(request):
        calls.append(request)
        if request["message"].startswith("{"):
            prompt = json.loads(request["message"])
            return {"text": json.dumps({"operations": [
                {"candidateKey": item["key"], "action": "added", "priorEntries": []}
                for item in prompt["candidates"]
            ]})}
        return {"text": DIARY}

    options = ManagedDreamingOptions(
        policy=DeepDreamingPolicy(min_score=0, min_recall_count=0, min_unique_queries=0),
        narrative_timeout_seconds=180, rem_limit=0, model="deep",
    )
    with _target(tmp_path) as target:
        _run([target], "heartbeat", options, complete, [])
    assert [r["timeoutMs"] for r in calls] == [60_000, 180_000]
    assert all(r["agentId"] == "workspace-owner" and r["model"] == "deep" for r in calls)
    assert FACT in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert DIARY in (tmp_path / "DREAMS.md").read_text(encoding="utf-8")


def test_detached_sweeps_keep_their_own_settings_when_run_in_reverse(tmp_path):
    jobs, calls = [], []

    def complete(request):
        calls.append((request["agentId"], request["timeoutMs"]))
        return {"text": DIARY}

    with _target(tmp_path / "first", "first") as first, _target(tmp_path / "second", "second") as second:
        for target, seconds in ((first, 42), (second, 183)):
            options = ManagedDreamingOptions(narrative_timeout_seconds=seconds)
            _run([target], "cron", options, complete, jobs)
        assert len(jobs) == 2 and not calls
        assert [run() for run in reversed(jobs)] == ["completed", "completed"]
    assert calls == [("second", 183_000), ("first", 42_000)]


def test_timeout_does_not_enable_completion_or_invent_an_owner(tmp_path):
    calls, jobs = [], []
    options = ManagedDreamingOptions(narrative_timeout_seconds=180)
    with _target(tmp_path) as target:
        _run([target], "heartbeat", options, None, jobs)
        assert not jobs
        assert "A memory trace surfaced" in (tmp_path / "DREAMS.md").read_text(encoding="utf-8")
    with _target(tmp_path / "other", "") as target:
        run_managed_dreaming_turn(
            trigger="heartbeat", cleaned_body=DREAMING_EVENT_TEXT, workspaces=[target], options=options,
            complete=calls.append, now_ms=lambda: NOW,
        )
        assert not calls
