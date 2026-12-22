"""Lossless diary operations on marked imports and ordinary Dream Diary narratives."""

from __future__ import annotations

import pytest

from memory_remains.consolidation._backfill_diary import DiaryEdit, edit_diary
from memory_remains.consolidation._history_batch import _diary_insert
from memory_remains.consolidation.markers import format_promotion_marker
from memory_remains.consolidation._session_rem import render_session_rem
from memory_remains.consolidation.session_backfill import (
    SessionBackfillCandidate,
    _plan_diary_entries,
    session_backfill_entry_key,
)
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)

START = b"<!-- openclaw:dreaming:diary:start -->\n"
END = b"<!-- openclaw:dreaming:diary:end -->\n"
MARKED = (
    b"---\n\n*April 5, 2026*\n\n<!-- openclaw:dreaming:backfill-entry day=2026-04-05 -->\n\nRain.\n"
)
ENTRY = {"isoDay": "2026-04-05", "bodyLines": ["Rain."]}


@pytest.mark.parametrize("mode", ["remove", "dedupe", "preserve", "replace"])
@pytest.mark.parametrize("original", [None, b"", b"# Handwritten\n\nNothing managed."])
def test_missing_section_without_additions_does_not_create_a_diary(mode, original):
    assert edit_diary(original, mode=mode) == DiaryEdit(original, 0, 0)


@pytest.mark.parametrize("newline", [b"\r\n", b"\n"])
def test_removal_keeps_user_bytes_and_examples_inside_and_outside_the_diary(newline):
    before = (
        b"\xef\xbb\xbf# My diary \t\n\n"
        + START
        + b"---\n\nA literal openclaw:dreaming:backfill-entry mention.\n"
        + b"\n```markdown\n"
        + MARKED
        + b"```\n\n"
    )
    after = b"---\n\nAn unrelated note.  \n" + END + b"## Deep Sleep\n" + MARKED + b"tail"
    original = (before + MARKED + after).replace(b"\n", newline)
    result = edit_diary(original, mode="remove")
    assert result == DiaryEdit((before + after).replace(b"\n", newline), 1, 0)
    assert edit_diary(result.content, mode="remove") == DiaryEdit(result.content, 0, 0)


def test_existing_session_imports_can_be_removed_but_different_lineage_is_not_deduplicated():
    def session_entry(identity):
        marker = format_promotion_marker(
            session_backfill_entry_key(ENTRY["isoDay"], "- The same fact."), identity
        )
        return {
            **ENTRY,
            "sourcePath": "memory/.dreams/session-corpus/2026-04-05.txt",
            "bodyLines": [f"{marker}\n- The same fact."],
        }

    a, b = (
        session_entry(MEMORY_REMAINS_RUNTIME_IDENTITY),
        session_entry(OPENCLAW_COMPAT_RUNTIME_IDENTITY),
    )
    _, original, _ = _diary_insert(b"", [a, b, b])
    deduped = edit_diary(original, mode="dedupe")
    assert deduped.removed == 1
    assert deduped.content.count(b"The same fact.") == 2
    for entry in (a, b):
        assert entry["bodyLines"][0].encode() in deduped.content
    assert edit_diary(deduped.content, mode="remove") == DiaryEdit(
        b"# Dream Diary\n\n" + START + END, 2, 0
    )


def test_dedupe_keeps_first_fingerprint_and_leaves_distinct_body_or_day():
    second = MARKED.replace(b"05 -->", b"05 source=memory/2026-04-05.md -->")
    second = second.replace(b"April 5", b"April   5").replace(b"Rain.", b"   Rain. ")
    other_day = MARKED.replace(b"April 5", b"April 6").replace(b"04-05", b"04-06")
    other_body = MARKED.replace(b"Rain.", b"Snow.")
    before = START + MARKED + second + other_day + other_body + END
    after = START + MARKED + other_day + other_body + END
    assert edit_diary(before, mode="dedupe") == DiaryEdit(after, 1, 0)
    assert edit_diary(after, mode="dedupe") == DiaryEdit(after, 0, 0)


@pytest.mark.parametrize("date", [b"April 11, 2026, 8:00 AM", b"April 11, 2026 at 8:00 AM UTC"])
def test_dedupe_only_collapses_exact_dated_narratives_without_backfill_markers(date):
    narrative = b"---\n\n*" + date + b"*\n\nThe server room smelled like rain.\n"
    distinct = narrative.replace(b"The server", b"  The server")
    undated = b"---\n\nUser notes\n---\n\nUser notes\n"
    original = START + narrative + narrative + distinct + undated + END
    assert edit_diary(original, mode="remove") == DiaryEdit(original, 0, 0)
    assert edit_diary(original, mode="dedupe") == DiaryEdit(
        START + narrative + distinct + undated + END, 1, 0
    )


def test_preserve_matches_visible_text_and_deduplicates_additions_without_editing_existing():
    live = b"---\n\n*April 5, 2026*\n\n# A heading\n<!-- My comment -->\nRain.\n"
    original = START + live + live + END
    extra = {**ENTRY, "bodyLines": ["Snow."]}
    entries = [ENTRY, extra, {**extra, "sourcePath": "memory/2026-04-05.md"}]
    result = edit_diary(original, mode="preserve", entries=entries)
    assert result == DiaryEdit(
        START + live + live + b"\n" + MARKED.replace(b"Rain.", b"Snow.") + END, 0, 1
    )
    assert edit_diary(result.content, mode="preserve", entries=entries) == DiaryEdit(
        result.content, 0, 0
    )


