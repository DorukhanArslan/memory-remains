"""The backend owns the failure code. Each host renders its own recovery instructions."""

from __future__ import annotations

import json

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.project_name import DISPLAY_NAME
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)
from memory_remains.tools import memory_search
from memory_remains.tools.deadline import create_memory_search_deadline_error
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
MIGRATION_WARNING = (
    "Memory search is unavailable because the session catalog requires session-key migration."
)
DEADLINE_WARNING = "Memory search did not finish within its time limit."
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


@pytest.mark.parametrize("gateway_first", [False, True], ids=["python-first", "gateway-first"])
@pytest.mark.parametrize(
    "reason,options,python_messages,gateway_messages",
    [
        (
            "missing node:sqlite",
            {},
            (
                f"Memory search is unavailable because this {DISPLAY_NAME} Python runtime "
                "does not provide SQLite support.",
                f"Run {DISPLAY_NAME} with a Python build that includes the sqlite3 module, "
                "then retry memory_search.",
            ),
            (
                "Memory search is unavailable because this OpenClaw Node runtime does not "
                "provide SQLite support.",
                "Run OpenClaw with a Node runtime that includes node:sqlite, then retry memory_search.",
            ),
        ),
        ("closed", {"code": CODE}, (WARNING, PYTHON_ACTION), (WARNING, GATEWAY_ACTION)),
        (
            "test",
            {"code": "SESSION_CANONICAL_KEY_MIGRATION_REQUIRED"},
            (
                MIGRATION_WARNING,
                "Stop the host and migrate its session catalog to canonical keys, then restart "
                "it and retry memory_search.",
            ),
            (
                MIGRATION_WARNING,
                "Stop the Gateway and run openclaw doctor --fix, then restart the Gateway "
                "and retry memory_search.",
            ),
        ),
        (
            "timeout",
            {"deadline": True, "agent_id": "audit"},
            (
                DEADLINE_WARNING,
                "Retry memory_search. If memory-corpus timeouts persist, inspect the memory index "
                "(SQLiteMemoryStore.index_identity()) of agent audit, and rebuild it with "
                "SQLiteMemoryStore.reindex(workspace) only if it reports the index stale or incomplete",
            ),
            (
                DEADLINE_WARNING,
                "Retry memory_search. If memory-corpus timeouts persist, run: openclaw memory status "
                "--deep --agent audit, and rebuild with openclaw memory index --force --agent audit "
                "only if it reports the index dirty or incomplete",
            ),
        ),
    ],
    ids=["sqlite", "worker", "migration", "agent"],
)
def test_unavailable_diagnostics_follow_the_calling_host_across_retries(
    tmp_path, monkeypatch, gateway_first, reason, options, python_messages, gateway_messages
):
    config = MemoryConfig(
        tmp_path, agent_id="audit", session_search=False, flags=FeatureFlags(vector_search=False)
    )
    monkeypatch.setattr(memory_search, "_now_ms", lambda: 1000)
    attempts = []
    deadline = options.get("deadline", False)

    def fail(*args, **kwargs):
        attempts.append(reason)
        if deadline:
            raise create_memory_search_deadline_error(reason)
        error = RuntimeError(reason)
        if "code" in options:
            error.code = options["code"]
        raise error

    profiles = [
        ({}, python_messages),
        ({"runtime_identity": OPENCLAW_COMPAT_RUNTIME_IDENTITY}, gateway_messages),
    ]
    if gateway_first:
        profiles.reverse()
    with HostKit.open(tmp_path, config=config, seed_bootstrap=False) as kit:
        store = kit.memory.store
        monkeypatch.setattr(store, "search", fail)
        for profile, messages in profiles:
            expected = _expected(reason, *messages, deadline=deadline)
            assert build_memory_search_unavailable_result(reason, **options, **profile) == expected
            tool = create_memory_search_tool(config, store, **profile)
            reply = tool.execute("read", {"query": "cedar"})
            assert reply["details"] == expected
            assert json.loads(reply["content"][0]["text"]) == expected
    # Deadlines allow immediate retry. All other cases replay the shared failure.
    assert attempts == ([reason, reason] if deadline else [reason])


@pytest.mark.parametrize(
    "reason,options,expected",
    [
        (
            " \n ",
            {},
            _expected(
                "memory search unavailable",
                "Memory search is unavailable due to an embedding/provider error.",
                "Check embedding provider configuration and retry memory_search.",
            ),
        ),
        (
            "429",
            {},
            _expected(
                "429",
                "Memory search is unavailable because the embedding provider quota is exhausted.",
                "Top up or switch embedding provider, then retry memory_search.",
            ),
        ),
        (
            "timeout",
            {"deadline": True},
            _expected(
                "timeout",
                DEADLINE_WARNING,
                "Retry memory_search. If memory-corpus timeouts persist, inspect this agent's "
                "memory index before rebuilding it.",
                deadline=True,
            ),
        ),
        ("429", {"warning": "wait", "action": "retry"}, _expected("429", "wait", "retry")),
    ],
    ids=["empty", "quota", "deadline", "override"],
)
def test_shared_diagnostics_are_identical_in_both_hosts(reason, options, expected):
    assert build_memory_search_unavailable_result(reason, **options) == expected
    assert build_memory_search_unavailable_result(
        reason, runtime_identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY, **options
    ) == expected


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
