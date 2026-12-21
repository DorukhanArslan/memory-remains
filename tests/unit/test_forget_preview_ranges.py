"""The public Forget plan identifies the original bytes of each proposed edit."""

import json
from pathlib import Path

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import (
    MemoryEntryOriginLedger,
    MemoryForgetReport,
    forget_memory_entries,
)
from memory_remains.consolidation.artifacts import (
    read_memory_preimages,
    store_memory_preimage,
)

_BACKUP = "memory/.dreams/consolidation-preimages.json"
_CORPUS = "memory/.dreams/session-corpus/2026-12-01.txt"


def _forget(root: Path, *, preview: bool) -> MemoryForgetReport:
    return forget_memory_entries(
        config=MemoryConfig(root),
        origins=MemoryEntryOriginLedger(lambda _: root / "origins.sqlite"),
        agent_id="main",
        session_ids=["target"],
        dry_run=preview,
    )


def _snapshot(root: Path) -> dict[Path, tuple[int, bytes]]:
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def _check_plan(root: Path, expected: list[dict]) -> None:
    before = _snapshot(root)
    preview = _forget(root, preview=True)
    assert _snapshot(root) == before
    assert preview.byte_ranges == expected
    assert "byteRanges" not in preview.to_json()
    assert preview.to_json(include_byte_ranges=True) == {
        **preview.to_json(),
        "byteRanges": expected,
    }
    assert "private" not in json.dumps(preview.to_json(include_byte_ranges=True))
    assert str(root) not in repr(preview)
    assert "byte_ranges" not in repr(preview)
    applied = _forget(root, preview=False)
    assert applied.byte_ranges == expected
    assert applied.artifacts == preview.artifacts
    after = _snapshot(root)
    assert _forget(root, preview=True).to_json(include_byte_ranges=True)["byteRanges"] == []
    assert _forget(root, preview=False).byte_ranges == []
    assert _snapshot(root) == after


@pytest.mark.parametrize("path", ["MEMORY.md", "memory/2026-12-01.md", "USER.md", "DREAMS.md"])
def test_preview_measures_disjoint_ranges_in_original_file_bytes(tmp_path: Path, path: str) -> None:
    note = tmp_path / path
    note.parent.mkdir(exist_ok=True)
    prefix = "- Parent 🌍\r\n".encode() + b"  1. Keep \xff\r\n"
    selected = b"  2. Session ID: target\r\n     private \xfe\n"
    keep = b"  3. Keep\n\n~~~\nSession ID: target\n~~~\r\n"
    tail = b"Session ID: target\nprivate \xe2\x98"
    raw = prefix + selected + keep + tail
    note.write_bytes(raw)
    _check_plan(
        tmp_path,
        [
            dict(
                relativePath=path,
                startByte=len(prefix),
                endByte=len(prefix + selected),
                replacementBytes=0,
            ),
            dict(
                relativePath=path,
                startByte=len(raw) - len(tail),
                endByte=len(raw),
                replacementBytes=0,
            ),
        ],
    )
    assert note.read_bytes() == prefix + keep


def test_preview_coalesces_adjacent_corpus_rows_and_keeps_foreign_quotation(tmp_path: Path) -> None:
    corpus = tmp_path / _CORPUS
    corpus.parent.mkdir(parents=True)
    quote = b"User: This private synthetic quotation."
    keep = b"[main/sessions/main/other#L1] " + quote + b"\n"
    selected = b"[main/sessions/main/target#L1] " + quote + b"\r\n"
    selected += b"[main/sessions/main/target#L2] User: private \xff"
    corpus.write_bytes(keep + selected)
    note = tmp_path / "MEMORY.md"
    line = b"- Candidate: " + quote + b"\r\n"
    note.write_bytes(keep + line)
    _check_plan(
        tmp_path,
        [
            dict(
                relativePath=_CORPUS,
                startByte=len(keep),
                endByte=len(keep + selected),
                replacementBytes=0,
            ),
            dict(
                relativePath=note.name,
                startByte=len(keep),
                endByte=len(keep + line),
                replacementBytes=0,
            ),
        ],
    )
    assert corpus.read_bytes() == note.read_bytes() == keep


def test_preview_distinguishes_unlink_from_an_empty_rewrite(tmp_path: Path) -> None:
    corpus = tmp_path / _CORPUS
    corpus.parent.mkdir(parents=True)
    raw = b"\r\n[main/sessions/main/target#L1] User: private words.\n \t"
    corpus.write_bytes(raw)
    note = tmp_path / "MEMORY.md"
    selected = b"Session ID: target\nprivate"
    note.write_bytes(selected)
    _check_plan(
        tmp_path,
        [
            dict(
                relativePath=_CORPUS,
                startByte=0,
                endByte=len(raw),
                replacementBytes=0,
                removeFile=True,
            ),
            dict(relativePath=note.name, startByte=0, endByte=len(selected), replacementBytes=0),
        ],
    )
    assert not corpus.exists()
    assert note.read_bytes() == b""


def test_preview_addresses_each_decoded_backup_by_its_original_index(tmp_path: Path) -> None:
    retained = ["First.\n", "Keep this.\n", "🌍\t\r\n", "Truncated: \udcff\n"]
    selected = "Session ID: target\nprivate 🌍"
    for index, prefix in enumerate(retained):
        content = prefix if index == 1 else prefix + selected
        store_memory_preimage(tmp_path, content, now_ms=index * 1000)
    _check_plan(
        tmp_path,
        [
            dict(
                relativePath=_BACKUP,
                backupIndex=i,
                startByte=len(retained[i].replace("\udcff", "\ufffd").encode()),
                endByte=len((retained[i].replace("\udcff", "\ufffd") + selected).encode()),
                replacementBytes=0,
            )
            for i in (0, 2, 3)
        ],
    )
    assert [item["content"] for item in read_memory_preimages(tmp_path)] == retained


def test_preview_keeps_each_separator_at_its_original_gap(tmp_path: Path) -> None:
    note = tmp_path / "MEMORY.md"
    prefix = b"- 1. Nested.\r\n"
    first = b"# Session ID: target\r\nprivate\r\n\r\n"
    code = b"    Session ID: target\r\n    code.\r\nIndependent.\n\n"
    middle = code + b"<div>Kept text.</div>\n"
    second = b"# Session ID: target\nprivate\n\n"
    raw = prefix + first + middle + second + code
    note.write_bytes(raw)
    _check_plan(
        tmp_path,
        [
            dict(
                relativePath=note.name,
                startByte=len(prefix),
                endByte=len(prefix + first),
                replacementBytes=len(b"<!-- -->\r\n\r\n"),
            ),
            dict(
                relativePath=note.name,
                startByte=len(prefix + first + middle),
                endByte=len(raw) - len(code),
                replacementBytes=1,
            ),
        ],
    )
    assert note.read_bytes() == prefix + b"<!-- -->\r\n\r\n" + middle + b"\n" + code


def test_apply_replans_after_an_edit_since_preview(tmp_path: Path) -> None:
    note = tmp_path / "MEMORY.md"
    raw = b"Session ID: target\nprivate"
    note.write_bytes(raw)
    assert _forget(tmp_path, preview=True).byte_ranges == [
        dict(relativePath=note.name, startByte=0, endByte=len(raw), replacementBytes=0)
    ]
    prefix = b"Independent edit.\r\n"
    note.write_bytes(prefix + raw)
    assert _forget(tmp_path, preview=False).byte_ranges == [
        dict(
            relativePath=note.name,
            startByte=len(prefix),
            endByte=len(prefix + raw),
            replacementBytes=0,
        )
    ]
    assert note.read_bytes() == prefix
