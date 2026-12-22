"""Session-derived recall uses the host's ledger without changing the search reply."""

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.store import read_recall_store, recall_store_path
from memory_remains.host import HostKit, SessionState
from memory_remains.live import SubjectConsolidation, SubjectMemory
from memory_remains.tools.memory_search import MemorySearchToolContext
from memory_remains.tools.search_factory import create_memory_search_tool

NOW = 1_794_614_400_000
NOTE = "memory/2026-11-13.md"
SOURCE = {"agentId": "main", "sessionId": "original", "sessionKey": "agent:main:direct:author"}


def _open(tmp_path, monkeypatch, ledger, *, agent="main", dreaming=False, on_event=None):
    root = tmp_path / "workspace"
    (root / "memory").mkdir(parents=True)
    (root / NOTE).write_text("- Prefer cedar shelves.\n")
    config = MemoryConfig(
        root, citation_mode="on", search_min_score=0,
        flags=FeatureFlags(vector_search=False, temporal_decay=False, subject_promotion=True),
    )
    memory = Memory.from_workspace(
        root, config=config, initialize=False,
        revision_fence=ledger.revision_fence(agent) if ledger is not None else None,
        dreaming=dreaming, on_event=on_event,
    )
    search = memory.store.search

    def annotated(*args, **kwargs):
        return [{**hit.to_payload(), "sessionOrigin": dict(SOURCE)} for hit in search(*args, **kwargs)]

    monkeypatch.setattr(memory.store, "search", annotated)
    return memory


def _record(memory, host, events, **options):
    if host == "subject":
        subject = SubjectMemory(subject_id="reader", memory=memory)
        hits = memory.search("cedar")["results"]
        count = SubjectConsolidation(subject).record_recalls(
            "cedar", hits, now_ms=NOW, on_event=events.append,
        )
        assert count == len(events)
    else:
        tool = create_memory_search_tool(
            memory.config, memory.store, agent_session_key="agent:main:direct:reader",
            context=MemorySearchToolContext(clock=lambda: NOW), on_event=events.append, **options,
        )
        hits = tool.execute("read", {"query": "cedar"})["details"]["results"]
        tool.wait_for_recalls(timeout=5)
    assert [hit["path"] for hit in hits] == [NOTE]
    assert "Prefer cedar shelves." in hits[0]["snippet"]


def _assert_recorded(memory, ledger, events):
    assert [event["type"] for event in events] == ["memory.recall.recorded"]
    entries = read_recall_store(recall_store_path(memory.workspace.root), NOW)["entries"]
    row, = ledger.list("main")
    assert row.session_id == SOURCE["sessionId"] and row.session_key == SOURCE["sessionKey"]
    assert list(entries) == [row.entry_key]
    assert entries[row.entry_key]["snippet"] == "- Prefer cedar shelves."


@pytest.mark.parametrize("host", ["tool", "subject"])
@pytest.mark.parametrize("source", ["unbound", "forgotten", "live"])
def test_host_recall_respects_the_bound_store_ledger(tmp_path, monkeypatch, host, source):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "separate.sqlite")
    if source == "forgotten":
        ledger.record_session_tombstones("main", ["original"], created_at=NOW)
    events = []
    with _open(tmp_path, monkeypatch, None if source == "unbound" else ledger) as memory:
        _record(memory, host, events)
        if source == "live":
            _assert_recorded(memory, ledger, events)
        else:
            assert events == [] and ledger.list("main") == []
            assert not recall_store_path(memory.workspace.root).exists()


@pytest.mark.parametrize("forgotten_in", ["explicit", "fence"])
def test_tool_prefers_an_explicit_ledger_over_the_store_fence(tmp_path, monkeypatch, forgotten_in):
    fence = MemoryEntryOriginLedger(lambda _: tmp_path / "fence.sqlite")
    explicit = MemoryEntryOriginLedger(lambda _: tmp_path / "explicit.sqlite")
    denied = explicit if forgotten_in == "explicit" else fence
    denied.record_session_tombstones("main", ["original"], created_at=NOW)
    events = []
    with _open(tmp_path, monkeypatch, fence) as memory:
        _record(memory, "tool", events, recall_origins=explicit)
        assert fence.list("main") == []
        if forgotten_in == "explicit":
            assert events == [] and explicit.list("main") == []
            assert not recall_store_path(memory.workspace.root).exists()
        else:
            _assert_recorded(memory, explicit, events)


@pytest.mark.parametrize("host", ["kit", "automatic"])
def test_host_cannot_reuse_another_agents_fence_for_session_recall(tmp_path, monkeypatch, host):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "foreign.sqlite")
    events = []
    with _open(tmp_path, monkeypatch, ledger, agent="other", dreaming=host == "automatic",
               on_event=events.append) as memory:
        if host == "kit":
            kit = HostKit(memory, now_ms=lambda: NOW, dreaming_enabled=True, on_event=events.append)
            session = SessionState.new(session_key="agent:main:direct:reader", session_id="reader")
            result = kit.dispatch("memory_search", {"query": "cedar"}, session=session)
        else:
            result = memory.search("cedar")
        assert [hit["path"] for hit in result["results"]] == [NOTE]
        assert not events and not ledger.list("main")
        assert not recall_store_path(memory.workspace.root).exists()
