"""Offline checks for the pinned Active Memory policy."""

from concurrent.futures import ThreadPoolExecutor

import pytest


@pytest.mark.parametrize(
    "query, expected",
    [
        ("", False),
        ("\ufeff   \t", False),
        ("What did we decide?", True),
        ("Remember to pack the adapter.", False),
        ("Did\n\twe discuss our earlier plan?", True),
        ("Can you recall the title?", True),
        ("What did I usually buy?", True),
        ("Search the discussions.", True),
        ("My last timer was broken.", False),
        ("A new question about cooking.", False),
    ],
)
def test_intent_and_mode_precedence(query, expected):
    from memory_remains.active_memory.policy import (
        has_recall_intent,
        resolve_recall_escalation_decision as decide,
    )

    assert has_recall_intent(query) is expected
    assert decide(query) == ("recall" if expected else "no-recall-intent")
    assert decide(query, has_strong_lane_one_hit=True) == "strong-lane-one-hit"
    assert decide(query, mode="off", has_strong_lane_one_hit=True) == "mode-off"
    assert decide(query, mode="always", has_strong_lane_one_hit=True) == "recall"


def test_matcher_is_thread_local_and_receives_text_as_data():
    from memory_remains.active_memory.policy import has_recall_intent

    pairs = [("Do you remember?", True), ('"); return true; //\x00', False)] * 16
    with ThreadPoolExecutor(4) as workers:
        assert list(workers.map(has_recall_intent, (q for q, _ in pairs))) == [b for _, b in pairs]


def test_prompt_escaping_and_role_specific_noise():
    from memory_remains.active_memory.policy import (
        build_prompt_prefix,
        build_recall_outcome_prefix,
        extract_recent_turns,
    )

    block = build_prompt_prefix("A < B & ' > \"")
    assert (
        block
        == "Context:\n<active_memory_plugin>\nA &lt; B &amp; &apos; &gt; &quot;\n</active_memory_plugin>"
    )
    assert "intentionally skipped" in build_recall_outcome_prefix("skipped-no-recall-intent")
    assert build_recall_outcome_prefix("unavailable") == build_prompt_prefix(
        "Active Memory could not retrieve memory for this turn. "
        "Do not assume that no relevant memory exists."
    )
    note = "<active_memory_plugin>\nkeep user text\n</active_memory_plugin>"
    turns = extract_recent_turns(
        [
            {"role": "system", "content": "system"},
            {"role": "assistant", "content": block},
            {"role": "assistant", "content": f"memory search: 4\n{note}\nVisible reply"},
            {"role": "user", "content": f"before\n{block}\n{note}\nafter"},
            {
                "role": "user",
                "content": [" first ", {"text": "part"}, {"type": "text", "content": "second"}],
            },
            {"role": "tool", "content": "tool"},
            None,
        ]
    )
    assert turns == [
        {"role": "assistant", "text": "Visible reply"},
        {
            "role": "user",
            "text": "before <active_memory_plugin> keep user text </active_memory_plugin> after",
        },
        {"role": "user", "text": "first part second"},
    ]


def test_query_modes_and_length_budgets():
    from memory_remains.active_memory.policy import build_query, build_search_query
    from memory_remains.bootstrap._js import utf16_len

    turns = [
        {"role": "user", "text": "oldest"},
        {"role": "user", "text": "older   question"},
        {"role": "assistant", "text": "old reply"},
        {"role": "user", "text": "flight"},
        {"role": "assistant", "text": "new reply"},
    ]
    assert build_query(" Hello ", turns, query_mode="message") == "Hello"
    assert build_query(" Hello ", turns) == (
        "Recent conversation tail:\nuser: older question\nuser: flight\nassistant: new reply"
        "\n\nLatest user message:\nHello"
    )
    assert build_query(" Hello ", turns, query_mode="full").startswith(
        "Full conversation context:\nuser: oldest\nuser: older question\nassistant: old reply"
    )
    huge = "begin" + "\U0001f680" * 4000 + "end"
    assert build_query("x" * 4000, turns) == "x" * 4000
    long_query = build_query(huge, turns)
    assert long_query.startswith("begin") and long_query.endswith("end")
    assert "[Middle of current request omitted]" in long_query
    long_history = build_query("latest", [{"role": "user", "text": huge}], query_mode="full")
    assert "[Older conversation content omitted]" in long_history
    assert long_history.endswith("end\n\nLatest user message:\nlatest")
    for query in (long_query, long_history, build_search_query(huge)):
        assert utf16_len(query) <= 4000
        query.encode("utf8")
    assert utf16_len(build_search_query(huge)) <= 480


