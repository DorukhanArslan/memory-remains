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


@pytest.mark.parametrize(
    ("other_quotes", "other_reference"),
    [
        pytest.param("", "", id="plain-control"),
        pytest.param(BY_LABEL, "", id="other-session-label"),
        pytest.param(BY_PATH, "", id="other-session-path"),
        pytest.param(f"- [main:other] {QUOTE}\r\n", "", id="other-session-scope"),
        pytest.param("", CROSS_REFERENCE, id="other-session-cites-target"),
        pytest.param(BY_LABEL + BY_PATH, CROSS_REFERENCE, id="combined"),
    ],
)
def test_forget_preserves_other_sessions_on_disk(
    tmp_path: Path, other_quotes: str, other_reference: str
) -> None:
    _check_quotation_removal(tmp_path, QUOTE, other_quotes, other_reference)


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


def test_url_alone_cannot_select_a_session_heading() -> None:
    retained = "## See https://example.org/sessions/main/target\nKeep this.\n"
    assert _scrub(retained) == retained


def _check_quotation_removal(
    tmp_path: Path, quote: str, other_quotes: str, other_reference: str
) -> None:
    root = tmp_path / "workspace"
    note = root / "MEMORY.md"
    corpus = root / "memory/.dreams/session-corpus/2026-08-26.txt"
    corpus.parent.mkdir(parents=True)
    retained_note = "# Long-Term Memory\r\nKeep this.\n" + other_quotes
    retained_corpus = (
        "[main/sessions/main/survivor#L1] User: Keep this unrelated fact.\n" + other_reference
    )
    original_note = retained_note + f"- Candidate: {quote}\r\n"
    original_corpus = f"[main/sessions/main/target#L1] {quote}\r\n" + retained_corpus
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
        assert note.read_bytes() == wanted_note.encode(), phase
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
        "sessionCorpusLines",
        "backups",
    ):
        assert [plan[key] for plan in plans] == [1, 1, 0], key


@pytest.mark.parametrize(
    "reference",
    [
        pytest.param(CROSS_REFERENCE, id="other-cites-target-path"),
        pytest.param(
            "[main/sessions/main/target#L1] User: See main:other\n", id="target-cites-other-scope"
        ),
    ],
)
def test_cross_reference_cannot_seed_deletion_of_a_copy(tmp_path: Path, reference: str) -> None:
    corpus = tmp_path / "memory/.dreams/session-corpus/2026-08-26.txt"
    corpus.parent.mkdir(parents=True)
    retained = reference.replace("\n", "\r\n")
    corpus.write_bytes((retained + f"[main/sessions/main/target#L1] {QUOTE}").encode())
    note = tmp_path / "MEMORY.md"
    copied = retained.split("] ", 1)[1].encode()
    note.write_bytes(copied + QUOTE.encode())
    report = forget_memory_entries(
        config=MemoryConfig(tmp_path),
        agent_id="main",
        origins=MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite"),
        session_ids=["target"],
    )
    assert not report.refusals
    assert report.artifacts["sessionCorpusLines"] == report.artifacts["memoryLines"] == 1
    assert note.read_bytes() == copied
    assert corpus.read_bytes() == retained.encode()


def _scrub(content: str, *selected: str) -> str:
    return scrub_memory_content(
        content=content,
        entry_keys={"selected"},
        agent_id="main",
        session_ids={"target", *selected},
        corpus_snippets={QUOTE},
    ).content


@pytest.mark.parametrize(
    "citation",
    [
        "sEsSiOn ID: survivor;",
        "Session ID: Target;",
        "main:other",
        "[main:other.jsonl#L2]",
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
