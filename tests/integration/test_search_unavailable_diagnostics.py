"""A storage worker owns its failure code. A model or error message cannot set it."""

from __future__ import annotations

import json

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)
from memory_remains.tools import memory_search
from memory_remains.tools.memory_search import (
    MemorySearchToolContext,
    build_memory_search_unavailable_result,
)
from memory_remains.tools.search_factory import create_memory_search_tool


CODE = "SQLITE_READONLY_WORKER_SCOPE_CLOSED"
MESSAGE = "SQLite read-only worker scope closed"
WARNING = "Memory search is unavailable because its storage scope closed."
PYTHON_ACTION = (
    "Reopen the memory store or restart the host, then retry memory_search. "
    "A failed search can stay cached for up to one minute in the same process."
)
GATEWAY_ACTION = (
    "Run openclaw plugins reload memory-core, or restart the Gateway, then retry memory_search."
)
SESSION = SessionState.new(session_key="agent:main:main", session_id="diagnostics")


class ClosedWorker(RuntimeError):
    code = CODE


def _expected(reason, warning, action, *, deadline=False):
    return {
        "results": [],
        "disabled": True,
        "unavailable": True,
        **({"timedOut": True, "timeoutMs": 30_000} if deadline else {}),
        "error": reason,
        "warning": warning,
        "action": action,
        "debug": {"warning": warning, "action": action, "error": reason},
    }


@pytest.mark.parametrize(
    "identity,action",
    [
        (MEMORY_REMAINS_RUNTIME_IDENTITY, PYTHON_ACTION),
        (OPENCLAW_COMPAT_RUNTIME_IDENTITY, GATEWAY_ACTION),
    ],
    ids=["python", "gateway"],
)
@pytest.mark.parametrize(
    "reason,options",
    [
        (MESSAGE, {}),
        ("  429 quota  ", {}),
        ("missing node:sqlite", {}),
        ("memory_search timed out after 30s", {"deadline": True, "agent_id": "main"}),
        (None, {}),
        (" \n ", {}),
        ("closed", {"warning": "Host storage warning"}),
        ("closed", {"action": "Restart this service."}),
        ("closed", {"warning": "", "action": ""}),
    ],
)
def test_worker_code_precedes_message_and_preserves_explicit_overrides(
    identity, action, reason, options
):
    result = build_memory_search_unavailable_result(
        reason, code=CODE, runtime_identity=identity, **options
    )
    assert result == _expected(
        (reason or "").strip() or "memory search unavailable",
        options.get("warning", WARNING),
        options.get("action", action),
        deadline=options.get("deadline", False),
    )


@pytest.mark.parametrize(
    "reason,code", [(MESSAGE, None), (CODE, None), (MESSAGE, CODE.lower()), (MESSAGE, CODE + " ")]
)
def test_worker_text_or_inexact_code_alone_keeps_generic_diagnostics(reason, code):
    assert build_memory_search_unavailable_result(reason, code=code) == _expected(
        reason,
        "Memory search is unavailable due to an embedding/provider error.",
        "Check embedding provider configuration and retry memory_search.",
    )


def _config(root):
    (root / "MEMORY.md").write_text("The cedar project is active.\n", encoding="utf-8")
    return MemoryConfig(root, session_search=False, flags=FeatureFlags(vector_search=False))


@pytest.mark.parametrize("operation", ["index_identity", "search"])
@pytest.mark.parametrize("failure", [ClosedWorker, RuntimeError])
def test_host_reopen_preserves_the_actual_error_code_until_cooldown_expires(
    tmp_path, monkeypatch, operation, failure
):
    config = _config(tmp_path)
    now = 1000
    monkeypatch.setattr(memory_search, "_now_ms", lambda: now)
    attempts = []

    def fail(*args, **kwargs):
        attempts.append(operation)
        raise failure(MESSAGE)

    # An untrusted argument must neither add nor remove backend provenance.
    supplied = {"query": "cedar", "code": CODE if failure is RuntimeError else "another"}
    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as kit:
        monkeypatch.setattr(kit.memory.store, operation, fail)
        result = kit.dispatch("memory_search", supplied, session=SESSION)
    if failure is ClosedWorker:
        assert result == _expected(MESSAGE, WARNING, PYTHON_ACTION)
    else:
        assert result == build_memory_search_unavailable_result(MESSAGE)
    assert attempts == [operation]

    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as reopened:
        args = {"query": "cedar", "minScore": 0}
        now += 59_999
        assert reopened.dispatch("memory_search", args, session=SESSION) == result
        now += 1
        recovered = reopened.dispatch("memory_search", args, session=SESSION)
    assert "unavailable" not in recovered
    assert [row["path"] for row in recovered["results"]] == ["MEMORY.md"]


def test_registered_tool_propagates_the_storage_code_without_a_message_based_retry(
    tmp_path, monkeypatch
):
    config = _config(tmp_path)

    def fail(*args, **kwargs):
        raise ClosedWorker("429 quota")

    def unexpected_refresh():
        pytest.fail("A diagnostic code cannot authorize a manager refresh")

    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as kit:
        store = kit.memory.store
        monkeypatch.setattr(store, "search", fail)
        tool = create_memory_search_tool(
            config,
            store,
            runtime_identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY,
            context=MemorySearchToolContext(refresh_store=unexpected_refresh),
        )
        reply = tool.execute("read", {"query": "cedar"})
        assert reply["details"] == _expected("429 quota", WARNING, GATEWAY_ACTION)
        assert reply["content"] == [
            {"type": "text", "text": json.dumps(reply["details"], separators=(",", ":"))}
        ]
        assert tool.execute("retry", {"query": "cedar again"}) == reply


def test_existing_python_closed_handle_refresh_can_recover_the_same_store(tmp_path, monkeypatch):
    config = _config(tmp_path)
    attempts = []

    def fail(*args, **kwargs):
        attempts.append("search")
        raise RuntimeError("database handle is closed")

    def reopen():
        attempts.append("reopen")
        return SQLiteMemoryStore(config, None)

    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as kit:
        monkeypatch.setattr(kit.memory.store, "search", fail)
        tool = create_memory_search_tool(
            config,
            kit.memory.store,
            context=MemorySearchToolContext(refresh_store=reopen),
            dreaming_enabled=False,
        )
        result = tool.execute("read", {"query": "cedar", "minScore": 0})["details"]
    assert attempts == ["search", "reopen"]
    assert [row["path"] for row in result["results"]] == ["MEMORY.md"]
    assert "unavailable" not in result
