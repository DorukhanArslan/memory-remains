"""Ground callback summaries against tool evidence as in OpenClaw v2026.12.4.

The host supplies settled results in memory. No raw helper transcript or model
reply is persisted or retained with the normalized result.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from memory_remains.bootstrap._js import JS_SPACE, JS_SPACE_CLASS, js_trim, reject_json_constant

from .policy import (
    extract_text_content,
    normalize_active_summary,
    read_explicit_memory_evidence,
    read_structured_memory_evidence_from_content,
    read_structured_memory_failure,
    read_structured_memory_failure_from_content,
    truncate_summary,
)


@dataclass(frozen=True, slots=True)
class RecallResult:
    status: str
    summary: str | None = field(default=None, repr=False)
    elapsed_ms: int = 0
    sources: tuple[tuple[str, str], ...] = field(default=(), repr=False)


def _grounded(raw_reply: str, usable: bool, limit: int) -> str | None:
    summary = normalize_active_summary(raw_reply) if usable is True else None
    return truncate_summary(summary, limit) if summary else None


def build_subagent_recall_result(
    raw_reply: str,
    *,
    has_usable_memory_result: bool,
    result_status: str | None = None,
    has_unavailable_memory_search_result: bool = False,
    search_error: bool = False,
    elapsed_ms: int = 0,
    max_summary_chars: int = 220,
) -> RecallResult:
    """An earlier successful search can ground a completed reply after a later outage."""
    if result_status == "failed":
        return RecallResult("failed", elapsed_ms=elapsed_ms)
    summary = _grounded(raw_reply, has_usable_memory_result, max_summary_chars)
    if summary is not None:
        return RecallResult("ok", summary, elapsed_ms)
    unavailable = (
        result_status == "unavailable" or search_error or has_unavailable_memory_search_result
    )
    return RecallResult(
        "unavailable" if unavailable else "no_relevant_memory", elapsed_ms=elapsed_ms
    )


def build_timeout_recall_result(
    raw_reply: str | None = None,
    *,
    has_usable_memory_result: bool,
    result_status: str | None = None,
    has_unavailable_memory_search_result: bool = False,
    search_error: bool = False,
    settled: bool = True,
    cleanup_failed: bool = False,
    elapsed_ms: int = 0,
    max_summary_chars: int = 220,
) -> RecallResult:
    """Only a settled, grounded partial reply survives a timeout and clean teardown."""
    if (
        settled is True
        and not cleanup_failed
        and result_status != "failed"
        and not search_error
        and not has_unavailable_memory_search_result
    ):
        summary = _grounded(raw_reply or "", has_usable_memory_result, max_summary_chars)
        if summary is not None:
            return RecallResult("timeout_partial", summary, elapsed_ms)
    return RecallResult("timeout", elapsed_ms=elapsed_ms)


def _text(value: object) -> str:
    return js_trim(value) if isinstance(value, str) else ""


def _positive(value: object) -> bool:
    return (type(value) is int and value > 0) or (
        type(value) is float and math.isfinite(value) and value > 0
    )


def _expanded(value: object) -> bool:
    return (
        isinstance(value, Mapping)
        and _positive(value.get("expandedSummaryCount"))
        and bool(_text(value.get("answer")))
    )


def _usable(name: str, details: Mapping[str, object], content: object) -> bool:
    text = extract_text_content(content)
    if name == "memory_search":
        results = details.get("results")
        if isinstance(results, list):
            return bool(results)
        # Capped transcripts can still contain the beginning of a nonempty results array.
        return bool(
            re.search(rf'"results"{JS_SPACE}*:{JS_SPACE}*\[{JS_SPACE}*[^{JS_SPACE_CLASS}\]]', text)
        )
    if name == "memory_recall":
        memories = details.get("memories")
        return (
            bool(memories)
            if isinstance(memories, list)
            else bool(re.match(r"Found [1-9][0-9]* memories:", text))
        )
    if name == "memory_get":
        return bool(
            _text(details.get("text")) or re.search(rf'"text"{JS_SPACE}*:{JS_SPACE}*"(?!")', text)
        )
    if name == "lcm_grep":
        return _positive(details.get("totalMatches")) or bool(
            re.search(
                rf"^## LCM Grep Results.*^\*\*Total matches:\*\*{JS_SPACE}+[1-9][0-9]*$",
                text,
                re.M | re.S,
            )
        )
    if name == "lcm_describe":
        return (
            bool(_text(details.get("id"))) and _text(details.get("type")) in ("summary", "file")
        ) or bool(re.search(rf"^(?:LCM_SUMMARY |## LCM File: )[^{JS_SPACE_CLASS}]+", text, re.M))
    if name == "lcm_expand_query":
        if _expanded(details):
            return True
        try:
            return _expanded(json.loads(text, parse_constant=reject_json_constant))
        except (ValueError, RecursionError):
            return False
    return (
        bool(text)
        and read_explicit_memory_evidence(details) is not False
        and read_structured_memory_evidence_from_content(content) is not False
    )


def read_memory_tool_result_evidence(
    tool_name: str,
    result: object,
    *,
    is_error: bool = False,
    tools_allow: Sequence[str] = ("memory_search", "memory_get"),
) -> tuple[bool, bool]:
    """Return (usable, unavailable) from a trusted tool's native result envelope."""
    name = _text(tool_name).lower()
    if not name or name not in tools_allow:
        return False, False
    record = result if isinstance(result, Mapping) else {}
    content = record.get("content")
    if not isinstance(content, list):
        content = _text(record.get("detailedContent")) or _text(content)
    raw_details = record.get("details")
    details = raw_details if isinstance(raw_details, Mapping) else {}
    if (
        is_error
        or read_structured_memory_failure(details) is True
        or read_structured_memory_failure_from_content(content) is True
    ):
        return False, True
    return _usable(name, details, content), False
