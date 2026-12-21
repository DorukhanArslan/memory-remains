"""Offline workspace isolation checks for the managed dreaming turn."""

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.managed_dreaming import (
    DREAMING_EVENT_TEXT,
    DreamingWorkspace,
    ManagedDreamingOptions,
    run_managed_dreaming_turn,
)

NOW = 1797076800000
DAY = "2026-12-12"


def workspace(root):
    note = root / f"memory/{DAY}.md"
    note.parent.mkdir(parents=True)
    note.write_text(f"# {DAY}\n\n- The approved winter inventory belongs in the archive.\n",
                    encoding="utf-8")
    config = MemoryConfig(workspace_dir=root, flags=FeatureFlags(vector_search=False))
    memory = Memory.from_workspace(root, config=config, initialize=False)
    return DreamingWorkspace(config, memory.store, ("main",))


def test_malformed_daily_note_only_stops_its_own_workspace(tmp_path):
    first, other = (workspace(tmp_path / name) for name in ("first", "other"))
    local_note = f"memory/{DAY}.md"
    bad = first.config.workspace_dir / local_note
    raw = bad.read_bytes() + b"\xff"
    bad.write_bytes(raw)
    events = []

    run_managed_dreaming_turn(
        trigger="heartbeat", cleaned_body=DREAMING_EVENT_TEXT, workspaces=[first, other],
        now_ms=lambda: NOW, options=ManagedDreamingOptions(storage_mode="inline"),
        on_event=events.append,
    )

    assert bad.read_bytes() == raw
    assert not (first.config.workspace_dir / "DREAMS.md").exists()
    assert "## Light Sleep" in (other.config.workspace_dir / local_note).read_text("utf-8")
    failures = [event["phase"] for event in events if event.get("outcome") == "failed"]
    assert failures == ["light"]
