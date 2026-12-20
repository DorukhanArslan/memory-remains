"""Deleting a session must leave adjacent code examples inert on every retry."""

from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.artifacts import (
    preimage_path,
    read_memory_preimages,
    store_memory_preimage,
)
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger

_SECTION = "# Session ID: target\nPrivate.\n\n"
_HEADING = "# Session ID: target\n"
_LABEL = "Session ID: target\n\n"


@pytest.mark.parametrize(
    ("prefix", "selected", "indent"),
    [
        (prefix, selected, indent)
        for prefix in ("- 1. Nested.\n", "1. - Nested.\n", "1. 1. Nested.\n", "1. - Nested.\n\n")
        for selected in (_SECTION, _HEADING, _LABEL)
        # A plain label needs an empty line to separate it from the preceding list.
        if selected != _LABEL or prefix.endswith("\n\n")
        for indent in ("    ", "\t")
    ]
    + [
        (prefix, _SECTION, indent)
        for prefix in (
            "<div>\nKept text.\n",
            "<div>Kept text.</div>\n",
            "<details>\n<summary>More</summary>\n",
        )
        for indent in ("    ", "\t", "      ")
    ],
)
@pytest.mark.parametrize(
    "marker", ["", "- ", "1. ", "# ", "Log "], ids=["label", "bullet", "number", "heading", "log"]
)
def test_repeat_preserves_code_after_nested_lists_and_html(
    tmp_path: Path, prefix: str, selected: str, indent: str, marker: str
) -> None:
    example = f"{indent}{marker}Session ID: target\n{indent}Example text.\n"
    suffix = example + "Independent fact.\n"
    source = prefix + selected + suffix
    note = tmp_path / "MEMORY.md"
    note.write_bytes(source.encode())
    store_memory_preimage(tmp_path, source, now_ms=1000)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")

    def forget() -> dict[str, int]:
        report = forget_memory_entries(
            config=MemoryConfig(tmp_path), agent_id="main", origins=ledger, session_ids=["target"]
        )
        assert not report.refusals
        return report.artifacts

    first = forget()
    assert first["memoryFiles"] == first["memoryEntries"] == first["backups"] == 1
    retained = note.read_bytes()
    backup = preimage_path(tmp_path).read_bytes()
    revision = ledger.index_revision("main")
    repeat = forget()
    assert note.read_bytes() == retained
    assert preimage_path(tmp_path).read_bytes() == backup
    assert ledger.index_revision("main") == revision
    assert not any(repeat.values())

    # HTML needs a blank line. A blank alone cannot close an enclosing list.
    separator = (
        "\n"
        if prefix.startswith("<")
        else "<!-- -->\n" + ("\n" if selected.endswith("\n\n") else "")
    )
    expected = prefix + separator + suffix
    assert retained == expected.encode()
    [preimage] = read_memory_preimages(tmp_path)
    assert preimage["content"] == expected
    tokens = MarkdownIt("commonmark").parse(expected)
    [code] = [token for token in tokens if token.type == "code_block"]
    start = (prefix + separator).count("\n")
    assert code.map == [start, start + example.count("\n")]
