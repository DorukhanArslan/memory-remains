"""Deterministic virtual-transcript fixtures for OpenClaw's grounded REM preview."""

from collections.abc import Sequence

import pytest

from memory_remains.consolidation._session_rem import render_session_rem
from memory_remains.consolidation.session_backfill import (
    SessionBackfillCandidate,
    _plan_diary_entries,
    session_backfill_entry_key,
)

_DAY = "2026-12-21"
_PATH = f"memory/{_DAY}.md"
_HEADER = "## Session transcript\n\n"


def _preview(*messages: str) -> tuple[str, list[tuple[str, ...]]]:
    refs = []

    def capture(line: str, sources: Sequence[str]) -> str:
        refs.append(tuple(sources))
        return line

    rows = "".join(f"[main/s{i}#L9] User: {text}\n" for i, text in enumerate(messages))
    rendered = render_session_rem(_PATH, _HEADER + rows, capture)
    assert rendered is not None
    return rendered, refs


@pytest.mark.parametrize(
    "content", ["## Notes\n\nOrdinary daily note.\n", _HEADER, _HEADER + "short\n"]
)
def test_no_preview_leaves_the_diary_fallback_in_control(content):
    assert render_session_rem(_PATH, content, lambda *_: pytest.fail("unexpected marker")) is None


def test_coalesced_claim_keeps_all_sources_beyond_the_visible_citation_cap():
    rendered, refs = _preview(
        "Owner prefers **cobalt lanterns**; always use green tea.",
        "Owner prefers [cedar lanterns](https://example.org); always use green tea.",
    )
    first, second = f"{_PATH}:3", f"{_PATH}:4"
    a = "[main/s0#L9] User: Owner prefers cobalt lanterns"
    b = "[main/s1#L9] User: Owner prefers cedar lanterns"
    shared = "always use green tea."
    assert (
        rendered
        == f"""## What Happened
1. {a}; {shared} [{first}]
2. {b}; {shared} [{second}]

## Reflections
1. A stable rule or preference was stated explicitly, which suggests operating choices are being made legible instead of left implicit. [{first}, {second}, {first}]

## Candidates
- [likely_durable] {a} [{first}]
- [likely_durable] {b} [{second}]
- [likely_durable] {shared} [{first}, {second}]

## Possible Lasting Updates
- {a} [{first}]
- {b} [{second}]
- {shared} [{first}, {second}]"""
    )
    assert refs == [
        (first,),
        (second,),
        (first, second, first, second),
        (first,),
        (second,),
        (first, second),
        (first,),
        (second,),
        (first, second),
    ]


def test_case_equivalent_session_citations_share_display_but_keep_both_origins():
    message = "User: Owner prefers cobalt lanterns."
    candidates = [
        SessionBackfillCandidate(
            day=_DAY,
            snippet=message,
            rendered=f"[main/{session}#L12] {message}",
            provenance={"originClass": "owner", "sessionKind": "interactive", "observedAt": 42},
            session_origin={"agentId": "main", "sessionId": session},
        )
        for session in ("a_b", "A_B")
    ]
    entries, origins = _plan_diary_entries([(_DAY, candidates)], render_session_rem)
    line = f"- [likely_durable] {message} [{_PATH}:3, {_PATH}:4]"
    assert "[main/" not in "\n".join(entries[0]["bodyLines"])
    assert entries[0]["bodyLines"].count(line) == 1
    key = session_backfill_entry_key(_DAY, line)
    assert {row.session_id for row in origins if row.entry_key == key} == {"a_b", "A_B"}


def test_single_source_summary_preserves_the_full_generated_citation():
    session = "a_b" * 100
    prefix = f"[main/sessions/main/{session}.jsonl.jsonl#L2345]"
    content = _HEADER + f"{prefix} User: The **lantern** is warm.\n"
    rendered = render_session_rem(_PATH, content, lambda line, refs: line)
    assert f"Session transcript: {prefix} User: The lantern is warm. [{_PATH}:3]" in rendered


def test_task_summary_ranks_three_rows_in_source_order_and_reflects_on_the_full_file():
    rendered, refs = _preview("Check the remote.", "Check the local.", "Call later.", "All done.")
    assert "1. Session transcript: User: Check the remote.; " in rendered
    assert "; and User: All done." in rendered
    assert "[main/" not in rendered
    assert "Call later." not in rendered
    assert refs == [(f"{_PATH}:3", f"{_PATH}:4", f"{_PATH}:6"), (f"{_PATH}:1-6",)]


