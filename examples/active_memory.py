"""Follow the OpenClaw pre-prompt flow with two offline model callbacks."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig, RecallRequest
from memory_remains.host import HostSessionRunner, RuntimePromptInput
from memory_remains.session_catalog import MemorySessionCatalog


async def offline_helper(request: RecallRequest) -> str:
    # The example workspace has one preference. A real model adapter would
    # receive request.prompt and choose from request.tools for this turn.
    print("Helper searches for the seat preference.")
    results = await request.call_tool("memory_search", {"query": "aisle", "minScore": 0})
    if not results.get("results"):
        return "NONE"
    return results["results"][0]["snippet"].split("<!--")[0].strip()


async def offline_main(turn) -> None:
    # A provider adapter sends this request to the main model and dispatches
    # any requested tools through the turn. Here we just show its input.
    request = turn.model_request()
    print("Main model receives", request["messages"][-1]["content"])
    print("Available tools", [tool["name"] for tool in request["tools"]])
    turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "OK."}]})


async def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory) / "workspace"
        root.mkdir()
        (root / "MEMORY.md").write_text("Choose an aisle seat. <!-- trigger: boarding -->\n")
        config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
        session = SessionState.new(session_key="agent:main:main", session_id="demo")
        runner = HostSessionRunner.open(
            root,
            session=session,
            catalog=MemorySessionCatalog(Path(directory) / "sessions.sqlite"),
            config=config,
            seed_bootstrap=False,
        )
        with runner.kit:
            plugin = ActiveMemory(
                runner.kit, config=ActiveMemoryConfig(agents=("main",)), recall_agent=offline_helper
            )
            reads = RuntimePromptInput(offered_tool_names=["memory_search", "memory_get"])
            for message in ("Help me with boarding", "What did we decide last time?", "Hello"):
                result = await runner.run_turn(
                    message, execute=offline_main, active_memory=plugin, prompt_context=reads
                )
                if result.failures:
                    raise RuntimeError(result.failures)


if __name__ == "__main__":
    asyncio.run(main())
