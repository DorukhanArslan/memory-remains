"""Compare the registered plugin's lookup order and exact final prefix with the Python hook."""

import asyncio
import json

from equivalence.active_memory import REFERENCE, observation_fingerprint
from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig, runtime
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostKit, SessionState


def _cases():
    baseline = {
        "message": "boarding",
        "summary": "Seat <aisle>",
        "config": {"agents": ["main"]},
        "tools": ["memory_search", "memory_get"],
        "trigger": "user",
        "session": "agent:main:main",
        "history": [{"role": "user", "content": "A flight to Seattle."}],
    }
    for message in ("boarding", "Hello", "What did we decide last time?"):
        for mode in ("escalate", "always", "off"):
            yield {**baseline, "message": message, "config": {"agents": ["main"], "mode": mode}}
    for override in (
        {"message": " "},
        {"config": {}},
        {"config": {"agents": ["other"]}},
        {"config": {"agents": ["main"], "enabled": False}},
        {"trigger": "heartbeat"},
        {"provenance": {"kind": "inter_session"}},
        {"session": "agent:main:chat:group:team"},
        {"session": "agent:main:explicit:owner"},
        {"locked": True},
        {"disabled": True},
        {"tools": []},
        {"tools": ["memory_search"]},
        {"tools": ["memory_get"]},
    ):
        yield {**baseline, **override}


def test_registered_active_memory_hook(tmp_path, run_openclaw_probe, monkeypatch):
    rows = list(_cases())
    (tmp_path / "hook-inputs.json").write_text(json.dumps(rows))
    run_openclaw_probe(
        tmp_path,
        "extensions/active-memory",
        "openclaw_active_hook.probe.ts",
        ACTIVE_HOOK_DIR=str(tmp_path),
    )
    expected = json.loads((tmp_path / "hook-outputs.json").read_text())

    root = tmp_path / "workspace"
    root.mkdir()
    (root / "MEMORY.md").write_text("Choose an aisle seat. <!-- trigger: boarding -->\n")
    config = MemoryConfig(
        root, flags=FeatureFlags(vector_search=False, temporal_decay=False), session_search=False
    )
    lookup = runtime.local_trigger_candidates
    calls = []

    def record_lookup(memory, query, projects):
        calls.append(["search", query])
        return lookup(memory, query, projects)

    monkeypatch.setattr(runtime, "local_trigger_candidates", record_lookup)

    async def helper(request):
        calls.append(["helper", request.query, request.search_query, list(request.tools)])
        result = await request.call_tool("memory_get", {"path": "MEMORY.md"})
        assert "aisle" in result["text"]
        return "Seat <aisle>"

    with HostKit.open(root, config=config, seed_bootstrap=False) as kit:
        for i, (row, reference) in enumerate(zip(rows, expected, strict=True)):
            calls.clear()
            active = ActiveMemory(
                kit, config=ActiveMemoryConfig.from_mapping(row["config"]), recall_agent=helper
            )
            session = SessionState(
                row["session"], "fixture", entry={"modelSelectionLocked": row.get("locked", False)}
            )
            outcome = asyncio.run(
                active.prepare_turn(
                    row["message"],
                    session=session,
                    history=row["history"],
                    allowed_tools=row["tools"],
                    trigger=row["trigger"],
                    input_provenance=row.get("provenance"),
                    session_enabled=not row.get("disabled", False),
                )
            )
            assert [calls, outcome.prepend_context] == reference, f"Hook fixture {i} differs"
    baseline = json.loads(REFERENCE.read_bytes())["observations"]["registeredHook"]
    assert observation_fingerprint(expected) == baseline