def test_monitoring_only_preview_uses_one_whole_file_marker_without_grounded_facts():
    rendered, refs = _preview("Heartbeat normal.", "A blocked job.", "Warning received.")
    assert "1. No grounded facts were extracted." in rendered
    assert "1. This day reads mostly as monitoring" in rendered
    assert "## Candidates" not in rendered
    assert refs == [(f"{_PATH}:1-5",)]


def test_claim_splitting_respects_brackets_and_propagates_the_subject():
    rendered, _ = _preview(
        "Owner prefers menus (red; green); Alice — prefers [tacos, salsa], always use green tea."
    )
    assert rendered.split("## Candidates\n")[1].split("\n\n")[0].splitlines() == [
        f"- [likely_durable] Alice — prefers [tacos, salsa] [{_PATH}:3]",
        f"- [likely_durable] [main/s0#L9] User: Owner prefers menus (red; green) [{_PATH}:3]",
        f"- [likely_durable] Alice — always use green tea. [{_PATH}:3]",
    ]


def test_atomic_claim_minimum_uses_utf16_units():
    assert "- [likely_durable] prefer 🍵🍵." in _preview("Our choice; prefer 🍵🍵.")[0]
    assert "## Candidates" not in _preview("Our choice; prefer 🍵🍵")[0]


@pytest.mark.parametrize(
    "messages,reflection",
    [
        (
            ("My partner likes orange. A hotel.", "My wife likes blue. A hotel."),
            "relationship thread",
        ),
        (("A repeated error.", "The retry failed."), "breaks repeatedly"),
        (("A new error.", "The task failed."), "diagnose the blocker"),
        (("A new flight.", "A new schedule."), "Personal logistics"),
        (("Built routing.", "Installed the workflow."), "routed workflows"),
        (("Created notebooks.", "Built a desk."), "building operator infrastructure"),
        (("A memory tracker.", "Documented a flight."), "externalized quickly"),
    ],
)
def test_reflections_depend_on_distinct_rows(messages, reflection):
    rendered, _ = _preview(*messages)
    assert reflection in rendered
    assert "A hotel." not in rendered


def test_restoring_a_session_id_does_not_turn_it_into_a_preference_signal():
    prefix = "[main/sessions/main/prefer#L2]"
    rendered = render_session_rem(
        _PATH, _HEADER + f"{prefix} User: Blue today.\n", lambda line, refs: line
    )
    assert f"Session transcript: {prefix} User: Blue today." in rendered
    assert "## Possible Lasting Updates" not in rendered


@pytest.mark.parametrize(
    "messages,reflection,lines",
    [
        (
            ("A new error occurred.", "The task failed."),
            "diagnose the blocker",
            (6, 7),
        ),
        (
            ("A new error occurred.", "The task failed.", "Retry once.", "Again later."),
            "breaks repeatedly",
            (6, 7, 8, 9),
        ),
        (
            ("Route to the inbox.", "Run the workflow."),
            "routed workflows",
            (6, 7),
        ),
        (
            ("Store in memory.", "Open the tracker."),
            "externalized quickly",
            (6, 7),
        ),
    ],
)
def test_inference_uses_actual_evidence_outside_the_top_three(messages, reflection, lines):
    top = [f"Owner prefers to always use the calendar for flight {i}." for i in range(3)]
    rendered, refs = _preview(*top, *messages)
    row = next(line for line in rendered.splitlines() if reflection in line)
    sources = tuple(f"{_PATH}:{n}" for n in lines)
    assert row.endswith(f"[{', '.join(sources[:3])}]")
    assert sources in refs


@pytest.mark.parametrize(
    "signal,reflection",
    [
        ("built", "building operator infrastructure"),
        ("flight", "Personal logistics"),
    ],
)
def test_operational_reflection_preserves_matching_rows_absent_from_facts(signal, reflection):
    rendered, refs = _preview(
        f"Owner prefers {signal} options.",
        "Owner prefers silver ribbons.",
        f"The {signal} option was removed.",
    )
    row = next(line for line in rendered.splitlines() if reflection in line)
    assert row.endswith(f"[{_PATH}:3, {_PATH}:5]")
    assert (f"{_PATH}:3", f"{_PATH}:5") in refs
