from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from memory_remains.bootstrap._js import js_trim
from memory_remains.flags import FeatureFlags
from memory_remains.project_name import workspace_state_dir


# The watcher debounce in OpenClaw src/agents/memory-search.ts.
DEFAULT_MEMORY_WATCH_DEBOUNCE_MS = 1500

SAFE_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class MemoryIndexRoot:
    """A Markdown indexing grant. MemoryConfig stores absolute, lexical paths."""

    path: str
    pattern: str | None = None
    evergreen: bool = False

    def matches(self, candidate: Path, *, directory: bool = False) -> bool:
        """Check selection only. Discovery and reading enforce file and link policy."""
        from memory_remains.workspace import _matches_extra_path

        root = Path(self.path)
        absolute = Path(os.path.abspath(candidate))
        return absolute.is_relative_to(root) and _matches_extra_path(
            (root, self.pattern), absolute, directory=directory
        )


_IndexRootInput = MemoryIndexRoot | str | Path | Mapping[str, object]


def _normalize_index_roots(
    workspace: Path, configured: Sequence[_IndexRootInput]
) -> tuple[MemoryIndexRoot, ...]:
    if not isinstance(configured, Sequence) or isinstance(configured, (str, bytes)):
        raise TypeError("index_extra_paths must be a sequence of indexing grants")
    if not configured:
        return ()
    base = Path(workspace).resolve()
    rules = {}
    for entry in configured:
        path: object
        pattern: object = None
        evergreen: object = False
        if isinstance(entry, MemoryIndexRoot):
            path, pattern, evergreen = entry.path, entry.pattern, entry.evergreen
        elif isinstance(entry, Mapping):
            if "path" not in entry or entry.keys() - {"path", "pattern", "evergreen"}:
                raise ValueError("Expected an index root with path, optional pattern and evergreen")
            path = entry["path"]
            pattern = entry.get("pattern")
            evergreen = entry.get("evergreen", False)
        else:
            path = entry
        if not isinstance(path, (str, Path)) or not isinstance(evergreen, bool):
            raise TypeError("An index root requires a path and a boolean evergreen policy")
        value = js_trim(str(path))
        if not value or "\0" in value:
            raise ValueError("An index root must be a nonempty path")
        if value == "~" or value.startswith(("~/", "~\\")):
            value = str(Path.home()) + "/" + value[2:]
        # A literal backslash would collide with a slash in the portable scope hash.
        if os.sep == "/" and "\\" in value:
            raise ValueError("Use native separators in index root paths")
        absolute = os.path.abspath(base / value)
        if os.sep == "/":
            # Node resolves a double leading slash to one POSIX root. Keeping
            # two would make a workspace alias fail lexical containment.
            absolute = "/" + absolute.lstrip("/")
        if pattern is not None:
            if not isinstance(pattern, str):
                raise TypeError("An index root pattern must be a string")
            pattern = js_trim(pattern).replace("\\", "/")
            if not pattern or "\0" in pattern or pattern.startswith("/") or ".." in pattern.split("/"):
                raise ValueError("An index root pattern must be nonempty and root-relative")
        # Lexical aliases share one rule. As in OpenClaw the last occurrence
        # decides recency, and different patterns for a root form a union.
        rules[absolute, pattern] = MemoryIndexRoot(absolute, pattern, evergreen)
    return tuple(rules.values())


class _IndexExtraPaths:
    """Dataclass descriptor accepting host input and exposing only immutable rules."""

    def __get__(
        self, instance: MemoryConfig | None, owner: type[MemoryConfig]
    ) -> tuple[MemoryIndexRoot, ...]:
        # Class access supplies the dataclass field default.
        return () if instance is None else instance.__dict__["index_extra_paths"]

    def __set__(self, instance: MemoryConfig, entries: Sequence[_IndexRootInput]) -> None:
        instance.__dict__["index_extra_paths"] = _normalize_index_roots(instance.workspace_dir, entries)


@dataclass(frozen=True)
class EmbeddingInputFormat:
    """Text prepended before query and document embeddings in the December profile."""

    query: str
    document: str


@dataclass(frozen=True)
class MemoryConfig:
    workspace_dir: Path
    agent_id: str = "main"
    store_path: Path | None = None
    citation_mode: str = "auto"
    memory_get_max_chars: int = 12_000
    memory_get_default_lines: int = 120
    # Hosts can override the search weights and reranking policy.
    vector_weight: float = 0.7
    text_weight: float = 0.3
    mmr_enabled: bool = True
    mmr_lambda: float = 0.7
    temporal_decay_enabled: bool = True
    temporal_decay_half_life_days: float = 30.0
    flags: FeatureFlags | None = None
    # Whether the memory tools search indexed session transcripts (OpenClaw
    # `memory.search.sources` containing "sessions"). Off: `corpus=sessions` is refused and a
    # search without a corpus covers memory files only. The index itself is the host's:
    # sessions are indexed when the workspace is given a state directory.
    session_search: bool = True
    # Resolved memorySearch.query defaults used by the raw model-facing tool.
    # Append new options so existing positional construction keeps its meaning.
    # Convenience clients may still pass their own explicit limits.
    search_max_results: int = 6
    search_min_score: float = 0.35
    embedding_input_format: EmbeddingInputFormat | None = None
    embedding_query_instruction: str | None = None

    # Separate from memory_get and tool description grants. Freeze nested
    # host input so an edit to a mapping cannot silently broaden the index.
    index_extra_paths: _IndexExtraPaths = _IndexExtraPaths()

    def effective_flags(self) -> FeatureFlags:
        """Resolve feature flags; explicit `flags` wins over legacy booleans."""
        if self.flags is not None:
            return self.flags
        return FeatureFlags(
            mmr=self.mmr_enabled,
            temporal_decay=self.temporal_decay_enabled,
        )

    def resolved_store_path(self) -> Path:
        """Return the configured index path or the workspace path for this agent."""
        if self.store_path is not None:
            return self.store_path
        if not SAFE_AGENT_ID_RE.match(self.agent_id):
            raise ValueError(f"agent_id is not filename-safe: {self.agent_id}")
        return workspace_state_dir(self.workspace_dir) / f"{self.agent_id}.sqlite"
