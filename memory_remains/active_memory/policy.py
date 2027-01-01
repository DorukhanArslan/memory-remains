"""Pure Active Memory policies from OpenClaw v2026.12.4. See LICENSE.openclaw."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from string import Template
from threading import local

import quickjs  # type: ignore[import-untyped]

from memory_remains.bootstrap._js import (
    JS_NON_SPACE,
    JS_SPACE,
    JS_WHITESPACE,
    js_trim,
    js_trim_end,
    js_truthy,
    reject_json_constant,
    slice_utf16_safe,
    truncate_utf16_safe,
    utf16_len,
    utf16_slice,
)

from ._policy_literals import (
    INSTRUCTIONS,
    MATCH_TABLES,
    NO_RECALL_VALUES,
    STRUCTURED_MEMORY_EMPTY_STATUSES,
    STRUCTURED_MEMORY_FAILURE_STATUSES,
    STYLE_LINES,
)

_CONTEXT = "Context:"
_OPEN = "<active_memory_plugin>"
_CLOSE = "</active_memory_plugin>"
_OUTCOMES = {
    "skipped-no-recall-intent": (
        "Active Memory intentionally skipped deep recall because this turn did not ask for past context."
    ),
    "unavailable": (
        "Active Memory could not retrieve memory for this turn. Do not assume that no relevant memory exists."
    ),
}

# Match the reference regexes once per thread, including their flags. Only JSON
# data passes the JS boundary. No caller text becomes part of the program.
_MATCH = (
    MATCH_TABLES
    + r"""
(wire, summary) => {
  const text = JSON.parse(wire);
  if (summary) return TIMEOUT_BOILERPLATE_PATTERNS.some(p => p.test(text)) ||
                      ASSISTANT_CHITCHAT_PATTERNS.some(p => p.test(text));
  return RECALL_INTENT_PATTERNS.some(p => p.test(text)) ||
    LOCALIZED_RECALL_INTENT_PATTERNS.some(({intent, future, retrospective}) =>
      intent.test(text) && (!future.test(text) || retrospective.test(text)));
}
"""
)
_state = local()
_SPACE_RUN = re.compile(JS_SPACE + "+")


def _matches(text: str, *, summary: bool = False) -> bool:
    if not hasattr(_state, "match"):
        _state.context = quickjs.Context()
        _state.match = _state.context.eval(_MATCH)
    return bool(_state.match(json.dumps(text, ensure_ascii=True), summary))


def _single_line(text: str) -> str:
    return _SPACE_RUN.sub(" ", js_trim(text))


def has_recall_intent(message: str) -> bool:
    """Apply the pinned multilingual intent patterns and future-reminder exclusions."""
    normalized = _single_line(message)
    return bool(normalized) and _matches(normalized)


def resolve_recall_escalation_decision(
    message: str, *, mode: str = "escalate", has_strong_lane_one_hit: bool = False
) -> str:
    if mode == "off":
        return "mode-off"
    if mode == "always":
        return "recall"
    if has_strong_lane_one_hit:
        return "strong-lane-one-hit"
    return "recall" if has_recall_intent(message) else "no-recall-intent"


def build_prompt_prefix(summary: str) -> str:
    escaped = (
        summary.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )
    return "\n".join((_CONTEXT, _OPEN, escaped, _CLOSE))


def build_recall_outcome_prefix(outcome: str) -> str:
    return build_prompt_prefix(_OUTCOMES[outcome])


def build_recall_prompt(
    query: str,
    search_query: str,
    *,
    prompt_style: str = "balanced",
    tools_allow: Sequence[str] = ("memory_search", "memory_get"),
    max_summary_chars: int = 220,
    prompt_override: str | None = None,
    prompt_append: str | None = None,
) -> str:
    """Prepare the private helper's instructions and separate its two query inputs."""
    default = Template(INSTRUCTIONS).substitute(
        tools=", ".join(tools_allow),
        style=prompt_style,
        style_lines="\n".join(STYLE_LINES.get(prompt_style, STYLE_LINES["balanced"])),
        max_chars=max_summary_chars,
    )
    sections = [default if prompt_override is None else prompt_override]
    if prompt_append:
        sections.append(f"Additional operator instructions:\n{prompt_append}")
    return "\n\n".join(
        (
            "\n\n".join(s for s in sections if s),
            f"Bounded memory search query:\n{search_query}",
            f"Conversation context:\n{query}",
        )
    )


def normalize_active_summary(raw_reply: str) -> str | None:
    text = _single_line(raw_reply)
    return None if text.lower() in NO_RECALL_VALUES or _matches(text, summary=True) else text