def test_replace_retries_keep_the_same_bytes_and_no_extra_blank_lines():
    live = b"---\n\nA handwritten note.\n"
    before = (START + MARKED + live + MARKED + END).replace(b"\n", b"\r\n") + b"tail"
    entries = [{**ENTRY, "sourcePath": "memory/2026-04-05.md", "bodyLines": ["Snow."]}]
    replacement = MARKED.replace(b"05 -->", b"05 source=memory/2026-04-05.md -->").replace(
        b"Rain.", b"Snow."
    )
    after = (START + live + b"\n" + replacement + END).replace(b"\n", b"\r\n") + b"tail"
    assert edit_diary(before, mode="replace", entries=entries) == DiaryEdit(after, 2, 1)
    assert edit_diary(after, mode="replace", entries=entries) == DiaryEdit(after, 0, 0)


def test_addition_without_a_section_uses_the_pinned_format_and_retains_existing_text():
    prior = b"My old note without a newline."
    result = edit_diary(prior, mode="replace", entries=[ENTRY])
    assert result == DiaryEdit(b"# Dream Diary\n\n" + START + MARKED + END + b"\n" + prior, 0, 1)


@pytest.mark.parametrize(
    "original",
    [
        b"\xff" + START + MARKED + END,
        START + MARKED,
        START + MARKED + END + START + END,
        END + MARKED + START,
        b"~~~\n" + START + MARKED + END + b"~~~\n",
        START + MARKED.replace(b"April 5", b"April 8") + END,
        START + MARKED + b"<!-- A user comment -->\n" + END,
        START + MARKED + b"## Another section\nPrivate note\n" + END,
        START + MARKED + b"*March 4, 2026*\nPrivate note\n" + END,
    ],
)
def test_ambiguous_or_damaged_diary_is_never_replaced(original):
    with pytest.raises(ValueError):
        edit_diary(original, mode="replace", entries=[ENTRY])


@pytest.mark.parametrize(
    "override",
    [
        {"isoDay": "2026-04-31"},
        {"sourcePath": "memory/.dreams/session-corpus/2026-04-05.txt"},
        {"sourcePath": r"SessionS\other.jsonl"},
        {"sourcePath": "memory/day.md -->\n---"},
        {"bodyLines": ["<!-- openclaw-memory-promotion:key -->", "claim"]},
        {"bodyLines": ["text\n---\nnew entry"]},
        {"bodyLines": [END.decode()]},
        {"bodyLines": ["<script>"]},
        {"bodyLines": ["<div>"]},
        {"bodyLines": ["~~~"]},
        {"bodyLines": []},
        {"bodyLines": "plain string"},
    ],
)
def test_maintenance_cannot_inject_boundaries_or_publish_session_lineage(override):
    with pytest.raises(ValueError):
        edit_diary(None, mode="replace", entries=[{**ENTRY, **override}])


@pytest.mark.parametrize("renderer", [None, render_session_rem])
def test_normal_session_import_can_be_pruned_but_unowned_edits_inside_it_cannot(renderer):
    snippet = "Always remember the cobalt archive and prioritize it for future releases."
    day = ENTRY["isoDay"]
    candidate = SessionBackfillCandidate(day, snippet, f"[main:past#L1] {snippet}", {})
    entries, _ = _plan_diary_entries([(day, [candidate])], renderer)
    _, diary, _ = _diary_insert(b"", entries)
    assert edit_diary(diary, mode="remove").removed == 1
    edited = diary.replace(b"cobalt", b"user-edited", 1)
    appended = diary.replace(END, b"Personal note with no separator.\n" + END)
    for damaged in (edited, appended):
        with pytest.raises(ValueError, match="Edited session"):
            edit_diary(damaged, mode="remove")


def test_preserve_utf8_signature_before_adding_and_replacing_entries():
    prior = b"\xef\xbb\xbfExisting handwritten note.\r\n"
    planned = edit_diary(prior, mode="replace", entries=[ENTRY])
    assert planned.content.startswith(b"\xef\xbb\xbf# Dream Diary\r\n")
    assert planned.content.endswith(prior[3:])
    assert edit_diary(planned.content, mode="replace", entries=[ENTRY]) == DiaryEdit(
        planned.content, 0, 0
    )


def test_repeated_narrative_with_extra_metadata_is_preserved():
    entry = b"---\n\n*April 11, 2026, 8:00 AM*\n\n<!-- a note -->\nRain.\n"
    original = START + entry + entry + END
    assert edit_diary(original, mode="dedupe") == DiaryEdit(original, 0, 0)


@pytest.mark.parametrize("divider", [b"***", b"----", b"- - -", b"____", b"  ---", b"---   "])
def test_other_thematic_breaks_end_ownership_and_cannot_begin_marked_entries(divider):
    note = b"\n*March 4, 2026*\n\nPrivate user note.\n"
    after = divider + note + b"\n" + divider + MARKED[3:]
    original = START + MARKED + b"\n" + after + END
    assert edit_diary(original, mode="remove") == DiaryEdit(START + after + END, 1, 0)
