"""Forget must preserve unrelated backup records and later publications."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import MemoryEntryOriginLedger, forget_memory_entries
from memory_remains.consolidation.artifacts import (
    preimage_path,
    read_memory_preimages,
    store_memory_preimage,
)
from memory_remains.consolidation.forget import MemoryWriteConflictError

_REMOVED = "Session ID: target\r\nSelected text.\n"
_KEPT = "\nKeep this note.\n"
_TARGET = {"content": _REMOVED + _KEPT, "createdAt": "first", "source": {"index": 7}}
_CLEAN = {**_TARGET, "content": _KEPT, "contentHash": sha256(_KEPT.encode()).hexdigest()}


def _write(root: Path, raw: bytes) -> Path:
    path = preimage_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    return path


def _forget(root: Path, *, preview: bool = False, **kwargs):
    return forget_memory_entries(
        config=MemoryConfig(root),
        origins=MemoryEntryOriginLedger(lambda _: root / "origins.sqlite"),
        session_ids=["target"],
        agent_id="main",
        dry_run=preview,
        **kwargs,
    )


def _assert_untouched(root: Path, raw: bytes) -> None:
    path = _write(root, raw)
    stamp = path.stat().st_mtime_ns
    for dry in (True, False, False):
        report = _forget(root, preview=dry)
        assert report.artifacts["backups"] == 0
        assert report.byte_ranges == []
        assert path.read_bytes() == raw
        assert path.stat().st_mtime_ns == stamp


@pytest.mark.parametrize(
    "row",
    [
        {},
        {"content": None},
        {"content": False},
        {"content": 17},
        {"content": {"note": _REMOVED}},
        {"content": [_REMOVED]},
    ],
)
def test_unrecognized_backup_content_stays_opaque(tmp_path: Path, row: dict) -> None:
    _assert_untouched(tmp_path, json.dumps({"version": 1, "entries": [row]}).encode())


@pytest.mark.parametrize(
    "raw",
    [
        b"null",
        b"[]",
        b"{}",
        b'{"entries":{}}',
        b'{"entries":null}',
        b'{"entries": [',
        b'{"entries": ["\xff"]}',
    ],
)
def test_unreadable_or_invalid_backup_store_is_never_replaced(tmp_path: Path, raw: bytes) -> None:
    _assert_untouched(tmp_path, raw)


@pytest.mark.parametrize("metadata", [{}, {"version": 8, "custom": {"keep": [True, 9, "🌎"]}}])
def test_only_selected_strings_change_in_a_mixed_backup_file(
    tmp_path: Path, metadata: dict
) -> None:
    left = ["raw", None, {"content": None}, False, {"content": ["opaque"]}]
    middle = [{"content": "Retained."}, [_REMOVED], 99, {"metadata": "unknown"}]
    right = [{"content": {"note": "keep"}}, "tail"]
    entries = [*left, _TARGET, *middle, _TARGET, *right]
    raw = json.dumps({**metadata, "entries": entries}).encode()
    path = _write(tmp_path, raw)
    before = read_memory_preimages(tmp_path)
    preview = _forget(tmp_path, preview=True)
    assert path.read_bytes() == raw
    applied = _forget(tmp_path)
    assert preview.artifacts["backups"] == applied.artifacts["backups"] == 2
    assert (
        preview.byte_ranges
        == applied.byte_ranges
        == [
            dict(
                relativePath=path.relative_to(tmp_path).as_posix(),
                startByte=0,
                endByte=len(_REMOVED.encode()),
                replacementBytes=0,
                backupIndex=i,
            )
            for i in (2, 5)
        ]
    )
    assert [i for i, item in enumerate(before) if item == _TARGET] == [2, 5]
    assert json.loads(path.read_bytes()) == {
        **metadata,
        "entries": [*left, _CLEAN, *middle, _CLEAN, *right],
    }
    after = path.read_bytes()
    assert _forget(tmp_path).byte_ranges == []
    assert path.read_bytes() == after


@pytest.mark.parametrize("operation", ["append", "replace", "metadata", "reformat", "remove"])
def test_concurrent_backup_changes_require_a_fresh_plan(tmp_path: Path, operation: str) -> None:
    store_memory_preimage(tmp_path, _TARGET["content"], now_ms=1000)
    path = preimage_path(tmp_path)
    raw = path.read_bytes()
    preview = _forget(tmp_path, preview=True)
    assert path.read_bytes() == raw
    assert preview.artifacts["backups"] == 1
    changes = []

    def other_writer(_):
        if operation == "append":
            store_memory_preimage(tmp_path, "Fresh unrelated backup.", now_ms=2000)
        elif operation == "replace":
            path.write_text(json.dumps({"entries": [{"content": "Replacement."}]}))
        elif operation == "metadata":
            path.write_text(json.dumps({**json.loads(raw), "additional": 1}))
        elif operation == "reformat":
            path.write_bytes(raw.replace(b"\n", b"\r\n"))
        else:
            path.unlink()
        changes.append(path.read_bytes() if path.exists() else None)
        return ()

    with pytest.raises(MemoryWriteConflictError):
        _forget(tmp_path, corpus_entries=other_writer)
    assert changes == [path.read_bytes() if path.exists() else None]
    assert not list(path.parent.glob("*.tmp"))

    retry = _forget(tmp_path)
    if operation in ("append", "metadata", "reformat"):
        assert retry.byte_ranges == preview.byte_ranges
        expected = json.loads(changes[0])
        expected["entries"][0].update(content=_KEPT, contentHash=_CLEAN["contentHash"])
        assert json.loads(path.read_bytes()) == expected
    else:
        assert retry.byte_ranges == []
        assert changes == [path.read_bytes() if path.exists() else None]
