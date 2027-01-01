"""Opt-in application memory. The core tools and their default policies stay independent."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
from typing import Any, Protocol, Literal
from uuid import uuid4

from memory_remains.client import DEFAULT_MEMORY_MD_TEMPLATE
from memory_remains.embeddings import EmbeddingProvider
from memory_remains.live import SubjectMemory, _validate_safe_id
from memory_remains.preemptive_compaction import estimate_string_token_pressure

from .archive import BatchEmbeddingProvider, recall_authorized
from .stats import TurnStats
from .staging import stage_subject_update
from .context import Decision, RecallContext, RecallQuality, Resolver, select_context
from .postgres import PostgresConflictError, PostgresStorage
from .preferences import (
    PreferenceSnapshot,
    Preferences,
    is_private,
    model_extractor,
    private_sessions,
)
from .records import MemoryRecord, RecordStore, SyncResult, SearchBackend
from .session import ApplicationSession
from .provenance import ForgetResult, forget, forget_many, publish_daily
from .native import NativePostgresStorage, PostgresCapabilityError
from .retrieval import Authorization, EmbeddingUnavailable, rank

__all__ = [
    "ApplicationMemory",
    "ApplicationSession",
    "BatchEmbeddingProvider",
    "PreferenceSnapshot",
    "TurnStats",
    "stage_subject_update",
    "Decision",
    "ForgetResult",
    "EmbeddingUnavailable",
    "MemoryRecord",
    "PostgresConflictError",
    "PostgresStorage",
    "NativePostgresStorage",
    "PostgresCapabilityError",
    "Preferences",
    "RecallContext",
    "RecallQuality",
    "RecordStore",
    "WorkspaceStorage",
    "SearchBackend",
    "SyncResult",
    "model_extractor",
]


class WorkspaceStorage(Protocol):
    """Supply a tenant-scoped workspace parent and persist it on successful exit."""

    def workspace(self, subject_id: str) -> AbstractContextManager[Path]: ...


class ApplicationMemory:
    """Wrap a caller-owned subject, or use open() to manage its lifetime."""

    def __init__(
        self,
        subject: SubjectMemory,
        *,
        storage: NativePostgresStorage | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        search_mode: str = "keyword",
        vector_weight: float = 0.7,
        text_weight: float = 0.3,
        embedding_fallback: str = "error",
        user_directive_mode: Literal["history", "current"] = "history",
    ):
        self._subject: SubjectMemory | None = subject
        self._directive_mode = user_directive_mode
        self._records = RecordStore(
            subject.memory.workspace.root,
            subject=subject,
            backend=storage.backend(subject.subject_id) if storage is not None else None,
            embedding_provider=embedding_provider,
            search_mode=search_mode,
            vector_weight=vector_weight,
            text_weight=text_weight,
            embedding_fallback=embedding_fallback,
        )

    @property
    def subject(self) -> SubjectMemory:
        if self._subject is None:
            raise RuntimeError("application memory is closed")
        return self._subject

    @property
    def records(self) -> RecordStore:
        if self._subject is None:
            raise RuntimeError("application memory is closed")
        return self._records

    @property
    def preferences(self) -> Preferences:
        return Preferences(
            self.subject,
            forgotten=self.records._blocked_sources,
            user_directive_mode=self._directive_mode,
        )

    def session(self, *, session_id: str, private: bool = False) -> ApplicationSession:
        """Bind a session key and a trusted privacy decision for a block of operations."""
        return ApplicationSession(self, session_id=session_id, private=private)

    @classmethod
    @contextmanager
    def temporary(cls, **options: Any) -> Iterator[ApplicationMemory]:
        """Rank a single authorized snapshot in a disposable local workspace."""
        with (
            TemporaryDirectory() as root,
            cls.open(workspace_dir=root, subject_id="temporary", **options) as app,
        ):
            yield app

    @classmethod
    @contextmanager
    def open(
        cls,
        *,
        subject_id: str,
        workspace_dir: str | Path | None = None,
        storage: WorkspaceStorage | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        search_mode: str = "keyword",
        vector_weight: float = 0.7,
        text_weight: float = 0.3,
        embedding_fallback: str = "error",
        user_directive_mode: Literal["history", "current"] = "history",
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
            native = storage if isinstance(storage, NativePostgresStorage) else None
            # Preserve the 0.4 core provider in the default mode. Opting into record
            # embeddings does not grant that provider independent file access.
            with (
                native.open_subject(
                    workspace_dir=root,
                    subject_id=subject_id,
                    embedding_provider=embedding_provider,
                    dreaming=dreaming,
                    on_event=on_event,
                    search_mode=search_mode,
                    vector_weight=vector_weight,
                    text_weight=text_weight,
                    embedding_fallback=embedding_fallback,
                )
                if native
                else SubjectMemory.open(
                    workspace_dir=root,
                    subject_id=subject_id,
                    embedding_provider=embedding_provider if search_mode == "keyword" else None,
                    dreaming=dreaming,
                    on_event=on_event,
                )
            ) as subject:
                handle = cls(
                    subject,
                    storage=native,
                    user_directive_mode=user_directive_mode,
                    embedding_provider=embedding_provider,
                    search_mode=search_mode,
                    vector_weight=vector_weight,
                    text_weight=text_weight,
                    embedding_fallback=embedding_fallback,
                )
                try:
                    yield handle
                finally:
                    handle._subject = None

    def forget(
        self, *, reference_id: str, cascade: bool = True, dry_run: bool = False
    ) -> ForgetResult:
        """Retire a source and its tracked descendants. Preview with dry_run=True."""
        return forget(self, reference_id, cascade, dry_run)

    def forget_many(self, *, reference_ids: Collection[str], dry_run: bool = False) -> ForgetResult:
        """Retire multiple external sources and their tracked descendants in one pass."""
        return forget_many(self, reference_ids, dry_run)

    recall_authorized = recall_authorized

    def publish_daily(self, reference_id: str, *, resolver: Resolver, date: str | None = None):
        """Opt in to independent core recall and Dreaming for a reviewed record."""
        return publish_daily(self, reference_id, resolver, date)

    def remember(
        self,
        text: str,
        *,
        session_id: str,
        reference_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        source_ids: Collection[str] = (),
    ) -> MemoryRecord:
        """Index an approved fact. Supply a stable ID for retries and edits."""
        if is_private(self.subject, session_id):
            raise ValueError("cannot remember a private turn")
        return self.records.remember(
            text,
            reference_id=uuid4().hex if reference_id is None else reference_id,
            session_id=session_id,
            metadata=metadata,
            source_ids=source_ids,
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
        allowed_ids: Collection[str] | None = None,
        strict_min_score: bool = False,
        min_score: float = 0.0,
        min_vector_score: float = 0.0,
        keyword_min_score: float | None = None,
        focused: bool = False,
        independent_sources: bool = False,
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

        access = Authorization(resolver, allowed_ids, exclude_ids)
        diagnostics: list[Decision] = []
        matches = (
            rank(
                self.records,
                query,
                candidate_limit,
                access,
                strict_min_score,
                min_score,
                focused,
                min_vector_score,
                diagnostics,
                keyword_min_score=keyword_min_score,
            )
            if match_limit
            else []
        )
        recent = self.records.recent(limit=recent_limit) if recent_limit else []
        if strict_min_score and recent:
            # A strict request cannot fill unscored slots from recency.
            passed = {r.reference_id for r in matches}
            recent = [r for r in recent if r.reference_id in passed]
        if diagnostics and recent:
            rejected = {
                d.reference_id
                for d in diagnostics
                if d.reason in ("weak_overlap", "below_threshold")
            }
            recent = [r for r in recent if r.reference_id not in rejected]
        blocked = private_sessions(self.subject, {r.session_id for r in (*matches, *recent)})
        scope = allowed_ids is not None or resolver is not None
        if scope and not independent_sources:
            include_preferences = include_notes = False
        if access.allowed is not None:
            recent = [r for r in recent if access.permits(r.reference_id)]
        derived = [r for r in (*matches, *recent) if r.source_ids]
        if derived:
            approved = {r.reference_id for r in access.filter(derived)}
            matches = [r for r in matches if not r.source_ids or r.reference_id in approved]
            recent = [r for r in recent if not r.source_ids or r.reference_id in approved]
        notes = []
        if include_notes is None:
            include_notes = not scope and self.records.mode == "keyword"
        if include_preferences is None:
            include_preferences = not scope
        if include_notes:
            search = self.subject.memory.search(
                query, corpus="memory", agent_session_key=session_id
            )
            for hit in search.get("results", []):
                if hit["path"] == "USER.md" or (strict_min_score and hit["score"] < min_score):
                    continue
                body = hit["snippet"].removesuffix(f"Source: {hit.get('citation')}").strip()
                if hit["path"] == "MEMORY.md" and body == DEFAULT_MEMORY_MD_TEMPLATE.strip():
                    continue
                notes.append(hit)
        context = select_context(
            query,
            matches=[r for r in matches if r.session_id not in blocked],
            recent=[r for r in recent if r.session_id not in blocked],
            notes=notes,
            preferences=self.preferences.items() if include_preferences else (),
            exclude_ids=exclude_ids,
            resolver=access.resolve if resolver is not None else None,
            token_budget=token_budget,
            match_limit=match_limit,
            count_tokens=count_tokens,
        )
        return replace(context, decisions=(*context.decisions, *diagnostics))
