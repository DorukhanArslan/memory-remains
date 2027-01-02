"""The isolated helper-agent boundary of the v2026.12.4 Active Memory plugin."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .config import ActiveMemoryConfig
from .policy import build_recall_prompt
from .result import (
    RecallResult,
    build_subagent_recall_result,
    build_timeout_recall_result,
    read_memory_tool_result_evidence,
)

ReadTool = Callable[[str, Mapping[str, Any]], Awaitable[Mapping[str, Any]]]


@dataclass(frozen=True)
class RecallRequest:
    """One helper invocation. The model only receives the prompt and the permitted read tools."""

    prompt: str = field(repr=False)
    query: str = field(repr=False)
    search_query: str = field(repr=False)
    tools: tuple[str, ...]
    call_tool: ReadTool = field(repr=False)
    config: ActiveMemoryConfig = field(repr=False)


RecallAgent = Callable[[RecallRequest], Awaitable[str]]


class _Expired(PermissionError):
    """The caller's authorization changed during a lookup."""


def _consume(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


async def run_helper(
    agent: RecallAgent,
    config: ActiveMemoryConfig,
    query: str,
    search_query: str,
    tools: tuple[str, ...],
    read: ReadTool,
    current: Callable[[], bool],
) -> RecallResult:
    """Accept a summary only after independent evidence from this invocation's reads."""
    started = time.monotonic()
    budget = (config.timeout_ms + config.setup_grace_timeout_ms) / 1000
    usable = unavailable = closed = False

    def ensure_current() -> None:
        if closed or time.monotonic() - started >= budget or not current():
            raise _Expired("The recall request has expired")

    async def dispatch(name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        nonlocal usable, unavailable
        ensure_current()
        if name not in tools:
            raise PermissionError("Tool not granted for this recall")
        try:
            details = await read(name, dict(arguments))
        except PermissionError:
            raise
        except Exception:
            unavailable = True
            raise
        ensure_current()
        hit, failed = read_memory_tool_result_evidence(
            name, {"details": details}, tools_allow=tools, is_error=details.get("status") == "error"
        )
        usable |= hit
        unavailable |= failed
        return details

    prompt = build_recall_prompt(
        query,
        search_query,
        prompt_style=config.prompt_style,
        tools_allow=tools,
        prompt_override=config.prompt_override,
        prompt_append=config.prompt_append,
        max_summary_chars=config.max_summary_chars,
    )
    request = RecallRequest(prompt, query, search_query, tools, dispatch, config)

    async def invoke() -> str:
        ensure_current()
        return await agent(request)

    task = asyncio.create_task(invoke())
    try:
        done, _ = await asyncio.wait({task}, timeout=budget)
        elapsed = int((time.monotonic() - started) * 1000)
        if not done or elapsed >= budget * 1000:
            # A cancelled adapter cannot keep reading or publish a late result.
            return build_timeout_recall_result(
                "", has_usable_memory_result=usable, settled=False, elapsed_ms=elapsed
            )
        if task.cancelled():
            return RecallResult("failed", elapsed_ms=elapsed)
        try:
            reply = task.result()
        except _Expired:
            raise
        except Exception:
            return RecallResult("unavailable" if unavailable else "failed", elapsed_ms=elapsed)
        return build_subagent_recall_result(
            reply,
            has_usable_memory_result=usable,
            has_unavailable_memory_search_result=unavailable,
            max_summary_chars=config.max_summary_chars,
            elapsed_ms=elapsed,
        )
    finally:
        closed = True
        if not task.done():
            task.cancel()
        task.add_done_callback(_consume)
