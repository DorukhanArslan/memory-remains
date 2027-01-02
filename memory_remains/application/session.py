"""Bind application operations to one trusted session decision."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from contextvars import Token
from typing import TYPE_CHECKING, Any

from memory_remains.live import SessionSummaryResult
from memory_remains.privacy import enter_session, in_private_session, is_private, leave_session

if TYPE_CHECKING:
    from . import ApplicationMemory
    from .context import RecallContext
    from .preferences import Preferences
    from .records import MemoryRecord


class ApplicationSession:
    """Use with a context manager. Private admission also follows the bound handle."""

    def __init__(self, app: ApplicationMemory, *, session_id: str, private: bool = False):
        if type(private) is not bool:
            raise TypeError("private must be a boolean")
        self._app = app
        self._session_id = session_id
        self._private = private or in_private_session()
        self._token: Token[bool] | None = None

    def __enter__(self) -> ApplicationSession:
        if self._token is not None:
            raise RuntimeError("application session is already active")
        self._private = is_private(self._app.subject, self._session_id, incognito=self._private)
        self._token = enter_session(self._private)
        return self

    def __exit__(self, *exc: object) -> None:
        assert self._token is not None
        leave_session(self._token)
        self._token = None

    @property
    def private(self) -> bool:
        if self._token is None:
            raise RuntimeError("application session is not active")
        return self._private or is_private(self._app.subject, self._session_id)

    @property
    def preferences(self) -> Preferences:
        settings = self._app.preferences
        settings._session_id = self._session_id
        settings._private = self.private
        return settings

    def recall(self, query: str, **options: Any) -> RecallContext:
        if self.private:
            from .context import RecallContext

            return RecallContext(query, "", 0, ())
        return self._app.recall(query, session_id=self._session_id, **options)

    def recall_authorized(self, query: str, **options: Any) -> tuple[MemoryRecord, ...]:
        """Select from a host-approved snapshot unless this session is private."""
        if self.private:
            return ()
        return self._app.recall_authorized(query, session_id=self._session_id, **options)

    def remember(self, text: str, **options: Any) -> MemoryRecord:
        if self.private:
            raise ValueError("cannot remember a private turn")
        return self._app.remember(text, session_id=self._session_id, **options)

    def remember_turn(
        self,
        user_message: str,
        assistant_response: str,
        *,
        select: Callable[[str, str], str | None],
        **options: Any,
    ) -> MemoryRecord | None:
        if self.private:
            return None
        return self._app.remember_turn(
            user_message, assistant_response, select=select, session_id=self._session_id, **options
        )

    def record_session_summary(self, **options: Any) -> SessionSummaryResult:
        return self._app.subject.record_session_summary(
            session_id=self._session_id, incognito=self.private, **options
        )

    def async_record_session_summary(
        self, **options: Any
    ) -> Coroutine[Any, Any, SessionSummaryResult]:
        # Capture the decision at submission even if the coroutine is awaited after exit.
        return self._app.subject.async_record_session_summary(
            session_id=self._session_id, incognito=self.private, **options
        )
