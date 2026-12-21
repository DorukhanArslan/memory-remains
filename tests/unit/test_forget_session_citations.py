"""UP-02. Forget only the selected session's copies of a shared quotation."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifacts import read_memory_preimages, store_memory_preimage
from memory_remains.consolidation.forget import forget_memory_entries, scrub_memory_content
from memory_remains.consolidation.origins import MemoryEntryOrigin, MemoryEntryOriginLedger

QUOTE = "User: Remove this selected private fact."
BY_LABEL = f"- Session ID: survivor; {QUOTE}\r\n"
BY_PATH = f"- [main/sessions/main/survivor#L2] {QUOTE}\r\n"
CROSS_REFERENCE = "[main/sessions/main/survivor#L2] User: See [main/sessions/main/target#L1].\n"
SHIPMENT = "User: Keep the orchid shipment private."
SECRET = "User: My secret value is aubergine."


@pytest.mark.parametrize(
    ("other_quotes", "other_reference"),
    [
        pytest.param("", "", id="plain-control"),
        pytest.param(BY_LABEL, "", id="other-session-label"),
        pytest.param(BY_PATH, "", id="other-session-path"),
        pytest.param(f"- [main:other] {QUOTE}\r\n", "", id="other-session-scope"),
        pytest.param(f"- [other:survivor] {QUOTE}\r\n", "", id="other-agent-scope"),
        pytest.param(f"- [other:target] {QUOTE}\r\n", "", id="other-agent-same-id"),
        pytest.param("", CROSS_REFERENCE, id="other-session-cites-target"),
        pytest.param(BY_LABEL + BY_PATH, CROSS_REFERENCE, id="combined"),
    ],
)
def test_forget_preserves_other_sessions_on_disk(
    tmp_path: Path, other_quotes: str, other_reference: str
) -> None:
    _check_quotation_removal(tmp_path, QUOTE, other_quotes, other_reference)


@pytest.mark.parametrize(
    "block",
    [
        pytest.param(f"Session ID: survivor\n{QUOTE}\r\n", id="session-label"),
        pytest.param(f"- Session ID: survivor\n  - {QUOTE}\r\n", id="list-parent"),
        pytest.param(f"## From main:survivor\n{QUOTE}\r\n", id="scope-heading"),
        pytest.param(f"## From [main/sessions/main/survivor#L2]\n{QUOTE}\r\n", id="path-heading"),
    ],
)
def test_forget_preserves_quoted_body_under_another_session(tmp_path: Path, block: str) -> None:
    shared_row = f"[main/sessions/main/survivor#L2] {QUOTE}\r\n"
    _check_quotation_removal(tmp_path, QUOTE, block + "# Candidates\n", shared_row)


def test_mention_inside_a_shared_quote_cannot_override_its_owner(tmp_path: Path) -> None:
    quote = "User: See [main:target] for details."
    retained = f"## From main:survivor\n{quote}\n"
    shared_row = f"[main/sessions/main/survivor#L2] {quote}\r\n"
    _check_forget_files(
        tmp_path,
        original_note=retained + f"- [main:target] {quote}\n",
        retained_note=retained,
        original_corpus=f"[main/sessions/main/target#L1] {quote}\n" + shared_row,
        retained_corpus=shared_row,
    )


@pytest.mark.parametrize(
    ("retained", "removed", "quote"),
    [
        pytest.param(
            "## From main:survivor\n- [main:target]\n",
            f"  {SECRET}\n",
            SECRET,
            id="selected-parent",
        ),
        pytest.param(
            "## From main:survivor\n- [main:target]\n",
            f"  - {SHIPMENT}\n",
            SHIPMENT,
            id="selected-parent-nested-bullet",
        ),
        pytest.param(
            "## From main:survivor\n1. [main:target]\n",
            f"   {SHIPMENT}\n",
            SHIPMENT,
            id="selected-numbered-parent",
        ),
        pytest.param(
            "## From [other:target]\n- [main/sessions/main/target#L1]\n",
            f"  {SHIPMENT}\n",
            SHIPMENT,
            id="selected-path-under-foreign-heading",
        ),
        pytest.param(
            "- Session ID: survivor\n  - Keep this note.\n",
            f" - Candidate: {SHIPMENT}\n",
            SHIPMENT,
            id="independent-bullet",
        ),
        pytest.param(
            "## From main:survivor\nKeep this note.\n\nCandidates\n---\n",
            f"- Candidate: {SHIPMENT}\n",
            SHIPMENT,
            id="setext-heading",
        ),
        pytest.param("", f"- Meeting [10:30am] {SHIPMENT}\n", SHIPMENT, id="clock-am"),
        pytest.param("", f"- Meeting [10:30Z] {SHIPMENT}\n", SHIPMENT, id="clock-utc"),
        pytest.param(
            f"- **[other:target]** {SHIPMENT}\n",
            f"- Candidate: {SHIPMENT}\n",
            SHIPMENT,
            id="strong-foreign-citation",
        ),
        pytest.param(
            f">[other:target] {SHIPMENT}\n",
            f"- Candidate: {SHIPMENT}\n",
            SHIPMENT,
            id="blockquote-foreign-citation",
        ),
    ],
)
def test_forget_respects_markdown_quotation_ownership(
    tmp_path: Path, retained: str, removed: str, quote: str
) -> None:
    _check_selected_quotes(tmp_path, retained, removed, quote)


def test_overlapping_corpus_quotes_preserve_the_other_sessions_copy(tmp_path: Path) -> None:
    prefix = "User: Keep the orchid shipment"
    longer = prefix + " private as discussed in [main:target] earlier."
    _check_selected_quotes(
        tmp_path,
        f"## From main:survivor\n{longer}\n# Candidates\n",
        f"- [main:target] {longer}\n",
        prefix,
        longer,
    )


def _check_selected_quotes(tmp_path: Path, retained: str, removed: str, *quotes: str) -> None:
    survivor = "[main/sessions/main/survivor#L1] User: Keep the unrelated memory.\n"
    selected = "".join(
        f"[main/sessions/main/target#L{i}] {quote}\n" for i, quote in enumerate(quotes, 1)
    )
    _check_forget_files(
        tmp_path,
        original_note=retained + removed,
        retained_note=retained,
        original_corpus=selected + survivor,
        retained_corpus=survivor,
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/sessions/2026/private",
        "[reservation](https://example.org/sessions/main/other#L2)",
        "//example.org/bookings/sessions/2026/private",
    ],
)
def test_booking_urls_do_not_protect_selected_quotes(tmp_path: Path, url: str) -> None:
    quote = f"User: My booking is {url}."
    _check_quotation_removal(tmp_path, quote, f"- {quote} [main/sessions/main/other#L2]\r\n", "")


@pytest.mark.parametrize(
    "links",
    [
        pytest.param(
            "`https://events.example.org/sessions/keynote`,`sessions/main/other#L1`",
            id="other-session",
        ),
        pytest.param(
            "`https://events.example.org/sessions/keynote`,`sessions/other/target#L1`",
            id="other-agent",
        ),
        pytest.param(
            "``https://example.org/book`ing``;``sessions/main/other``", id="double-backtick"
        ),
        pytest.param(
            "`//example.org/talk`,`sessions/main/target#L1`,`sessions/main/other#L2`",
            id="three-spans",
        ),
    ],
)
def test_inline_url_cannot_hide_a_separate_session_citation(tmp_path: Path, links: str) -> None:
    shared = f"- [main/sessions/main/target#L1] {QUOTE} My correction. See {links}\r\n"
    _check_selected_quotes(tmp_path, shared, f"- Candidate: {QUOTE}\n", QUOTE)


@pytest.mark.parametrize(
    "links",
    [
        pytest.param(
            "`https://example.org/sessions/keynote`,`sessions/main/target#L1`", id="selected"
        ),
        pytest.param("`https://example.org/sessions/main/other#L2`", id="url-only"),
        pytest.param(
            "https://example.org/conference(2026)/`sessions/main/other#L1`", id="raw-path"
        ),
        pytest.param("``https://example.org/`/sessions/main/other#L1``", id="literal-backtick"),
        pytest.param(
            "`https://example.org` then https://example.org/`sessions/main/other#L1`",
            id="separate-raw-url",
        ),
    ],
)
def test_inline_url_does_not_protect_a_selected_quote(tmp_path: Path, links: str) -> None:
    _check_selected_quotes(tmp_path, "Keep.\r\n", f"- {QUOTE} See {links}\n", QUOTE)


def test_backtick_in_url_path_cannot_authorize_deletion() -> None:
    retained = "## https://example.org/conference(2026)`/sessions/main/target#L1\nKeep this.\n"
    assert _scrub(retained) == retained


def test_url_alone_cannot_select_a_session_heading() -> None:
    retained = "## See https://example.org/sessions/main/target\nKeep this.\n"
    assert _scrub(retained) == retained


def _check_quotation_removal(
    tmp_path: Path, quote: str, other_quotes: str, other_reference: str
) -> None:
    retained_note = "# Long-Term Memory\r\nKeep this.\n" + other_quotes
    retained_corpus = (
        "[main/sessions/main/survivor#L1] User: Keep this unrelated fact.\n" + other_reference
    )
    _check_forget_files(
        tmp_path,
        original_note=retained_note + f"- Candidate: {quote}\r\n",
        retained_note=retained_note,
        original_corpus=f"[main/sessions/main/target#L1] {quote}\r\n" + retained_corpus,
        retained_corpus=retained_corpus,
    )


def _check_forget_files(
    tmp_path: Path,
    *,
    original_note: str,
    retained_note: str,
    original_corpus: str,
    retained_corpus: str,
) -> None:
    root = tmp_path / "workspace"
    note = root / "MEMORY.md"
    corpus = root / "memory/.dreams/session-corpus/2026-08-26.txt"
    corpus.parent.mkdir(parents=True)
    note.write_bytes(original_note.encode())
    corpus.write_bytes(original_corpus.encode())
    store_memory_preimage(root, original_note, now_ms=1000)

    plans = []
    for phase, wanted_note, wanted_corpus in (
        ("preview", original_note, original_corpus),
        ("apply", retained_note, retained_corpus),
        ("repeat", retained_note, retained_corpus),
    ):
        origins = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
        report = forget_memory_entries(
            config=MemoryConfig(root),
            agent_id="main",
            origins=origins,
            session_ids=["target"],
            dry_run=phase == "preview",
            now_ms=2000,
        )
        assert not report.refusals
        assert (note.read_bytes() if note.is_file() else b"") == wanted_note.encode(), phase
        assert corpus.read_bytes() == wanted_corpus.encode(), phase
        [backup] = read_memory_preimages(root)
        assert backup["content"] == wanted_note, phase
        assert backup["contentHash"] == hashlib.sha256(wanted_note.encode()).hexdigest()
        assert report.artifacts["memoryEntries"] == 0
        plans.append(report.artifacts)
        marked = [row.session_id for row in origins.list_session_tombstones("main")]
        assert marked == ([] if phase == "preview" else ["target"])
    for key in (
        "memoryFiles",
        "memoryLines",
        "sessionCorpusFiles",
        "backups",
    ):
        assert [plan[key] for plan in plans] == [1, 1, 0], key
    removed_rows = len(original_corpus.splitlines()) - len(retained_corpus.splitlines())
    assert [plan["sessionCorpusLines"] for plan in plans] == [removed_rows, removed_rows, 0]


@pytest.mark.parametrize(
    "reference",
    [
        pytest.param(CROSS_REFERENCE, id="other-cites-target-path"),
        pytest.param(
            "[main/sessions/main/target#L1] User: See main:other\n", id="target-cites-other-scope"
        ),
        pytest.param(
            "[main/sessions/main/target#L1] User: See [other:survivor]\n",
            id="target-cites-other-agent-scope",
        ),
    ],
)
def test_cross_reference_cannot_seed_deletion_of_a_copy(tmp_path: Path, reference: str) -> None:
    retained = reference.replace("\n", "\r\n")
    copied = retained.split("] ", 1)[1]
    _check_forget_files(
        tmp_path,
        original_note=copied + QUOTE,
        retained_note=copied,
        original_corpus=retained + f"[main/sessions/main/target#L1] {QUOTE}",
        retained_corpus=retained,
    )


def _scrub(content: str, *selected: str) -> str:
    return scrub_memory_content(
        content=content,
        entry_keys={"selected"},
        agent_id="main",
        session_ids={"target", *selected},
        corpus_snippets={QUOTE},
    ).content


@pytest.mark.parametrize(
    "retained",
    [
        f"Session ID: survivor\n{QUOTE}\n\n",
        f"Session ID: survivor\n{QUOTE}\n",
        f"- Session ID: survivor\n  - {QUOTE}\n",
        f"1. [other:target]\n   {QUOTE}\n",
        f"## From main:survivor\n{QUOTE}\n### Candidates\n",
        f"## From main:survivor\n[main:survivor] More context.\n{QUOTE}\n## Candidates\n",
        f"## From main:survivor\n~~~\n# Example\n~~~\n{QUOTE}\n## Candidates\n",
        "~~~\n## From main:survivor\n~~~\n",
    ],
)
def test_quote_ownership_stops_at_the_next_entry(retained: str) -> None:
    assert _scrub(retained + f"- Candidate: {QUOTE}\n") == retained


def test_numbered_foreign_scope_does_not_protect_a_more_indented_sibling() -> None:
    retained = f"1. [other:target]\n   {QUOTE}\n"
    assert _scrub(retained + f"  2. {QUOTE}\n") == retained


def test_nested_owners_restore_protection_at_each_sibling() -> None:
    outer = "## From main:survivor\n- [main:target]\n"
    inner = f"  - [other:target]\n    - {QUOTE}\n"
    sibling = f"- {QUOTE}\n"
    source = outer + f"  - {QUOTE}\n" + inner + f"  - {QUOTE}\n" + sibling
    assert _scrub(source) == outer + inner + sibling


def test_selected_parent_quote_and_child_are_both_removed() -> None:
    heading = "## From main:survivor\n"
    sibling = f"- {QUOTE}\n"
    selected = f"- [main:target] {QUOTE}\n  {QUOTE}\n"
    assert _scrub(heading + selected + sibling) == heading + sibling


def test_selected_list_parent_owns_a_second_paragraph_but_not_the_next_item() -> None:
    parent = "## From main:survivor\n- [main:target]\n\n"
    sibling = f"- {QUOTE}\n"
    assert _scrub(parent + f"  {QUOTE}\n" + sibling) == parent + sibling


def test_nested_owner_uses_tab_columns_for_its_child() -> None:
    parent = "## From main:survivor\n- Parent.\n  - [main:target]\n"
    sibling = f"- {QUOTE}\n"
    assert _scrub(parent + f"\t\t{QUOTE}\n" + sibling) == parent + sibling


def test_horizontal_rule_after_session_body_is_still_a_boundary() -> None:
    retained = f"Session ID: survivor\n{QUOTE}\n---\n"
    assert _scrub(retained + f"- Candidate: {QUOTE}\n") == retained


@pytest.mark.parametrize("underline", ["===", "---"])
def test_setext_owner_keeps_its_quote_until_the_next_heading(underline: str) -> None:
    retained = f"From main:survivor\n{underline}\n{QUOTE}\n\nCandidates\n---\n"
    assert _scrub(retained + QUOTE) == retained


def test_session_key_in_a_list_item_cannot_override_its_heading() -> None:
    retained = f"## From main:survivor\n- Session key agent:main:target:alice\n  {QUOTE}\n"
    assert _scrub(retained) == retained


def test_session_label_in_a_quote_is_not_a_new_owner(tmp_path: Path) -> None:
    quote = "User: See Session ID: target; for details."
    _check_selected_quotes(
        tmp_path, f"## From main:survivor\n{quote}\n", f"- [main:target] {quote}\n", quote
    )


def test_overlapping_quotes_still_allow_an_external_target() -> None:
    quote = "User: Keep [main:target] in this note."
    retained = f"## From main:survivor\n{quote}\n"
    result = scrub_memory_content(
        content=retained + f"- [main:target] {quote}\n",
        agent_id="main",
        session_ids={"target"},
        corpus_snippets={"User: Keep [main:target]", "[main:target] in this note."},
        entry_keys=set(),
    )
    assert result.content == retained


@pytest.mark.parametrize(
    "selected",
    [
        f"- [main:target] {QUOTE}\n",
        f"### From main:target\n{QUOTE}\n",
        f"Session ID: target\n{QUOTE}\n",
        f"<!-- memory-remains-memory-promotion:selected -->\n- {QUOTE}\n",
    ],
)
def test_explicit_target_inside_another_session_heading_is_still_removed(selected: str) -> None:
    retained = f"## From main:survivor\n{QUOTE}\n"
    assert _scrub(retained + selected) == retained


def test_indented_session_heading_cannot_delete_its_list_sibling() -> None:
    parent = "- Parent.\n"
    sibling = "- Keep this sibling.\n"
    assert _scrub(parent + "  ## Session ID: target\n  Remove.\n" + sibling) == parent + sibling


@pytest.mark.parametrize(
    "citation",
    [
        "sEsSiOn ID: survivor;",
        "Session ID: Target;",
        "main:other",
        "[main:other.jsonl#L2]",
        "([other-agent:target#L2])",
        "[main:target][other:survivor]",
        "[other/sessions/main/target#L3]",
        "[main/sessions/other/target#L4]",
        "[see also](sessions/main/other#L5)",
        "sessions/main/target.jsonl.bak.2026-05-26T16-00-00.123Z",
    ],
)
def test_any_unselected_citation_protects_a_mixed_line(citation: str) -> None:
    retained = f"- Session ID: target; {citation} {QUOTE}\r\n"
    assert _scrub(retained + QUOTE) == retained


def test_all_cited_sessions_selected_including_transcript_names() -> None:
    rows = (
        f"- Session ID: target; [main/sessions/main/other#L2] {QUOTE}\n"
        f"- [main/sessions/main/target.jsonl#L1] {QUOTE}\n"
        f"- [main/sessions/main/target.jsonl.reset.2026-05-26T16-00-00.123Z#L2] {QUOTE}\n"
    )
    assert _scrub(rows, "other") == ""


def test_scope_protection_respects_boundaries_and_selected_ids() -> None:
    rows = (
        f"- [main:target.jsonl] {QUOTE}\n"
        f"- [main:sessions/main/target#L2] {QUOTE}\n"
        f"- Unrelated prefix domain:survivor {QUOTE}\n"
        f"- Meeting [12:30] {QUOTE}\n"
        f"- [mailto:user@example.org] {QUOTE}\n"
        f"- See https://example.org/[other:survivor] {QUOTE}\n"
        f"- See https://example.org/?q=[other:survivor] {QUOTE}\n"
        f"- Session key agent:main:dm:alice {QUOTE}\n"
        f"- See https://example.org/main:survivor {QUOTE}\n"
        "## From main:target and main:other\nRemove both.\n"
    )
    assert _scrub(rows, "other") == ""


@pytest.mark.parametrize(
    "selected",
    [
        "Session ID: target\nRemove.\n",
        "## Session ID: target\nRemove.\n",
        "- Session ID: target\n  - Remove.\n",
        "<!-- memory-core-memory-promotion:selected -->\n",
        "<!-- memory-remains-memory-promotion:selected -->\n- Remove.\n  Detail.\n",
        "<!-- openclaw-memory-lineage:fact -->\n<!-- openclaw-memory-promotion:selected -->\n",
    ],
)
def test_session_and_promotion_ranges_end_before_other_citations(selected: str) -> None:
    retained = "  - [main/sessions/main/survivor#L2] Keep.\r\n    Keep detail."
    assert _scrub(selected + retained) == retained


@pytest.mark.parametrize(
    "example",
    [
        f"```md\r\nSession ID: target\r\n{QUOTE}\r\n```\r\n",
        f"> ~~~\n> {QUOTE}\n> ~~~\n",
        f"    {QUOTE}\n",
        f"~~~\n<!-- memory-remains-memory-promotion:selected -->\n{QUOTE}\n",
    ],
)
def test_code_examples_never_authorize_deletion(example: str) -> None:
    retained = "Previous\rline.\n\n" + example
    assert _scrub(QUOTE + "\n" + retained) == retained


def test_code_ends_before_a_real_session_even_with_a_stray_carriage_return() -> None:
    retained = "Previous\rline.\n~~~\nSession ID: target\n~~~\n"
    assert _scrub(retained + "Session ID: target\nRemove.\n") == retained


def test_copied_markers_cannot_claim_other_entries() -> None:
    retained = "<!-- memory-core-memory-promotion:unknown -->\n- Keep this fact.\n"
    assert _scrub("## Session ID: target\nRemove.\n" + retained) == retained
    receipt = "<!-- openclaw:session-import:main:target:" + "A" * 43 + " -->"
    copied = f"Note {QUOTE} {receipt}\n"
    assert _scrub(copied) == copied
    cited = f"- [main/sessions/main/other#L2] Keep {receipt}\n  {QUOTE}\n"
    assert _scrub(cited) == cited


def test_incomplete_promotions_cannot_consume_independent_entries() -> None:
    marker = "<!-- memory-remains-memory-promotion:selected -->\n"
    heading = "## Other heading\nKeep.\n"
    assert _scrub("## Session ID: target\n" + marker + heading) == heading
    assert _scrub("- Session ID: target\n  " + marker + "- Keep.\n") == "- Keep.\n"
    sibling = "<!-- memory-core-memory-lineage:keep -->\n<!-- memory-core-memory-promotion:other -->\n- Keep.\n"
    assert _scrub(marker + sibling) == sibling


def test_mixed_origins_remove_the_promotion_but_preserve_independent_citations(
    tmp_path: Path,
) -> None:
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
    ledger.record(
        "main",
        [
            MemoryEntryOrigin("shared", "main", sid, None, "owner", 1)
            for sid in ("target", "survivor")
        ],
    )
    note = tmp_path / "MEMORY.md"
    note.write_bytes(
        (
            "<!-- memory-remains-memory-promotion:shared -->\n"
            "- Remove this promotion. See https://example.org/sessions/new.\n"
            "  " + BY_PATH
        ).encode()
    )
    report = forget_memory_entries(
        config=MemoryConfig(tmp_path), agent_id="main", origins=ledger, session_ids=["target"]
    )
    assert not report.refusals
    assert report.mixed_lineage_entry_keys == ["shared"]
    assert report.artifacts["memoryEntries"] == 1
    assert note.read_bytes() == ("  " + BY_PATH).encode()
