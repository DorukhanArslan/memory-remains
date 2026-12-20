"""OpenClaw v2026.12.4 memory-tool-contract.ts, buildMemoryPromptSection."""

from itertools import combinations

import pytest

from memory_remains.prompt_section import build_prompt_section


_TOOLS = ("memory_search", "memory_get", "sessions_search", "sessions_history")
_DEPENDS = (
    "When an answer depends on prior work, decisions, dates, people, preferences, or todos "
    "not already present in the current turn"
)
_SEARCH = ", run memory_search without corpus to search the configured sources"
_FILE_HINT = "; for memory-file hits, use memory_get to pull only the needed lines"
_NO_REPEAT = "Do not repeat memory retrieval when supplied context fully answers the question."
_SEARCH_END = (
    "Use corpus=all only when compiled wiki supplements are needed. If low confidence after "
    "search, say you checked."
)
_GET_ONLY = (
    f"{_DEPENDS} and points to a specific memory file, run memory_get to pull only the needed "
    f"lines. {_NO_REPEAT} If low confidence after reading, say you checked."
)
_SESSIONS = {
    (False, False): (
        "Session hits are search snippets only; exact session history is unavailable with the "
        "enabled tools."
    ),
    (True, False): (
        "For session hits, use sessions_search with distinctive snippet text (and sessionKey "
        "set to the transcript ID when known); exact session history is unavailable with the "
        "enabled tools."
    ),
    (False, True): (
        "For session hits, use sessions_history with a known session key or transcript ID and "
        "a small limit; paginate its returned history metadata to locate the excerpt."
    ),
    (True, True): (
        "For session hits, use sessions_search with distinctive snippet text (and sessionKey "
        "set to the transcript ID when known), then sessions_history with the returned sessionKey, "
        "messageId, and sessionId for a bounded sanitized excerpt."
    ),
}
_NO_OFFSETS = (
    "Session search line numbers are not history offsets. Never read raw transcript files to "
    "expand session hits."
)
_OUTCOME = (
    "Report recall as partial, unavailable, or stale when the result includes a top-level "
    "warning or action guidance, or explicitly sets disabled=true or stale=true. In a "
    "multi-corpus result without a top-level warning or action guidance, treat an optional "
    "corpus outcome of not-registered as informational."
)
_CITE_ON = "Citations: include Source: <path#line> when it helps the user verify memory snippets."
_CITE_OFF = (
    "Citations are disabled: do not mention file paths or line numbers in replies unless the "
    "user explicitly asks."
)


@pytest.mark.parametrize("mode", ["on", "off", "auto"])
@pytest.mark.parametrize(
    "tools",
    [subset for size in range(len(_TOOLS) + 1) for subset in combinations(_TOOLS, size)],
    ids=lambda names: "+".join(names) or "none",
)
def test_complete_recall_section_for_the_offered_tools(tools, mode):
    lines = build_prompt_section(set(tools), citations_mode=mode)
    if "memory_search" in tools:
        hint = _FILE_HINT if "memory_get" in tools else ""
        guidance = [
            f"{_DEPENDS}{_SEARCH}{hint}. {_NO_REPEAT} {_SEARCH_END}",
            _SESSIONS["sessions_search" in tools, "sessions_history" in tools],
            _NO_OFFSETS,
        ]
    elif "memory_get" in tools:
        guidance = [_GET_ONLY]
    else:
        assert lines == []
        return
    assert lines == [
        "## Memory Recall",
        *guidance,
        _OUTCOME,
        _CITE_OFF if mode == "off" else _CITE_ON,
        "",
    ]


def test_prompt_section_rejects_invalid_citations_mode():
    with pytest.raises(ValueError):
        build_prompt_section({"memory_search"}, citations_mode="invalid")
