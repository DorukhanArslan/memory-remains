"""Model-facing memory-search factory and its JSON result boundary.

The supplied store belongs to one workspace. A live config getter may revoke
the tool or update search policy, but cannot route that store to another owner.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from memory_remains.cancellation import CancellationSignal
from memory_remains.config import MemoryConfig, MemoryIndexRoot
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.runtime_identity import MEMORY_REMAINS_RUNTIME_IDENTITY, RuntimeIdentity
from memory_remains.supplements import MemoryCorpusSupplement
from memory_remains.tools.common import MemoryToolError, as_tool_params_record, memory_tool_json_result
from memory_remains.tools.deadline import MemoryToolDeadlineContext
from memory_remains.tools.memory_search import (
    MEMORY_SEARCH_UNAVAILABLE_REASON,
    MemorySearchRecallOwner,
    MemorySearchToolContext,
    execute_memory_search_tool,
    memory_search_tool_definition,
)

if TYPE_CHECKING:
    from memory_remains.consolidation.origins import MemoryEntryOriginLedger

_DISABLED = "Memory is disabled for this agent. Enable memory search for this agent, then retry."


def prepare_memory_search_arguments(params: object) -> object:
    """Normalize numeric aliases without changing inputs or hiding invalid values.

    With no aliases the original object is returned, including non-record input.
    The first present count wins, even when null or invalid. Check ``maxResults``
    first, then ``max_results``, then ``limit``.
    """
    raw = as_tool_params_record(params)
    aliases = (("min_score", "minScore"), ("max_results", "maxResults"), ("limit", "maxResults"))
    if not any(alias in raw for alias, _ in aliases):
        return params
    normalized = dict(raw)
    for alias, key in aliases:
        if alias in normalized:
            if key not in normalized:
                normalized[key] = normalized[alias]
            del normalized[alias]
    return normalized


def serialize_search_tool_result(payload: Any) -> dict[str, Any]:
    return memory_tool_json_result(payload)


def _enabled(context: MemorySearchToolContext) -> bool:
    return context.enabled() if callable(context.enabled) else context.enabled


def _owner(config: MemoryConfig) -> tuple[Path, Path, str, frozenset[MemoryIndexRoot]]:
    return (config.workspace_dir.resolve(), config.resolved_store_path().resolve(), config.agent_id,
            frozenset(config.index_extra_paths))


class _LazyMemorySearchBinding:
    """The December plugin resolves its inner tool once, at the first execution."""

    def __init__(self):
        self._lock = Lock()
        self._available: bool | None = None
        self._error: Exception | None = None

    def load(self, enabled: Callable[[], bool]) -> bool:
        with self._lock:
            if self._error is not None:
                raise self._error
            if self._available is None:
                try:
                    self._available = enabled()
                except Exception as error:
                    self._error = error
                    raise
            return self._available


@dataclass(frozen=True)
class MemorySearchTool:
    """A fixed definition with live configuration checked at every execution."""

    _definition: dict[str, Any]
    _config: MemoryConfig
    _store: SQLiteMemoryStore
    _get_config: Callable[[], MemoryConfig | None] | None
    _context: MemorySearchToolContext
    _agent_session_key: str | None
    _active_project_keys: tuple[str, ...] | None
    _supplements: tuple[MemoryCorpusSupplement, ...]
    _runtime_identity: RuntimeIdentity
    _owner: tuple[Path, Path, str, frozenset[MemoryIndexRoot]]
    _dreaming_enabled: bool | Callable[[], bool]
    _recall_owner: MemorySearchRecallOwner
    _lazy_binding: _LazyMemorySearchBinding | None = field(default=None, compare=False, repr=False)

    def _current_config(self) -> MemoryConfig | None:
        config = self._get_config() if self._get_config is not None else self._config
        return config if config is not None and config.effective_flags().memory and _enabled(self._context) else None

    @property
    def definition(self) -> dict[str, Any]:
        return deepcopy(self._definition)

    @property
    def name(self) -> str:
        return self._definition["name"]

    @property
    def label(self) -> str:
        return self._definition["label"]

    @property
    def description(self) -> str:
        return self._definition["description"]

    @property
    def parameters(self) -> dict[str, Any]:
        return deepcopy(self._definition["parameters"])

    @staticmethod
    def prepare_arguments(params: object) -> object:
        return prepare_memory_search_arguments(params)

    def wait_for_recalls(self, timeout: float | None = None) -> None:
        """Join already queued recording when the host needs its settled state."""
        self._recall_owner.wait(timeout)

    def execute(
        self, tool_call_id: str, params: object, signal: CancellationSignal | None = None,
    ) -> dict[str, Any]:
        del tool_call_id
        if self._lazy_binding is not None and not self._lazy_binding.load(lambda: self._current_config() is not None):
            return serialize_search_tool_result(
                {"disabled": True, "unavailable": True, "error": MEMORY_SEARCH_UNAVAILABLE_REASON},
                )
        config = self._current_config()
        if config is None:
            raise MemoryToolError(_DISABLED, tool="memory_search")
        manager_started = self._context.clock() if self._context.manager_ms is None else None
        store = self._store
        if _owner(config) != self._owner or _owner(store.config) != self._owner:
            raise MemoryToolError(
                "Memory search configuration belongs to a different workspace or index; "
                "create a new tool with its matching store.", tool="memory_search",
            )
        # A factory acquires its already-open manager by resolving its captured
        # store and validating ownership. Direct SDK retrieval has no acquisition.
        dreaming_enabled = self._dreaming_enabled() if callable(self._dreaming_enabled) else self._dreaming_enabled
        execution_context = replace(self._context, enabled=True,
                                    recall=self._recall_owner if dreaming_enabled else None)
        if signal is not None:
            execution_context = replace(
                execution_context,
                execution=replace(
                    execution_context.execution or MemoryToolDeadlineContext(), signal=signal,
                ),
            )
        if manager_started is not None:
            execution_context = replace(
                execution_context, manager_ms=max(0, self._context.clock() - manager_started),
            )
        payload = execute_memory_search_tool(
            config, store, params,
            supplements=list(self._supplements),
            agent_session_key=self._agent_session_key,
            active_project_keys=self._active_project_keys,
            runtime_identity=self._runtime_identity,
            # Enablement was resolved once above, alongside the live config.
            context=execution_context,
        )
        return serialize_search_tool_result(payload)


def _configured_search_definition(
    config: MemoryConfig,
    source_policy: Mapping[str, Any] | None,
    *,
    extra_paths: Sequence[str | Path] = (),
) -> dict[str, Any]:
    # A host may index sessions for a separate recall path while keeping
    # ordinary searches limited to memory files.
    sessions = (
        config.session_search
        if source_policy is None
        else "sessions" in source_policy.get("searchSources", ())
    )
    if not extra_paths and (source_policy is None or "memory" in source_policy.get("searchSources", ())):
        extra_paths = tuple(root.path for root in config.index_extra_paths)
    return memory_search_tool_definition(index_sessions=sessions, extra_paths=extra_paths)


def create_memory_search_tool(
    config: MemoryConfig | None,
    store: SQLiteMemoryStore,
    *,
    get_config: Callable[[], MemoryConfig | None] | None = None,
    context: MemorySearchToolContext | None = None,
    agent_session_key: str | None = None,
    active_project_keys: Sequence[str] | None = None,
    conversation_recall: Mapping[str, Any] | None = None,
    supplements: Sequence[MemoryCorpusSupplement] | None = None,
    runtime_identity: RuntimeIdentity = MEMORY_REMAINS_RUNTIME_IDENTITY,
    extra_paths: Sequence[str | Path] = (),
    dreaming_enabled: bool | Callable[[], bool] = True,
    dreaming_timezone: str | None = None,
    recall_origins: MemoryEntryOriginLedger | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> MemorySearchTool | None:
    """Create the native-shaped tool, or omit it when current config is disabled.

    ``FeatureFlags.memory`` and ``context.enabled`` resolve host enable policy.
    ``extra_paths`` only affects tool guidance. Configure ``MemoryConfig.index_extra_paths``
    on the store for indexing. A new root policy requires a matching store and tool.
    A live getter takes precedence over the supplied configuration snapshot.
    Native model-facing tools record surfaced recall signals by default. Hosts
    can explicitly disable that policy, including through a live callable.
    ``recall_origins`` takes precedence over the store's revision fence. Without
    either, session-derived hits are omitted from recall recording and events.
    ``on_event`` binds the host's event sink. Direct retrieval keeps its default
    context without this recording owner.
    """
    current = get_config() if get_config is not None else config
    execution_context = context if context is not None else MemorySearchToolContext()
    if current is None or not current.effective_flags().memory or not _enabled(execution_context):
        return None
    if _owner(store.config) != _owner(current):
        raise MemoryToolError(
            "Memory search configuration belongs to a different workspace or index; "
            "create a new tool with its matching store.", tool="memory_search",
        )
    if conversation_recall is not None:
        execution_context = replace(
            execution_context, conversation_recall_corpus=conversation_recall.get("corpus"),
        )
    definition = _configured_search_definition(
        current, execution_context.source_policy, extra_paths=extra_paths)
    definition["label"] = "Memory Search"
    return MemorySearchTool(
        definition, current, store, get_config, execution_context, agent_session_key,
        tuple(active_project_keys) if active_project_keys is not None else None,
        tuple(supplements or ()), runtime_identity, _owner(current),
        dreaming_enabled, MemorySearchRecallOwner(current, origins=recall_origins,
                                                  timezone=dreaming_timezone, on_event=on_event),
        _lazy_binding=_LazyMemorySearchBinding(),
    )