def truncate_summary(summary: str, max_chars: int) -> str:
    """Keep whole words where possible and never split a surrogate pair."""
    text = js_trim(summary)
    if utf16_len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return "\u2026" if max_chars == 1 else ""
    bound = max_chars - 1
    bounded = js_trim_end(truncate_utf16_safe(text, bound))
    if utf16_slice(text, bound, bound + 1) not in JS_WHITESPACE:
        raw = js_trim_end(utf16_slice(text, 0, bound))
        last = re.search(JS_SPACE + JS_NON_SPACE + "*$", raw)
        if last and last.start() > 0:
            bounded = js_trim_end(raw[: last.start()])
    return bounded + "\u2026"


def extract_text_content_parts(content: object) -> list[str]:
    if isinstance(content, str):
        return [content] if js_trim(content) else []
    if not isinstance(content, list):
        return []
    parts = []
    for item in content:
        text = item
        if isinstance(item, Mapping):
            text = item.get("text")
            if not isinstance(text, str) and item.get("type") == "text":
                text = item.get("content")
        if isinstance(text, str) and (part := js_trim(text)):
            parts.append(part)
    return parts


def extract_text_content(content: object) -> str:
    return js_trim(" ".join(extract_text_content_parts(content)))


def _status(source: Mapping[str, object]) -> str:
    raw = source.get("status")
    if not isinstance(raw, str):
        return ""
    return re.sub(f"(?:{JS_SPACE}|-)+", "_", js_trim(raw).lower())


def read_explicit_memory_evidence(source: Mapping[str, object]) -> bool | None:
    if _status(source) in STRUCTURED_MEMORY_EMPTY_STATUSES:
        return False
    arrays = [v for k in ("results", "memories", "items") if isinstance(v := source.get(k), list)]
    if arrays:
        return any(arrays)
    counts = [
        v
        for k in ("count", "matches", "memoryCount", "resultCount", "totalMatches")
        if isinstance(v := source.get(k), (int, float))
        and not isinstance(v, bool)
        and (isinstance(v, int) or math.isfinite(v))
    ]
    if counts:
        return any(v > 0 for v in counts)
    flags = (source.get("found"), source.get("hasResults"))
    if any(isinstance(v, bool) for v in flags):
        return any(v is True for v in flags)
    return None


def read_structured_memory_failure(source: object) -> bool | None:
    if not isinstance(source, Mapping):
        return None
    if _status(source) in STRUCTURED_MEMORY_FAILURE_STATUSES:
        return True
    if not any(k in source for k in ("disabled", "unavailable", "success", "error")):
        return None
    return (
        source.get("disabled") is True
        or source.get("unavailable") is True
        or source.get("success") is False
        or js_truthy(source.get("error"))
    )


def _structured_evidence(source: object) -> bool | None:
    if isinstance(source, list):
        return bool(source)
    return read_explicit_memory_evidence(source) if isinstance(source, Mapping) else None


def _content_state(
    content: object, read: Callable[[object], bool | None], decisive: bool
) -> bool | None:
    def parse(text: str) -> bool | None:
        try:
            value = json.loads(text, parse_constant=reject_json_constant, parse_int=float)
        except (ValueError, RecursionError):
            return None
        return read(value)

    parts = extract_text_content_parts(content)
    result = None
    for part in parts:
        state = parse(part)
        if state is decisive:
            return state
        if state is not None:
            result = state
    if len(parts) > 1:
        joined = parse(js_trim(" ".join(parts)))
        if joined is not None:
            return joined
    return result


def read_structured_memory_evidence_from_content(content: object) -> bool | None:
    return _content_state(content, _structured_evidence, False)


def read_structured_memory_failure_from_content(content: object) -> bool | None:
    return _content_state(content, read_structured_memory_failure, True)


_MAX_QUERY = 4_000
_MAX_SEARCH = 480
_NOISE = re.compile(
    rf"^(?:\U0001f9e9{JS_SPACE}*active memory:|\U0001f50e{JS_SPACE}*active memory debug:"
    rf"|\U0001f9e0{JS_SPACE}*memory search:|memory search:|active memory debug:|active memory:)",
    re.I | re.ASCII,
)
_SEARCH_NOISE = re.compile(
    r"^(?:(?:conversation info|sender|untrusted context)\b"
    r"|(?:source: external|---|untrusted discord message body)$"
    rf"|\u26a0\ufe0f?{JS_SPACE}*Agent couldn't generate a response|Please try again\.?$)",
    re.I | re.ASCII,
)
_EXTERNAL = re.compile(
    r"<<<EXTERNAL_UNTRUSTED_CONTENT\b[^>]*>>>.*?<<<END_EXTERNAL_UNTRUSTED_CONTENT\b[^>]*>>>",
    re.DOTALL | re.ASCII,
)
_FENCE = re.compile(r"\x60{3}.*?\x60{3}", re.DOTALL)
_RECALLED = re.compile(
    r"<active_memory_plugin>.*?</active_memory_plugin>", re.I | re.DOTALL | re.ASCII
)


