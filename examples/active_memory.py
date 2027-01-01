"""Run the optional two-stage recall hook locally with a deterministic helper."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.active_memory import ActiveMemory, ActiveMemoryConfig, RecallRequest
from memory_remains.host import HostKit


async def offline_helper(request: RecallRequest) -> str:
    # The example workspace has one preference. A real model adapter would
    # receive request.prompt and choose from request.tools for this turn.
    results = await request.call_tool("memory_search", {"query": "aisle", "minScore": 0})
    if not results.get("results"):
        return "NONE"
    return results["results"][0]["snippet"].split("<!--")[0].strip()


async def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "MEMORY.md").write_text("Choose an aisle seat. <!-- trigger: boarding -->\n")
        config = MemoryConfig(root, flags=FeatureFlags(vector_search=False))
        session = SessionState.new(session_key="agent:main:main", session_id="demo")
        with HostKit.open(root, config=config, seed_bootstrap=False) as kit:
            plugin = ActiveMemory(
                kit, config=ActiveMemoryConfig(agents=("main",)), recall_agent=offline_helper
            )
            for message in ("Help me with boarding", "What did we decide last time?", "Hello"):
                result = await plugin.prepare_turn(message, session=session)
                print(message, result.decision, result.status)
                print(result.prepend_context or "")


if __name__ == "__main__":
    asyncio.run(main())
