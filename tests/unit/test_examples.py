import asyncio
import json
import re
import sys
import textwrap
from pathlib import Path

import examples.basic_usage as basic_usage
import examples.host_session_lifecycle as host_session_lifecycle
import examples.live_streaming as live_streaming
import examples.local_memory as local_memory
import examples.quickstart as quickstart
from memory_remains import TurnUsage
from memory_remains.live import LiveIdentityStore


class _FakeProvider:
    # Stands in for OpenAICompatibleEmbeddingProvider (EmbeddingProvider protocol).
    provider_id = "openai-compatible"

    def __init__(self, *, api_key, base_url, model):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model

    def embed_query(self, text):
        return [0.1, 0.2]

    def embed_documents(self, texts):
        return [[0.1, 0.2] for _ in texts]


def test_basic_usage_builds_memory_from_environment(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setattr(basic_usage, "OpenAICompatibleEmbeddingProvider", _FakeProvider)

    memory = basic_usage.build_memory(tmp_path)

    assert memory.workspace.root == tmp_path
    assert (tmp_path / "MEMORY.md").exists()
    assert (tmp_path / "memory").is_dir()
    assert memory.store.embeddings.api_key == "sk-test"
    assert memory.store.embeddings.base_url == "https://example.test/v1"
    assert memory.store.embeddings.model == "text-embedding-3-small"


def test_basic_usage_requires_openai_api_key(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    try:
        basic_usage.build_memory(tmp_path)
    except RuntimeError as exc:
        assert "OPENAI_API_KEY" in str(exc)
    else:
        raise AssertionError("expected OPENAI_API_KEY error")


def test_live_streaming_example_emits_tts_sentences(tmp_path: Path):
    live_streaming.seed_identity(tmp_path)

    sentences = asyncio.run(live_streaming.run_live_turn(tmp_path))

    assert sentences == [
        "Tabii, yardimci olayim.",
        "Once kimliginizi dogrulayalim.",
    ]
    assert (tmp_path / "trace" / "session_456.jsonl").exists()


def test_live_streaming_example_seeds_the_default_layout(tmp_path: Path):
    live_streaming.seed_identity(tmp_path)

    identity = LiveIdentityStore(tmp_path, required_files=["AGENTS.md"]).load()
    prompt = identity.to_prompt_section()

    assert not (tmp_path / "BOOTSTRAP.md").exists()
    assert not (tmp_path / "PROACTIVE_PREFERENCES.md").exists()
    assert [Path(path).name for path, _ in identity.sections] == ["AGENTS.md", "SOUL.md"]
    assert "[MISSING]" not in prompt
    assert "Bootstrap Pending" not in prompt


def test_live_streaming_example_records_session_summary(tmp_path: Path):
    memory_path = asyncio.run(live_streaming.record_session_summary(tmp_path))

    assert memory_path.startswith("memory/")
    memory_file = tmp_path / "subjects" / "subj_123" / memory_path
    assert "evening delivery" in memory_file.read_text(encoding="utf-8")


class _StubLLM:
    # Stands in for quickstart.call_my_llm: each chat turn makes one memory_search call and
    # reports a prompt past the default window's 176,000-token flush threshold; the flush run
    # writes one fact to the target its prompt names, as a model would.
    FACT = "- The project codename is velvetkiwi."

    def __init__(self, stdout_so_far):
        self.stdout_so_far = stdout_so_far
        self.turns = []
        self.searches = []
        self.flush_runs = []
        self.printed_before_flush = []
        self.writes = []

    def __call__(self, messages, tools, run_tool):
        names = [tool["name"] for tool in tools]
        if names == ["write"]:
            self.flush_runs.append(list(messages))
            self.printed_before_flush.append(self.stdout_so_far())
            target = re.search(r"memory/\d{4}-\d{2}-\d{2}\.md", messages[-1]["content"])[0]
            arguments = json.dumps({"path": target, "content": self.FACT})
            self.writes.append(run_tool("write", arguments))
            return "NO_REPLY", TurnUsage(None)
        self.turns.append((list(messages), names))
        self.searches.append(run_tool("memory_search", {"query": "velvetkiwi codename"}))
        return f"reply {len(self.turns)}", TurnUsage(180_000, 20)


def test_quickstart_runs_the_memory_tools_and_the_flush(tmp_path: Path, monkeypatch, capsys):
    open_kit = quickstart.HostKit.open

    def open_with_clock(*args, **options):
        options["now_ms"] = lambda: 1_790_375_400_000
        return open_kit(*args, **options)

    monkeypatch.setattr(quickstart.HostKit, "open", open_with_clock)
    printed = []

    def stdout_so_far():
        printed.extend(capsys.readouterr().out.splitlines())
        return list(printed)

    llm = _StubLLM(stdout_so_far)
    lines = iter(["Our codename is velvetkiwi.", "What is our codename?", ""])
    monkeypatch.setattr(quickstart, "call_my_llm", llm)
    monkeypatch.setattr("builtins.input", lambda prompt: next(lines))
    monkeypatch.chdir(tmp_path)

    quickstart.main()

    (first_messages, names), (second_messages, _) = llm.turns
    assert names[:2] == ["memory_search", "memory_get"]
    assert first_messages[0]["role"] == "system"
    assert first_messages[0]["content"].startswith("## Memory Recall")
    assert first_messages[1:] == [{"role": "user", "content": "Our codename is velvetkiwi."}]
    assert [message["content"] for message in second_messages[1:]] == [
        "Our codename is velvetkiwi.",
        "reply 1",
        "What is our codename?",
    ]
    # Turn 1 finds nothing; its flush appends the fact, which turn 2's search finds.
    empty = {
        "results": [], "provider": "none", "citations": "auto",
        "debug": {
            "backend": "builtin", "effectiveMode": "n/a", "managerMs": 0, "searchMs": 0,
            "hits": 0, "candidateHits": 0, "withheldHits": 0,
            "searchWindow": 200, "toolMs": 0, "outsideSearchMs": 0,
        },
    }
    assert llm.searches[0] == empty
    (write,) = llm.writes
    target = write["path"]
    assert write == {
        "status": "ok",
        "tool": "write",
        "path": target,
        "action": "appended",
        "text": f"Appended content to {target}.",
        "content": [{"type": "text", "text": f"Appended content to {target}."}],
        "details": {"changed": True},
    }
    assert (tmp_path / "my-agent-app" / target).read_text(encoding="utf-8") == llm.FACT
    (hit,) = llm.searches[1]["results"]
    assert (hit["path"], hit["startLine"]) == (target, 1)
    assert hit["citation"] == f"{target}#L1"
    assert llm.FACT in hit["snippet"]
    # One flush run over turn 1's text: complete() stamped the compaction cycle and the loop
    # kept that state, so turn 2, past the threshold too, reads already_flushed.
    (flush_messages,) = llm.flush_runs
    roles = [message["role"] for message in flush_messages]
    assert roles == ["system", "user", "assistant", "user"]
    assert flush_messages[-1]["content"].startswith("Pre-compaction memory flush.")
    # The reply is delivered before the flush runs (upstream order); the flush run's reply never.
    assert llm.printed_before_flush == [["reply 1"]]
    assert stdout_so_far() == ["reply 1", "reply 2"]


def test_readme_quickstart_saves_and_recalls_without_a_provider(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code = _python_block("README.md", "Quickstart")
    for action in ("added", "unchanged"):
        namespace = {}
        exec(code, namespace)
        assert namespace["write"].action == action
        assert namespace["memory"].store.embeddings is None
        assert capsys.readouterr().out == "- Use metric units.\n\nSource: USER.md#L3-L4\n"
    assert (tmp_path / "agent-memory/USER.md").read_text().count("Use metric units.") == 1


def test_local_memory_commands(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def run(action, text):
        monkeypatch.setattr(sys, "argv", ["local_memory.py", action, text])
        local_memory.main()
        return capsys.readouterr().out.strip()

    assert run("recall", "metric") == "No matches."
    assert run("remember", "Use metric units.") == "added"
    assert run("remember", "Use metric units.") == "unchanged"
    assert run("recall", "metric") == "- Use metric units.\n\nSource: USER.md#L3-L4"


def test_usage_saves_three_kinds_of_notes_and_reads_citations(tmp_path: Path, monkeypatch, capsys):
    code = _python_block("docs/usage.md", "Write three kinds of notes")
    monkeypatch.chdir(tmp_path)
    namespace = {"__name__": "__main__"}

    exec(code, namespace)

    memory = namespace["reopened"]
    assert memory.store.flags.vector_search is False
    assert memory.store.embeddings is None
    (decision,) = namespace["result"]["results"]
    (preference,) = memory.search("replies")["results"]
    (event,) = memory.search("draft")["results"]
    assert decision["path"] == "MEMORY.md"
    assert preference["path"] == "USER.md"
    assert re.fullmatch(r"memory/\d{4}-\d{2}-\d{2}\.md", event["path"])
    for hit, expected in (
        (decision, "I keep mornings free for focused work."),
        (preference, "Keep replies short."),
        (event, "Finished the first draft."),
    ):
        start, end = hit["startLine"], hit["endLine"]
        assert hit["citation"] == f"{hit['path']}#L{start}-L{end}"
        assert expected in hit["snippet"]
        assert hit["citation"] in hit["snippet"]
        lines = (memory.workspace.root / hit["path"]).read_text(encoding="utf-8").splitlines()
        assert expected in "\n".join(lines[start - 1:end])

    assert decision["citation"] == "MEMORY.md#L7-L10"
    assert event["citation"] == f"{event['path']}#L1-L2"
    assert capsys.readouterr().out.strip() == decision["snippet"]

    exec(_python_block("docs/usage.md", "Read a citation"), namespace)
    output = capsys.readouterr().out
    assert "I keep mornings free for focused work." in output
    assert decision["citation"] in output

    exec(_python_block("docs/usage.md", "Preview a session deletion"), namespace)
    assert namespace["preview"].dry_run
    assert not namespace["edits"]
    assert namespace["preview"].to_json(include_byte_ranges=True)["byteRanges"] == []


def test_usage_preference_example_preserves_the_quickstart_result_and_history(tmp_path: Path):
    from memory_remains import Memory

    usage = (Path(quickstart.__file__).parents[1] / "docs/usage.md").read_text(encoding="utf-8")
    section = usage.split("\n## Change a preference\n", 1)[1].split("\n## ", 1)[0]
    with Memory.from_workspace(tmp_path) as memory:
        result = memory.search("mornings")
        namespace = {"memory": memory, "result": result}
        exec(section.split("```python\n", 1)[1].split("\n```\n", 1)[0], namespace)
        assert namespace["result"] is result
        assert namespace["update"].action == "superseded"
        assert not namespace["update"].after_write_error
    with Memory.from_workspace(tmp_path) as reopened:
        assert not reopened.search("brief")["results"]
        # The default MEMORY.md also contains the word "detailed".
        (preference,) = [hit for hit in reopened.search("detailed")["results"] if hit["path"] == "USER.md"]
        assert "Prefer detailed summaries." in preference["snippet"]
        assert "Prefer brief summaries." in reopened.get("USER.md")["text"]


def test_offline_chat_routes_one_message_to_three_files_and_recalls_the_decision(tmp_path: Path):
    demo = asyncio.run(host_session_lifecycle.demonstrate(tmp_path))
    first = demo["firstTurn"]
    assert first["ready"] and first["memoryCommitted"] and first["index"] == "ready"
    files = first["files"]
    assert files["preference"] == "USER.md"
    assert files["decision"] == "MEMORY.md"
    assert re.fullmatch(r"memory/\d{4}-\d{2}-\d{2}\.md", files["event"])
    assert "Keep replies short." in (tmp_path / files["preference"]).read_text(encoding="utf-8")
    assert "Finished the first draft." in (tmp_path / files["event"]).read_text(encoding="utf-8")
    (hit,) = demo["immediateFollowup"]["actualHits"]
    assert hit["path"] == files["decision"]
    assert "I keep mornings free for focused work." in hit["snippet"] and hit["citation"] in hit["snippet"]
    assert demo["reopenedTranscriptEvents"] > 0


def test_configuration_hybrid_snippet_imports_what_it_uses(tmp_path: Path, monkeypatch):
    # Use a test-only embedder; execute the complete public configuration example.
    import memory_remains

    guide = (Path(quickstart.__file__).parents[1] / "docs/feature_flags.md").read_text(encoding="utf-8")
    snippet = guide.split("\n### Hybrid search\n", 1)[1]
    code = textwrap.dedent(snippet.split("```python\n", 1)[1].split("```\n", 1)[0])
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        memory_remains, "OpenAICompatibleEmbeddingProvider", lambda **kwargs: _FakeProvider(base_url="", **kwargs)
    )
    monkeypatch.chdir(tmp_path)
    namespace = {}

    exec(code, namespace)

    store = namespace["kit"].memory.store
    assert store.flags.vector_search is True
    assert (store.embeddings.api_key, store.embeddings.model) == ("test-key", "text-embedding-3-small")


def _python_block(doc: str, section: str | None = None) -> str:
    """The first Python block in a document or a specific section."""
    text = (Path(quickstart.__file__).parents[1] / doc).read_text(encoding="utf-8")
    if section:
        text = text.split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0]
    return text.split("```python\n", 1)[1].split("\n```\n", 1)[0] + "\n"


def test_feature_flags_doc_example_runs(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    namespace: dict = {}

    exec(_python_block("docs/feature_flags.md"), namespace)

    assert namespace["memory"].config.flags.vector_search is False
    assert (tmp_path / "MEMORY.md").exists()


def test_workspace_migration_example_counts_candidates_without_opening_a_store(tmp_path, capsys):
    files = {
        "memory/session-backfill/main/2026-03-08.md": b"example import",
        "memory/session-backfill/second/2026-03-08.md": b"another import",
        "memory/dreaming/2026-03-08.md": b"report",
        "memory/.dreams/notes.md": b"\xff\x00",
        "memory/dreaming-other/2026-03-08.md": b"ordinary note",
        "memory/session-backfill.md": b"ordinary note",
        "MEMORY.md": b"ordinary note",
        "memory/.dreams/history.json": b"{}",
    }
    for path, data in files.items():
        file = tmp_path / path
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(data)
    before = sorted(tmp_path.rglob("*"))
    namespace = {}
    exec(_python_block("docs/workspace_migration.md"), namespace)
    assert namespace["migration_counts"](tmp_path) == {
        "external_import_candidates": 2,
        "dreaming_candidates": 2,
        "other_notes": 3,
    }
    assert capsys.readouterr() == ("", "")
    assert sorted(tmp_path.rglob("*")) == before
    assert {path: (tmp_path / path).read_bytes() for path in files} == files


def test_workspace_migration_example_does_not_initialize_an_empty_directory(tmp_path):
    namespace = {}
    exec(_python_block("docs/workspace_migration.md"), namespace)
    assert namespace["migration_counts"](tmp_path) == {}
    assert not list(tmp_path.iterdir())


def test_readme_chat_archive_runs_twice_without_a_model(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    code = _python_block("README.md", "Recall a previous chat")
    for _ in range(2):
        namespace = {}
        exec(code, namespace)
        assert [row.reference_id for row in namespace["matches"]] == ["chat-1/7"]
        assert capsys.readouterr().out == "My garden project is called Snowdrop.\n"