def _strip_noise(text: str, *, injected_only: bool = False) -> str:
    # Only remove complete generated prefixes from user messages. A user can
    # legitimately discuss these tags or paste a previous search trace.
    lines = [js_trim(line) for line in text.split("\n")]
    cleaned = []
    i = 0
    can_close = True
    while i < len(lines):
        line = lines[i]
        start = i + 1 if line == _CONTEXT else i
        if (
            can_close
            and (not injected_only or line == _CONTEXT)
            and start < len(lines)
            and lines[start] == _OPEN
        ):
            try:
                i = lines.index(_CLOSE, start + 1) + 1
                continue
            except ValueError:
                # No future opener can match either. Avoid rescanning the same tail.
                can_close = False
        if line and (injected_only or (line not in (_CONTEXT, _CLOSE) and not _NOISE.match(line))):
            cleaned.append(line)
        i += 1
    return _single_line(" ".join(cleaned))


def extract_recent_turns(messages: Iterable[object]) -> list[dict[str, str]]:
    turns = []
    for message in messages:
        if not isinstance(message, Mapping) or message.get("role") not in ("assistant", "user"):
            continue
        role = message["role"]
        raw = extract_text_content(message.get("content"))
        if text := _strip_noise(raw, injected_only=role == "user"):
            turns.append({"role": role, "text": text})
    return turns


def build_query(
    message: str,
    recent_turns: Sequence[Mapping[str, str]] = (),
    *,
    query_mode: str = "recent",
    recent_user_turns: int = 2,
    recent_assistant_turns: int = 1,
    recent_user_chars: int = 220,
    recent_assistant_chars: int = 180,
) -> str:
    """Build a 4,000-unit helper query, preserving the latest message first."""
    latest = js_trim(message)
    if utf16_len(latest) > _MAX_QUERY:
        marker = "\n[Middle of current request omitted]\n"
        available = _MAX_QUERY - len(marker)
        head = (available + 1) // 2
        return (
            truncate_utf16_safe(latest, head) + marker + slice_utf16_safe(latest, head - available)
        )
    if query_mode == "message":
        return latest
    full = query_mode == "full"
    remaining = {"user": recent_user_turns, "assistant": recent_assistant_turns}
    limits = {"user": recent_user_chars, "assistant": recent_assistant_chars}
    selected = []
    for turn in reversed(recent_turns):
        role = turn["role"]
        if role not in remaining or (not full and remaining[role] <= 0):
            continue
        remaining[role] -= 1
        text = _single_line(turn["text"])
        if not full:
            text = truncate_utf16_safe(text, limits[role])
        if full or text:
            selected.append(f"{role}: {text}")
    if not selected:
        return latest
    header = "Full conversation context:\n" if full else "Recent conversation tail:\n"
    history = "\n".join(reversed(selected))
    suffix = "\n\nLatest user message:\n" + latest
    available = _MAX_QUERY - len(header) - utf16_len(suffix)
    if utf16_len(history) <= available:
        return header + history + suffix
    marker = "[Older conversation content omitted]\n"
    available -= len(marker)
    return (
        header + marker + slice_utf16_safe(history, -available) + suffix
        if available > 0
        else latest
    )


def _search_lines(text: str) -> str:
    lines = (js_trim(line) for line in text.split("\n"))
    return " ".join(
        line for line in lines if line and line != _CONTEXT and not _SEARCH_NOISE.match(line)
    )


def _clamp(text: str) -> str:
    return js_trim(truncate_utf16_safe(_single_line(text), _MAX_SEARCH))


def build_search_query(message: str, recent_turns: Sequence[Mapping[str, str]] = ()) -> str:
    """Keep the local lookup distinct from the longer helper-agent context."""
    cleaned = _RECALLED.sub(" ", _FENCE.sub(" ", _EXTERNAL.sub(" ", message)))
    latest = _clamp(_search_lines(cleaned))
    if utf16_len(latest) < 12:
        for turn in reversed(recent_turns):
            if turn["role"] == "user" and js_trim(turn["text"]) != js_trim(message):
                prior = _clamp(_search_lines(_strip_noise(turn["text"])))
                context = js_trim(truncate_utf16_safe(prior, 120))
                return _clamp(f"{context} {latest}" if context else latest)
    # The reference falls back to the bounded original if cleaning erased it.
    # Input filtering and consent therefore belong before calling the plugin.
    return latest or _clamp(message)
