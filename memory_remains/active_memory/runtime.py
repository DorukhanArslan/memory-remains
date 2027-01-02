"""Opt-in before-prompt hook based on OpenClaw v2026.12.4 active-memory/index.ts."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from memory_remains.session_catalog import _canonical_session_key
from memory_remains.session_visibility import _private_anchor, is_active_memory_recall_session
from memory_remains.index.sqlite_store import SQLiteMemoryStore

from .sources import LocalSources, live_digest
from .config import (
    ActiveMemoryConfig,
    is_allowed_chat_id,
    is_eligible_interactive_session,
    is_enabled_for_agent,
    resolve_chat_type,
    should_skip_active_memory_for_harness_session,
)
from .policy import (
    build_prompt_prefix,
    build_query,
    build_recall_outcome_prefix,
    build_search_query,
    extract_recent_turns,
    resolve_recall_escalation_decision,
)
from .recall import ReadTool, RecallAgent, _consume, _Expired, run_helper
from .result import RecallResult
from .state import RecallState, build_cache_key, build_circuit_breaker_key
from .trigger import (
    TriggerCandidate,
    TriggerMatch,
    build_trigger_recall_context,
    local_trigger_candidates,
    merge_trigger_candidates,
    select_strong_trigger_matches,
)

if TYPE_CHECKING:
    from memory_remains.host import HostKit, SessionState
    from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver


@dataclass(frozen=True)
class ActiveMemoryResult:
    """The context is ephemeral. The original message belongs in conversation history."""

    decision: str = "skipped"
    status: str = "skipped"
    prepend_context: str | None = field(default=None, repr=False)
    matched_ids: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class RecallProvider:
    """Trusted adapter scoped by the host to one destination and its authorized sources."""

    read: ReadTool
    tools: tuple[str, ...]
    candidates: Callable[[str, tuple[str, ...]], Awaitable[Sequence[TriggerCandidate]]] | None = (
        None
    )
    private_transcripts: bool = False


class ActiveMemory:
    """Bind one plugin to one authorized HostKit. No agent or model is enabled implicitly."""

    def __init__(
        self,
        kit: HostKit,
        *,
        config: ActiveMemoryConfig | None = None,
        recall_agent: RecallAgent | None = None,
        remember_across_conversations: bool = False,
    ) -> None:
        self._kit = kit
        self._generation = 0
        self._config = config or ActiveMemoryConfig()
        self._agent = recall_agent
        self._remember = remember_across_conversations is True
        self._state = RecallState()
        self._runs: dict[tuple[str, str], asyncio.Task[RecallResult]] = {}

    @property
    def kit(self) -> HostKit:
        return self._kit

    @property
    def config(self) -> ActiveMemoryConfig:
        return self._config

    def forget_run(self, run_id: str) -> None:
        """Release request-local work on agent end."""
        for key in list(self._runs):
            if key[0] == run_id:
                task = self._runs.pop(key)
                if not task.done():
                    task.cancel()

    def clear(self) -> None:
        """Forget all request results, summaries and timeout counters on this instance."""
        self._generation += 1
        for run_id, _ in list(self._runs):
            self.forget_run(run_id)
        self._state.clear()

    async def prepare_turn(
        self,
        message: str,
        *,
        session: SessionState,
        history: Sequence[Mapping[str, Any]] = (),
        message_provider: str = "webchat",
        channel_id: str | None = None,
        trigger: str = "user",
        input_provenance: Mapping[str, Any] | None = None,
        session_enabled: bool = True,
        allowed_tools: Sequence[str] | None = None,
        is_current: Callable[[], bool] | None = None,
        authority_fingerprint: str | None = None,
        run_id: str | None = None,
        message_id: str | None = None,
        provider: RecallProvider | None = None,
        remember_across_conversations: bool | None = None,
        write_provenance: MemoryWriteProvenanceObserver | None = None,
    ) -> ActiveMemoryResult:
        """Run with trusted host metadata. Never bind routing or permissions from model output."""
        cfg = self.config
        agent_id = self.kit.memory.config.agent_id
        generation = self._generation
        key = _canonical_session_key(agent_id, session.session_key)
        if key != session.session_key:
            session = replace(session, session_key=key)
        sources = LocalSources(self.kit.memory)
        rest = key.split(":", 2)[-1] if key.startswith("agent:") else key
        if (
            not cfg.enabled
            or not session_enabled
            or not message.strip()
            or not key
            or key in ("global", "unknown")
            or is_active_memory_recall_session(
                session.session_id, key, session.entry.get("pluginOwnerId")
            )
            or (key.startswith("agent:") and not key.startswith(f"agent:{agent_id.lower()}:"))
            or session.kind in {"heartbeat", "subagent", "cron"}
            or rest.startswith(("cron:", "subagent:", "active-memory:"))
        ):
            return ActiveMemoryResult()
        ctx = dict(
            sessionKey=session.session_key,
            sessionId=session.session_id,
            messageProvider=message_provider,
            channelId=channel_id,
            trigger=trigger,
            inputProvenance=input_provenance,
        )
        if not is_eligible_interactive_session(ctx) or not is_allowed_chat_id(cfg, ctx):
            return ActiveMemoryResult()
        chat = resolve_chat_type(ctx)
        if session.kind in ("group", "channel") and session.kind != chat:
            return ActiveMemoryResult()
        personal = chat in ("direct", "explicit")
        enrolled = is_enabled_for_agent(cfg, agent_id)
        deep = enrolled and chat in cfg.allowed_chat_types
        # The built-in owner workspace is private to its authenticated owner.
        if provider is None and not personal:
            return ActiveMemoryResult()
        if provider is not None and not is_current:
            return ActiveMemoryResult()
        projects = tuple(self.kit._active_project_keys or ())
        catalog = self.kit.memory.workspace.session_catalog
        seen_entry = False
        # As in active-memory/index.ts, a trusted product setting and the memory
        # provider's capability are separate from ordinary agent enrollment.
        remember = (
            self._remember
            if remember_across_conversations is None
            else remember_across_conversations is True
        )
        policy = self.kit._source_policy or {}
        native = bool(
            provider is None
            and remember
            and personal
            and is_current is not None
            and catalog is not None
            and policy.get("sessionMemory") is True
            and "sessions" in policy.get("sources", ())
        )
        sessions_only = native and "memory" not in policy.get("searchSources", ())
        conversation = None

        def current() -> bool:
            nonlocal seen_entry
            if generation != self._generation or not sources.current():
                return False
            if (is_current is not None and is_current() is not True) or self.kit._private_session(
                session
            ):
                return False
            if not self.kit.memory.config.effective_flags().memory or session.entry.get(
                "modelSelectionLocked"
            ):
                return False
            if (
                provider is None
                and not native
                and self.kit._source_policy is not None
                and "memory" not in self.kit._source_policy.get("searchSources", ())
            ):
                return False
            entry = catalog.get_session_entry(session.session_key) if catalog is not None else None
            if native and (
                catalog is None
                or not _private_anchor(agent_id, key, catalog.snapshot().entries)
                or not entry
                or entry.get("sessionId") != session.session_id
                or catalog.is_session_tombstoned(session.session_id)
            ):
                return False
            if seen_entry and entry is None:
                return False
            seen_entry = entry is not None
            if entry and (
                entry.get("incognito")
                or entry.get("sessionId", session.session_id) != session.session_id
            ):
                return False
            return not should_skip_active_memory_for_harness_session(
                {"sessionKey": key, "entry": entry}
            )

        async def local_read(name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
            if (name == "memory_get" or conversation is None) and arguments.get(
                "corpus", "memory"
            ) != "memory":
                raise PermissionError("This read is limited to memory files")
            if name == "memory_get":
                sources.before_get(arguments.get("path", ""))
                return self.kit.dispatch(
                    name,
                    {**arguments, "corpus": "memory"},
                    session=session,
                    write_provenance=write_provenance,
                )

            store = self.kit.memory.store
            if not isinstance(store, SQLiteMemoryStore):
                raise _Expired()

            revision = store.index_revision()
            if revision == 0:
                from memory_remains.host.managed_index import ManagedSQLiteMemoryStore

                if isinstance(store, ManagedSQLiteMemoryStore):
                    await asyncio.to_thread(store._prepare_first_read)
                    if not current():
                        raise _Expired()
                    revision = store.index_revision()
            if conversation is None:
                details = self.kit.dispatch(
                    name,
                    {**arguments, "corpus": "memory"},
                    session=session,
                    write_provenance=write_provenance,
                )
            else:
                details = self.kit._memory_search(
                    dict(arguments),
                    session,
                    write_provenance=write_provenance,
                    conversation_recall=conversation,
                )
            hits = details.get("results", ())
            if hits and not sources.pin_search(
                hits, revision, conversation, self.kit._session_visibility
            ):
                raise _Expired()
            return details

        try:
            if not current():
                return ActiveMemoryResult()
            if provider:
                names = provider.tools
            else:
                names = tuple(
                    t["name"]
                    for t in self.kit.tools()
                    if t["name"] in ("memory_search", "memory_get")
                )
            tools = tuple(
                name
                for name in cfg.tools_allow
                if name in names
                and (allowed_tools is None or name in allowed_tools)
                and (not sessions_only or name == "memory_search")
            )
            if not tools:
                return ActiveMemoryResult()
            private = bool(
                personal
                and remember
                and (native or (provider and provider.private_transcripts))
                and "memory_search" in tools
            )
            if provider and provider.private_transcripts and not private:
                return ActiveMemoryResult()
            clock = asyncio.get_running_loop().time
            start = clock()
            turns = extract_recent_turns(history)
            search = build_search_query(message, turns)
            fast = all(name in tools for name in names) if provider else "memory_search" in tools
            hits: tuple[TriggerMatch, ...] = ()
            if enrolled and personal and fast and not sessions_only:
                rows = await self._lookup(search, projects, provider, start + 1.45)
                if not current() or clock() - start >= 1.5:
                    return ActiveMemoryResult()
                hits = select_strong_trigger_matches(
                    message, merge_trigger_candidates(rows), projects
                )
            if provider is None:
                for hit in hits:
                    sources.pin(hit.reference_id, hit.revision)
            prefix = build_trigger_recall_context(hits)
            ids = tuple(hit.reference_id for hit in hits)
            decision = resolve_recall_escalation_decision(
                message, mode=cfg.mode, has_strong_lane_one_hit=bool(hits)
            )
            status = "skipped"
            extra = None
            if not deep and not private:
                decision = "destination-not-allowed"
            elif decision == "no-recall-intent":
                extra = build_recall_outcome_prefix("skipped-no-recall-intent")
            elif decision == "recall":
                read = provider.read if provider else local_read
                if private and native:
                    conversation = {
                        "anchorSessionKey": key,
                        "scope": "same-agent-private",
                        "corpus": "configured" if deep and not sessions_only else "sessions",
                    }
                    if not deep:
                        tools = ("memory_search",)
                elif not deep:
                    tools = ("memory_search",)
                    assert provider is not None and private

                    async def transcript_read(
                        name: str, arguments: Mapping[str, Any]
                    ) -> Mapping[str, Any]:
                        if arguments.get("corpus", "sessions") != "sessions":
                            raise PermissionError(
                                "Transcript-only recall requires the sessions corpus"
                            )
                        return await provider.read(name, {**arguments, "corpus": "sessions"})

                    read = transcript_read
                query = build_query(
                    message,
                    turns,
                    query_mode=cfg.query_mode,
                    recent_user_turns=cfg.recent_user_turns,
                    recent_assistant_turns=cfg.recent_assistant_turns,
                    recent_user_chars=cfg.recent_user_chars,
                    recent_assistant_chars=cfg.recent_assistant_chars,
                )
                result = await self._recall(
                    query,
                    search,
                    session,
                    tools,
                    read,
                    current,
                    projects,
                    authority_fingerprint
                    if is_current and provider is None and not private and write_provenance is None
                    else None,
                    sources,
                    repr((session.session_id, message_provider, channel_id)),
                    run_id,
                    message_id,
                    message,
                )
                for path, digest in result.sources:
                    sources.pin(path, digest)
                status = result.status
                if result.summary:
                    extra = build_prompt_prefix(result.summary)
                elif result.status == "unavailable":
                    extra = build_recall_outcome_prefix("unavailable")
            if current():
                return ActiveMemoryResult(
                    decision, status, "\n".join(s for s in (prefix, extra) if s) or None, ids
                )
        except _Expired:
            return ActiveMemoryResult()
        except Exception:
            # The optional hook must neither fail the parent turn nor leak exception text.
            return ActiveMemoryResult("skipped", "failed")
        return ActiveMemoryResult()

    async def _lookup(
        self,
        search: str,
        projects: tuple[str, ...],
        provider: RecallProvider | None,
        deadline: float,
    ) -> Sequence[TriggerCandidate]:
        if provider and not provider.candidates:
            return ()

        async def lookup() -> Sequence[TriggerCandidate]:
            if provider and provider.candidates:
                return await provider.candidates(search, projects)
            return await asyncio.to_thread(
                local_trigger_candidates, self.kit.memory, search, projects
            )

        task = asyncio.create_task(lookup())
        try:
            clock = asyncio.get_running_loop().time
            done, _ = await asyncio.wait({task}, timeout=max(0, deadline - clock()))
            return task.result() if done and not task.cancelled() and clock() < deadline else ()
        except Exception:
            return ()
        finally:
            if not task.done():
                task.cancel()
            task.add_done_callback(_consume)

    async def _recall(
        self,
        query: str,
        search: str,
        session: SessionState,
        tools: tuple[str, ...],
        read: ReadTool,
        current: Callable[[], bool],
        projects: tuple[str, ...],
        revision: str | None,
        sources: LocalSources,
        scope: str,
        run_id: str | None,
        message_id: str | None,
        message: str,
    ) -> RecallResult:
        agent = self._agent
        if agent is None:
            return RecallResult("unavailable")
        cfg = self.config
        agent_id = self.kit.memory.config.agent_id

        def key(text: str) -> str:
            return build_cache_key(
                agent_id=agent_id,
                session_key=session.session_key,
                session_id=session.session_id,
                query=text,
                authority_fingerprint=revision or "",
                recall_tool_names=tools,
                active_project_keys=projects,
                model_id=cfg.model,
                memory_slot="memory-core",
                resource_scope=scope,
            )

        async def resolve() -> RecallResult:
            if not current():
                raise _Expired()
            cache = key(query) if revision else None
            if cache and (cached := self._state.get_cached_result(cache)):
                if all(
                    live_digest(self.kit.memory, path) == digest for path, digest in cached.sources
                ):
                    return cached
                self._state.discard_cached_result(cache)
            breaker = build_circuit_breaker_key(agent_id, model=cfg.model)
            if self._state.is_circuit_breaker_open(
                breaker, cfg.circuit_breaker_max_timeouts, cfg.circuit_breaker_cooldown_ms
            ):
                return RecallResult("timeout")
            result = await run_helper(agent, cfg, query, search, tools, read, current)
            result = replace(result, sources=tuple(sources.files.items()))
            if not current():
                raise _Expired()
            if result.status.startswith("timeout"):
                self._state.record_circuit_breaker_timeout(breaker)
            else:
                self._state.reset_circuit_breaker(breaker)
            if cache:
                self._state.set_cached_result(cache, result, cfg.cache_ttl_ms)
            return result

        if not (run_id and message_id and revision):
            return await resolve()
        handle = (run_id, key(repr((message_id, message))))
        if handle not in self._runs:
            if len(self._runs) >= 1000:
                return await resolve()
            self._runs[handle] = asyncio.create_task(resolve())
        return await self._runs[handle]