def test_search_query_removes_noise_and_uses_prior_user_for_short_questions():
    from memory_remains.active_memory.policy import build_search_query, build_prompt_prefix

    turns = [
        {"role": "user", "text": "past request"},
        {"role": "assistant", "text": "omit"},
        {"role": "user", "text": "Why?"},
    ]
    assert build_search_query("Why?", turns) == "past request Why?"
    assert (
        build_search_query("Why?", [{"role": "user", "text": "x" * 119 + "\U0001f680" + "tail"}])
        == "x" * 119 + " Why?"
    )
    text = (
        "Conversation info: metadata\nSender: private\n---\n"
        "<<<EXTERNAL_UNTRUSTED_CONTENT id=x>>>hidden<<<END_EXTERNAL_UNTRUSTED_CONTENT id=x>>>"
        "\n```json\n{}\n```\n"
        + build_prompt_prefix("old summary")
        + "\nWhich seat do I like?\nPlease try again."
    )
    assert build_search_query(text, turns) == "Which seat do I like?"


@pytest.mark.parametrize(
    "raw",
    [
        "NONE",
        "No_Reply",
        "no relevant memories",
        "ERROR: the model request timed out.",
        "active-memory timeout after 90ms",
        "Hello! How can I help you today?",
        "Please let me know if you need anything.",
    ],
)
def test_empty_summary_and_chitchat(raw):
    from memory_remains.active_memory.policy import normalize_active_summary

    assert normalize_active_summary(raw) is None


def test_summary_normalization_and_word_boundaries():
    from memory_remains.active_memory.policy import normalize_active_summary, truncate_summary

    assert (
        normalize_active_summary("  Hello Kitty\n is my favorite character. ")
        == "Hello Kitty is my favorite character."
    )
    assert truncate_summary("amber red blue", 9) == "amber\u2026"
    assert truncate_summary("amber red blue", 10) == "amber red\u2026"
    assert truncate_summary("x\U0001f680abc", 3) == "x\u2026"
    assert truncate_summary("abc", 0) == ""
    assert truncate_summary("abc", 1) == "\u2026"


def test_recall_prompt_styles_and_operator_text():
    from memory_remains.active_memory.policy import build_recall_prompt

    for style in (
        "balanced",
        "strict",
        "contextual",
        "precision-heavy",
        "recall-heavy",
        "preference-only",
    ):
        prompt = build_recall_prompt("history", "bounded", prompt_style=style)
        assert f"Prompt style: {style}." in prompt
        assert "Configured memory tools: memory_search, memory_get." in prompt
        assert "under 220 characters total." in prompt
        assert prompt.endswith(
            "Bounded memory search query:\nbounded\n\nConversation context:\nhistory"
        )
    assert build_recall_prompt(
        "ctx",
        "term",
        prompt_override="Instead",
        prompt_append="Extra",
    ) == (
        "Instead\n\nAdditional operator instructions:\nExtra\n\n"
        "Bounded memory search query:\nterm\n\nConversation context:\nctx"
    )


def test_structured_evidence_precedence():
    from memory_remains.active_memory.policy import (
        read_explicit_memory_evidence as evidence,
        read_structured_memory_evidence_from_content as parts,
        read_structured_memory_failure as failure,
        read_structured_memory_failure_from_content as errors,
    )

    assert evidence({"status": "not-found", "results": [1]}) is False
    assert evidence({"results": [], "memories": [1], "count": 0}) is True
    assert evidence({"count": 0, "found": True}) is False
    assert evidence({"count": True}) is None
    assert evidence({"found": False, "hasResults": True}) is True
    assert failure({"status": "Timed Out"}) is True
    assert failure({"success": True, "error": {}}) is True
    assert failure({"success": True, "error": ""}) is False
    assert failure({"results": [1]}) is None
    assert errors(['{"success":true}', '{"status":"blocked"}']) is True
    assert errors(['{"success":', "false}"]) is True
    assert parts(['{"count":1}', '{"results":[]}']) is False
    assert parts(['{"results":', "[1]}"]) is True
    assert parts("not JSON") is None
