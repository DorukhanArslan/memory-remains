"""Selective session removal must preserve the exact bytes of adjacent notes."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifacts import read_memory_preimages, store_memory_preimage
from memory_remains.consolidation.forget import forget_memory_entries, scrub_memory_content
from memory_remains.consolidation.origins import MemoryEntryOriginLedger


def _check_forget(tmp_path: Path, source: str, retained: str) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    note = workspace / "MEMORY.md"
    note.write_bytes(source.encode())
    store_memory_preimage(workspace, source, now_ms=1000)

    # Reopen the ledger and read the file from disk on every pass.
    changed = int(source != retained)
    for phase, expected, changes in (
        ("preview", source, changed),
        ("apply", retained, changed),
        ("repeat", retained, 0),
    ):
        ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
        report = forget_memory_entries(
            config=MemoryConfig(workspace),
            agent_id="main",
            origins=ledger,
            session_ids=["target"],
            dry_run=phase == "preview",
            now_ms=2000,
        )
        assert not report.refusals
        assert report.artifacts["memoryFiles"] == changes
        assert report.artifacts["memoryEntries"] == changes
        assert report.artifacts["backups"] == changes
        assert note.read_bytes() == expected.encode(), phase
        [backup] = read_memory_preimages(workspace)
        assert backup["content"] == expected, phase
        assert backup["contentHash"] == hashlib.sha256(expected.encode()).hexdigest()
        tombstones = ledger.list_session_tombstones("main")
        assert [row.session_id for row in tombstones] == ([] if phase == "preview" else ["target"])


def test_empty_session_label_ends_selected_heading(tmp_path: Path) -> None:
    """LIFE-001. An empty label still starts an independent section."""
    retained = "Session ID:\nKeep this.\n# End\n"
    _check_forget(tmp_path, "# Session ID: target\nRemove this.\n" + retained, retained)


def test_nested_heading_with_another_session_scope_ends_the_selected_section(
    tmp_path: Path,
) -> None:
    prefix = "# Notebook\n\n"
    retained = "### From main:other\nKeep this.\n"
    _check_forget(
        tmp_path, prefix + "## From main:target\nRemove this.\n" + retained, prefix + retained
    )


def test_heading_shared_by_two_session_scopes_stays_intact(tmp_path: Path) -> None:
    original = "# Notebook\n\n## From main:target and main:other\nKeep this.\n"
    _check_forget(tmp_path, original, original)


def test_selected_heading_removes_nested_setext_subsection(tmp_path: Path) -> None:
    selected = "# Session ID: target\nPrivate parent.\n\nDetails\n-------\nPrivate child.\n"
    retained = "Keep the introduction.\n\n"
    _check_forget(tmp_path, retained + selected, retained)


@pytest.mark.parametrize(("level", "underline"), [("#", "==="), ("##", "---"), ("###", "---")])
def test_setext_peer_or_ancestor_ends_selected_section(
    tmp_path: Path, level: str, underline: str
) -> None:
    selected = f"{level} Session ID: target\nRemove this.\n\n"
    retained = f"Other section\n{underline}\nKeep this.\n"
    _check_forget(tmp_path, selected + retained, retained)


def test_unselected_citation_protects_a_nested_setext_subsection(tmp_path: Path) -> None:
    selected = "# Session ID: target\nRemove this.\n\n"
    retained = "From main:survivor\n------------------\nKeep this.\n"
    _check_forget(tmp_path, selected + retained, retained)


def test_indented_heading_inside_a_list_cannot_claim_sibling_entries(tmp_path: Path) -> None:
    original = "- Parent\n  ## From main:target\n  Details.\n- Keep this sibling.\n"
    _check_forget(tmp_path, original, original)


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize("delimiter", [".", ")"], ids=["ordered-dot", "ordered-paren"])
def test_nested_ordered_session_preserves_sibling(
    tmp_path: Path, delimiter: str, ending: str
) -> None:
    parent = f"- Parent.{ending}"
    selected = f"  1{delimiter} Session ID: target{ending}     Remove this.{ending}"
    siblings = f"  2{delimiter} Keep this sibling.{ending}- Keep outer.{ending}"
    _check_forget(tmp_path, parent + selected + siblings, parent + siblings)


def test_ordered_sibling_can_be_indented_further_than_the_selected_item(tmp_path: Path) -> None:
    parent = "- Parent.\n"
    sibling = "   2. Keep this sibling.\n"
    _check_forget(tmp_path, parent + "  1. Session ID: target\n" + sibling, parent + sibling)


@pytest.mark.parametrize("indent", ["      ", "\t\t"], ids=["spaces", "tabs"])
def test_ordered_session_removes_its_child_but_not_the_next_item(
    tmp_path: Path, indent: str
) -> None:
    prefix = "- Parent.\n  1. Keep first.\n"
    selected = f"  10. Session ID: target\n{indent}1. Remove nested detail.\n"
    suffix = "    11. Keep next item.\n- Keep outer.\n"
    _check_forget(tmp_path, prefix + selected + suffix, prefix + suffix)


def test_numbering_can_resume_immediately_after_parent_text(tmp_path: Path) -> None:
    parent = "- Parent.\n"
    selected = "  10. Session ID: target\n      Remove this.\n"
    sibling = "  11. Keep this sibling.\n"
    _check_forget(tmp_path, parent + selected + sibling, parent + sibling)


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize("with_sibling", [False, True], ids=["last-item", "before-sibling"])
def test_resumed_numbering_removes_tab_indented_child(
    tmp_path: Path, ending: str, with_sibling: bool
) -> None:
    parent = f"- Parent.{ending}"
    selected = f"  10. Session ID: target{ending}\t\t1. Remove nested detail.{ending}"
    sibling = f"  11. Keep this sibling.{ending}" if with_sibling else ""
    suffix = sibling + f"- Keep outer.{ending}"
    _check_forget(tmp_path, parent + selected + suffix, parent + suffix)


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize(
    ("selected_indent", "sibling_indent"),
    [pytest.param("\t", "    ", id="tab-to-spaces"), pytest.param("    ", " \t", id="partial-tab")],
)
def test_resumed_numbering_preserves_sibling_at_same_column(
    tmp_path: Path, ending: str, selected_indent: str, sibling_indent: str
) -> None:
    parent = f"- Parent.{ending}"
    selected = f"{selected_indent}10. Session ID: target{ending}        Remove this.{ending}"
    suffix = f"{sibling_indent}11. Keep this sibling.{ending}- Keep outer.{ending}"
    _check_forget(tmp_path, parent + selected + suffix, parent + suffix)


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["LF", "CRLF"])
@pytest.mark.parametrize(
    "boundary",
    [
        pytest.param("\n", id="paragraph"),
        pytest.param("  \n", id="spaces"),
        pytest.param("---\n", id="rule"),
        pytest.param("- ", id="bullet"),
        pytest.param("1. ", id="numbered"),
        pytest.param("## Other\n", id="heading-control"),
        pytest.param(" ## Other\n", id="heading-one-space"),
        pytest.param("  ## Other note\n", id="heading-two-spaces"),
        pytest.param("   ## Other\n", id="heading-three-spaces"),
        pytest.param("Session ID: other\n", id="session-control"),
    ],
)
def test_plain_session_preserves_next_note(tmp_path: Path, ending: str, boundary: str) -> None:
    """RISK-001. The separating Markdown belongs to the surviving note."""
    retained = (boundary + "Keep this note.\n").replace("\n", ending)
    source = ending.join(["Session ID: target", "Remove this note.", retained])
    _check_forget(tmp_path, source, retained)


@pytest.mark.parametrize("label", ["Session ID:", "sEsSiOn Id: \t", "Session ID: ; incomplete"])
def test_incomplete_label_is_a_boundary_without_becoming_a_target(
    tmp_path: Path, label: str
) -> None:
    prefix = "Before.\n"
    retained = f"{label}\r\nKeep this \u2603"
    selected = "## Session ID: target\r\nOtherSession ID: still part of this section.\r\n"
    _check_forget(tmp_path, prefix + selected + retained, prefix + retained)


def test_session_path_can_identify_a_target_with_an_empty_label(tmp_path: Path) -> None:
    retained = "Session ID:\nKeep this.\n"
    selected = "[main/sessions/main/target#L4] Session ID:\nRemove this.\n"
    _check_forget(tmp_path, selected + retained, retained)


@pytest.mark.parametrize(
    "retained",
    [
        "+ Keep a list.\r\n  - Keep nested detail.",
        "* Keep a list.",
        "23) Keep a list.",
        "-\r\n  Keep this item.",
        "  ***\r\nKeep this paragraph.",
        "_ _ _\r\nKeep this paragraph.",
        "<!-- memory-remains-memory-promotion:other -->\r\n- Keep this.",
        "<!-- openclaw-memory-lineage:other -->\r\n"
        "<!-- openclaw-memory-promotion:other -->\r\n- Keep this.",
    ],
)
def test_nested_details_end_before_independent_entries(tmp_path: Path, retained: str) -> None:
    selected = "Session ID: target\r\nRemove this.\r\n  - Remove this detail.\r\n"
    _check_forget(tmp_path, selected + retained, retained)


def test_top_level_item_immediately_after_plain_label_is_independent(tmp_path: Path) -> None:
    retained = "- Keep this separate entry.\n"
    _check_forget(tmp_path, "Session ID: target\n" + retained, retained)


def test_heading_list_and_promotion_keep_their_own_scope() -> None:
    result = scrub_memory_content(
        content=(
            "## Session ID: target\nRemove.\n\n- Also remove.\n### Nested\nRemove.\n"
            "## Keep this heading.\n"
            "- Session ID: target\n  - Remove.\n"
            "- Keep this item.\n"
            "Session ID: target\nRemove.\n"
            "<!-- memory-remains-memory-promotion:chosen -->\n- Remove.\n"
            "Keep this sentence.\n"
        ),
        agent_id="main",
        session_ids={"target"},
        entry_keys={"chosen"},
        corpus_snippets=set(),
    )
    assert result.removed_entries == 4
    assert result.content == "## Keep this heading.\n- Keep this item.\nKeep this sentence.\n"
