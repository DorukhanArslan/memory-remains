"""A generated title and a marker prefix alone never authorize compaction."""

from dataclasses import replace

import pytest

from memory_remains import FeatureFlags, MemoryConfig
from memory_remains.consolidation import record_short_term_recalls, run_short_term_promotion
from memory_remains.curation import CurationError, remove_memory_entry_text, replace_memory_entry_text
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.memory_budget import compact_memory_for_budget, parse_memory_blocks
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
    PROMOTION_MARKER_PREFIXES,
)

WRITERS = [MEMORY_REMAINS_RUNTIME_IDENTITY, OPENCLAW_COMPAT_RUNTIME_IDENTITY]


def _section(day, prefix, size=400):
    header = f"## Promoted From Short-Term Memory (2026-04-{day})\n"
    marker = f"<!-- {prefix}memory/short-term.md#entry -->"
    return (header + marker + "\n- ").ljust(size, "x")


def _compact(existing, prefix, identity=None, budget=900):
    return compact_memory_for_budget(
        existing_memory=existing, new_section="\n" + _section(29, prefix),
        budget_chars=budget, identity=identity,
    )


@pytest.mark.parametrize("identity", WRITERS)
def test_drop_only_the_clean_section_next_to_a_handwritten_marker_comment(identity):
    # memory-budget.test.ts, regression for the mixed section on 2026-04-10.
    prefix = identity.promotion_marker_prefix
    comment = f"<!-- {prefix}memory/short-term.md#entry --> <!-- USER-AUTHORED -->"
    mixed = _section(10, prefix) + "\n\n" + comment + "\n- handwritten bullet\n"
    existing = mixed + "\n" + _section(20, prefix)
    result = _compact(existing, prefix, identity)
    assert result.dropped_dates == ("2026-04-20",)
    assert result.compacted == mixed
    assert [b.kind for b in parse_memory_blocks(existing)] == ["preserved", "promotion"]


@pytest.mark.parametrize("prefix", PROMOTION_MARKER_PREFIXES)
@pytest.mark.parametrize("suffix", [
    "key --> <!-- note -->",
    "key --><!-- second -->",
    "key --> prose -->",
    "key <!-- nested comment -->",
    "key <!-->",
    "key <!--->",
    "key <!---->",
    "key --!> note -->",
    "key --> handwritten text",
    "key",
    "-->",
    " \t\ufeff\u00a0 -->",
])
def test_annotated_incomplete_and_empty_markers_preserve_the_entire_section(prefix, suffix):
    before = _section(10, prefix) + f"\n<!-- {prefix}{suffix}\n- Handwritten explanation.\n"
    result = _compact(before, prefix, budget=1)
    assert result.compacted == before
    assert result.dropped_dates == ()


@pytest.mark.parametrize("subheading", ["### Global", "### Project: example/repo"])
@pytest.mark.parametrize("underline", ["", "===\n", "---\n"])
def test_marker_comments_keep_subsection_and_setext_boundaries(subheading, underline):
    prefix = OPENCLAW_COMPAT_RUNTIME_IDENTITY.promotion_marker_prefix
    mixed = (
        _section(10, prefix) + f"\n{subheading}\n\n<!-- {prefix}k --> <!-- Note -->\n"
        f"- An instruction.\n{underline}"
    )
    assert _compact(mixed, prefix, budget=1).compacted == mixed


@pytest.mark.parametrize("prefix", PROMOTION_MARKER_PREFIXES)
def test_a_handwritten_comment_does_not_make_managed_bullets_editable(prefix):
    mixed = _section(10, prefix, size=0) + "Managed.\n"
    mixed += f"<!-- {prefix}other --> <!-- Keep -->\n- Protected bullet.\n"
    with pytest.raises(CurationError, match="promotion"):
        remove_memory_entry_text(mixed, "Managed.")
    with pytest.raises(CurationError, match="promotion"):
        replace_memory_entry_text(mixed, "Protected bullet.", "Replacement.")


@pytest.mark.parametrize("prefix", ["", " ", "host.[x]+:"])
def test_custom_marker_requires_an_identifiable_prefix_and_one_comment(prefix):
    custom = replace(MEMORY_REMAINS_RUNTIME_IDENTITY, promotion_marker_prefix=prefix)
    plain = _section(10, prefix)
    annotated = plain.replace(" -->", " --> <!-- Keep -->")
    assert _compact(annotated, prefix, custom, 1).compacted == annotated
    assert _compact(plain, prefix, custom, 1).compacted == ("" if prefix.strip() else plain)


@pytest.mark.parametrize("prefix", PROMOTION_MARKER_PREFIXES)
def test_clean_markers_keep_existing_case_spacing_order_and_budget_rules(prefix):
    oldest = _section(10, prefix.upper()).replace("<!-- ", "<!--").replace(" -->", "-->\t")
    later = _section(20, prefix)
    existing = later + "\n" + oldest
    assert _compact(existing, prefix, budget=0).compacted == existing
    result = _compact(existing, prefix)
    assert result.compacted == later and result.dropped_dates == ("2026-04-10",)


@pytest.mark.parametrize("identity", WRITERS)
@pytest.mark.parametrize("fits_after_dropping_clean_section", [True, False])
def test_real_promotion_keeps_a_mixed_section_or_declines_the_write(
    tmp_path, identity, fits_after_dropping_clean_section,
):
    prefix = identity.promotion_marker_prefix
    mixed = _section(10, prefix, size=500) + f"\n<!-- {prefix}k --> <!-- Keep me -->\n- My note.\n"
    before = mixed + "\n" + _section(20, prefix, size=600) + "\n"
    target = tmp_path / "MEMORY.md"
    target.write_bytes(before.encode())
    relative = "memory/2026-05-08.md"
    daily = tmp_path / relative
    daily.parent.mkdir()
    daily.write_text("# Source\n\n- A saved preference.\n")
    config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
    now = 1779811200000
    record_short_term_recalls(
        config=config, query="preference", now_ms=now,
        results=[dict(path=relative, startLine=3, endLine=3, snippet="- A saved preference.", score=1)],
    )
    run = run_short_term_promotion(
        config=config, store=SQLiteMemoryStore(config, None), now_ms=now, timezone="UTC",
        min_score=0, min_recall_count=0, min_unique_queries=0, max_prior_entry_loss_fraction=1,
        memory_file_max_chars=1050 if fits_after_dropping_clean_section else 400, identity=identity,
    )
    if fits_after_dropping_clean_section:
        assert run.appended == 1 and run.compacted_dates == ("2026-04-20",)
        assert target.read_bytes().startswith(mixed.encode())
        assert b"A saved preference." in target.read_bytes()
        assert b"2026-04-20" not in target.read_bytes()
    else:
        assert run.appended == 0 and run.compacted_dates == ()
        assert run.rejected_candidates[0].category == "memory budget"
        assert target.read_bytes() == before.encode()


def test_annotated_entries_cannot_inflate_the_prior_entry_loss_allowance():
    prefix = OPENCLAW_COMPAT_RUNTIME_IDENTITY.promotion_marker_prefix
    clean = _section(10, prefix)
    annotated = _section(20, prefix).replace(" -->", " --> <!-- Keep -->")
    existing = clean + "\n" + annotated
    result = compact_memory_for_budget(
        existing_memory=existing, new_section="\n" + _section(29, prefix),
        budget_chars=900, max_prior_entry_loss_fraction=0.5,
    )
    assert result.compacted == existing
    assert result.dropped_dates == ()
