from pathlib import Path

from examples.langgraph_recall import build_graph, main
from memory_remains import Memory


def test_demo_reopens_with_one_cited_directive(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for _ in range(2):
        main()
        output = capsys.readouterr().out
        assert output.count("Use metric units.") == 1
        assert "Source: USER.md#L3-L4" in output
    notes = (tmp_path / "agent-memory" / "USER.md").read_text(encoding="utf-8")
    assert notes.count("Use metric units.") == 1


def test_recall_replaces_previous_context_even_on_a_miss(tmp_path: Path):
    with Memory.from_workspace(tmp_path) as memory:
        memory.curator().add_memory_entry("Schedule", "Keep mornings free.")
        graph = build_graph(memory)
        found = graph.invoke({"query": "mornings"})
        assert "Keep mornings free." in found["context"][0]
        assert "Source: MEMORY.md#L" in found["context"][0]
        missing = graph.invoke({**found, "query": "unrelated"})
        assert missing["context"] == []
