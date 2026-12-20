"""Search result caps across argument preparation, dispatch and settled recall."""

import json

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.store import recall_store_path
from memory_remains.host import HostKit, SessionState
from memory_remains.tools.memory_search import MemorySearchToolContext
from memory_remains.tools.search_factory import (
    create_memory_search_tool,
    prepare_memory_search_arguments,
)

NOW = 1_794_182_400_000
SESSION = SessionState.new(session_key="agent:main:dm:fixture", session_id="fixture")


@pytest.mark.parametrize("value", [0, -1, 1.5, "3", None, False])
def test_first_present_count_reaches_schema_validation_unchanged(value):
    for caps in (
        {"limit": value},
        {"limit": 10, "max_results": value},
        {"limit": 10, "max_results": 3, "maxResults": value},
    ):
        args = {"query": "cedar", "min_score": 0, **caps}
        prepared = prepare_memory_search_arguments(args)
        assert prepared == {"query": "cedar", "minScore": 0, "maxResults": value}
        assert type(prepared["maxResults"]) is type(value)
        assert args == {"query": "cedar", "min_score": 0, **caps}


@pytest.fixture
def notes(tmp_path):
    folder = tmp_path / "memory"
    folder.mkdir()
    for name in ("a.md", "b.md", "c.md"):
        (folder / name).write_text("cedar", encoding="utf-8")
    return MemoryConfig(tmp_path, session_search=False)


@pytest.mark.parametrize(
    ("caps", "value", "count"),
    [
        ({"limit": 1}, 1, 1),
        ({"limit": 1, "max_results": 2}, 2, 2),
        ({"limit": 3, "max_results": 2, "maxResults": 1}, 1, 1),
        ({"maxResults": 1, "limit": 0}, 1, 1),
        # The raw numeric reader accepts decimal text and treats null as omitted.
        ({"limit": "1"}, "1", 1),
        ({"limit": None}, None, 3),
        ({"limit": 1, "max_results": None}, None, 3),
        ({"limit": 1, "max_results": 2, "maxResults": None}, None, 3),
    ],
)
def test_search_caps_match_the_canonical_tool_reply_after_reopen(notes, caps, value, count):
    args = {"query": "cedar", **caps}
    canonical = {"query": "cedar", "maxResults": value}
    for _ in range(2):
        with HostKit.open(notes.workspace_dir, config=notes, now_ms=lambda: NOW) as kit:
            tool = create_memory_search_tool(
                notes, kit.memory.store, agent_session_key=SESSION.session_key,
                context=MemorySearchToolContext(clock=lambda: NOW), dreaming_enabled=False,
            )
            assert tool.parameters["additionalProperties"] is False
            assert "limit" not in tool.parameters["properties"]
            expected = tool.execute("canonical", canonical)
            prepared = tool.prepare_arguments(args)
            actual = tool.execute("alias", prepared)
            assert actual == expected
            assert json.loads(actual["content"][0]["text"]) == actual["details"]
            for raw in (args, json.dumps(args)):
                assert kit.dispatch("memory_search", raw, session=SESSION) == expected["details"]
            assert prepared == canonical
            hits = actual["details"]["results"]
            assert len(hits) == count
            assert hits[0]["citation"] == "memory/a.md#L1"
            assert hits[0]["snippet"] == "cedar\n\nSource: memory/a.md#L1"
            assert args == {"query": "cedar", **caps}


@pytest.mark.parametrize("value", [0, -1, 1.5, "many", False])
def test_invalid_count_fails_dispatch_even_with_valid_lower_priority_caps(notes, value):
    with HostKit.open(notes.workspace_dir, config=notes) as kit:
        for caps in (
            {"limit": value},
            {"max_results": value, "limit": 1},
            {"maxResults": value, "max_results": 2, "limit": 1},
        ):
            assert kit.dispatch("memory_search", {"query": "cedar", **caps}, session=SESSION) == {
                "status": "error", "tool": "memory_search",
                "error": "maxResults must be a positive integer",
            }


def test_limit_only_records_surfaced_daily_notes(tmp_path):
    folder = tmp_path / "memory"
    folder.mkdir()
    for day in ("2026-11-08", "2026-11-09"):
        (folder / f"{day}.md").write_text("Cedar tea is the saved preference.\n", encoding="utf-8")
    with HostKit.open(tmp_path, dreaming_enabled=True, now_ms=lambda: NOW) as kit:
        result = kit.dispatch("memory_search", {"query": "cedar", "limit": 1}, session=SESSION)
    entries = json.loads(recall_store_path(tmp_path).read_text(encoding="utf-8"))["entries"]
    entry, = entries.values()
    hit, = result["results"]
    assert entry["path"] == hit["path"]
    assert entry["recallCount"] == 1
