"""Opt-in application memory. The core tools and their default policies stay independent."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from memory_remains.client import DEFAULT_MEMORY_MD_TEMPLATE
from memory_remains.embeddings import EmbeddingProvider
from memory_remains.live import SubjectMemory, _validate_safe_id
from memory_remains.preemptive_compaction import estimate_string_token_pressure

from .context import Decision, RecallContext, RecallQuality, Resolver, select_context
from .postgres import PostgresConflictError, PostgresStorage
from .preferences import Preferences, is_private, model_extractor, private_sessions
from .records import MemoryRecord, RecordStore
from .session import ApplicationSession

__all__ = [
    "ApplicationMemory",
    "ApplicationSession",
    "Decision",
    "MemoryRecord",
    "PostgresConflictError",
    "PostgresStorage",
    "Preferences",
    "RecallContext",
    "RecallQuality",
    "RecordStore",
    "WorkspaceStorage",
    "model_extractor",
]


class WorkspaceStorage(Protocol):
    """Supply a tenant-scoped workspace parent and persist it on successful exit."""

    def workspace(self, subject_id: str) -> AbstractContextManager[Path]: ...


class ApplicationMemory:
    """Wrap a caller-owned subject, or use open() to manage its lifetime."""

    def __init__(self, subject: SubjectMemory):
        self._subject: SubjectMemory | None = subject

    @property
    def subject(self) -> SubjectMemory:
        if self._subject is None:
            raise RuntimeError("application memory is closed")
        return self._subject

    @property
    def records(self) -> RecordStore:
        return RecordStore(self.subject.memory.workspace.root)

    @property
    def preferences(self) -> Preferences:
        return Preferences(self.subject)

    def session(self, *, session_id: str, private: bool = False) -> ApplicationSession:
        """Bind a session key and a trusted privacy decision for a block of operations."""
        return ApplicationSession(self, session_id=session_id, private=private)

    @classmethod
    @contextmanager
    def open(
        cls,
        *,
        subject_id: str,
        workspace_dir: str | Path | None = None,
        storage: WorkspaceStorage | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        dreaming: bool = False,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> Iterator[ApplicationMemory]:
        """Open exactly one local or storage-backed subject. Drain Dreaming before publication."""
        _validate_safe_id(subject_id, label="subject_id")
        if storage is not None:
            if workspace_dir is not None:
                raise ValueError("supply either workspace_dir or storage")
            workspace = storage.workspace(subject_id)
        elif workspace_dir is not None:
            workspace = nullcontext(Path(workspace_dir))
        else:
            raise ValueError("supply workspace_dir or storage")
        with workspace as root:
            folder = root / "subjects"
            if folder.is_symlink() or (folder / subject_id).is_symlink():
                raise ValueError("subject directories must not be symbolic links")
            with SubjectMemory.open(
                workspace_dir=root,
                subject_id=subject_id,
                embedding_provider=embedding_provider,
                dreaming=dreaming,
                on_event=on_event,
            ) as subject:
                handle = cls(subject)
                try:
                    yield handle
                finally:
                    handle._subject = None

    def remember(
        self,
        text: str,
        *,
        session_id: str,
        reference_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MemoryRecord:
        """Index an approved fact. Supply a stable ID for retries and edits."""
        if is_private(self.subject, session_id):
            raise ValueError("cannot remember a private turn")
        return self.records.remember(
            text,
            reference_id=uuid4().hex if reference_id is None else reference_id,
            session_id=session_id,
            metadata=metadata,
        )

    def remember_turn(
        self,
        user_message: str,
        assistant_response: str,
        *,
        session_id: str,
        select: Callable[[str, str], str | None],
        reference_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MemoryRecord | None:
        """Only store what the host selects. Returning None rejects this turn."""
        if is_private(self.subject, session_id):
            return None
        text = select(user_message, assistant_response)
        if text is None:
            return None
        return self.remember(
            text, session_id=session_id, reference_id=reference_id, metadata=metadata
        )

    def recall(
        self,
        query: str,
        *,
        session_id: str,
        token_budget: int = 1500,
        match_limit: int = 4,
        recent_limit: int = 0,
        candidate_limit: int = 20,
        exclude_ids: Collection[str] = (),
        resolver: Resolver | None = None,
        include_notes: bool | None = None,
        include_preferences: bool | None = None,
        count_tokens: Callable[[str], int] = estimate_string_token_pressure,
    ) -> RecallContext:
        """Build a prompt with selected records, approved preferences and optional core notes.

        An external resolver receives unique IDs. Only its returned text is eligible. Core
        notes and preferences bypass the resolver and default to off when it is present.
        The memory budget excludes the current question. Pass a tokenizer for a model-specific count.
        """
        if not isinstance(query, str) or not query.strip() or "\x00" in query:
            raise ValueError("query must be nonempty text without NUL characters")
        for limit in (token_budget, match_limit, recent_limit, candidate_limit):
            if type(limit) is not int or not 0 <= limit < 2**63:
                raise ValueError("limits must be nonnegative integers")
        if is_private(self.subject, session_id):
            return RecallContext(query, "", 0, ())

        matches = self.records.search(query, limit=candidate_limit) if match_limit else []
        recent = self.records.recent(limit=recent_limit) if recent_limit else []
        blocked = private_sessions(self.subject, {r.session_id for r in (*matches, *recent)})
        notes = []
        if include_notes is None:
            include_notes = resolver is None
        if include_preferences is None:
            include_preferences = resolver is None
        if include_notes:
            search = self.subject.memory.search(
                query, corpus="memory", agent_session_key=session_id
            )
            for hit in search.get("results", []):
                if hit["path"] == "USER.md":
                    continue
                body = hit["snippet"].removesuffix(f"Source: {hit.get('citation')}").strip()
                if hit["path"] == "MEMORY.md" and body == DEFAULT_MEMORY_MD_TEMPLATE.strip():
                    continue
                notes.append(hit)
        return select_context(
            query,
            matches=[r for r in matches if r.session_id not in blocked],
            recent=[r for r in recent if r.session_id not in blocked],
            notes=notes,
            preferences=self.preferences.items() if include_preferences else (),
            exclude_ids=exclude_ids,
            resolver=resolver,
            token_budget=token_budget,
            match_limit=match_limit,
            count_tokens=count_tokens,
        )
