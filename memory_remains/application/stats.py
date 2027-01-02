"""Opt-in counters for the host event stream of one turn."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from threading import Lock
from typing import Any, TypedDict

from memory_remains.memory_paths import is_daily_memory_path

from memory_remains.privacy import in_private_session


class _Snapshot(TypedDict):
    phases: list[str]
    promotions: int
    recalls: int


class TurnStats:
    """Pass one instance as on_event and call snapshot after the turn's work drains.

    Keep only known phase names and counts, never event payloads or user text.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._private = in_private_session()
        self._phases: list[str] = []
        self._promotions = self._recalls = 0
        self.search_hits = self.promoted_hits = 0

    def note_matches(self, results: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Project authorized live hits onto daily and long-term note fields.

        Only counts stay on the collector. Returned snippets may contain user text.
        Keep them within the same authorization scope as the original live result.
        """
        if self._private or in_private_session():
            return []
        matches = []
        promoted = 0
        for row in results:
            path = row.get("path")
            if not isinstance(path, str) or (
                path != "MEMORY.md" and not is_daily_memory_path(path)
            ):
                continue
            snippet = row.get("snippet", "")
            if not isinstance(snippet, str):
                continue
            if path == "MEMORY.md" and "source=memory/" in snippet:
                promoted += 1
            matches.append({key: row[key] for key in ("path", "snippet", "score") if key in row})
        with self._lock:
            self.search_hits = len(results)
            self.promoted_hits = promoted
        return matches

    def __call__(self, event: Mapping[str, object]) -> None:
        if self._private or in_private_session():
            return
        kind = event.get("type")
        with self._lock:
            if kind == "memory.recall.recorded":
                self._recalls += 1
            elif kind == "memory.promotion.applied":
                applied = event.get("applied")
                if type(applied) is int and applied > 0:
                    self._promotions += applied
            elif kind == "memory.dream.completed" and event.get("outcome") == "completed":
                phase = event.get("phase")
                if type(phase) is str and phase in ("light", "rem", "deep"):
                    self._phases.append(phase)

    def snapshot(self) -> _Snapshot:
        """Return a detached snapshot safe for application diagnostics."""
        if self._private or in_private_session():
            return {"phases": [], "promotions": 0, "recalls": 0}
        with self._lock:
            return {
                "phases": self._phases.copy(),
                "promotions": self._promotions,
                "recalls": self._recalls,
            }
