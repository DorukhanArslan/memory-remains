"""Backup updates retain unknown JSON tokens and cannot republish a stale snapshot."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import threading

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import (
    MemoryEntryOriginLedger,
    forget_memory_entries,
    read_memory_preimages,
    store_memory_preimage,
)
from memory_remains.consolidation.artifacts import preimage_path
from memory_remains.consolidation.forget import MemoryWriteConflictError
from memory_remains.consolidation.store import memory_workspace_lock


def _forget(root, dry_run=False):
    return forget_memory_entries(
        config=MemoryConfig(root),
        origins=MemoryEntryOriginLedger(lambda _: root / "ledger.sqlite"),
        agent_id="main",
        session_ids=["target"],
        dry_run=dry_run,
    )


def _seed(root, raw):
    path = preimage_path(root)
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    return path


@pytest.mark.parametrize(
    "number",
    [
        b"1e400",
        b"-1e400",
        b"1e-400",
        b"9007199254740993.0",
        b"0.12345678901234567890123456789",
        b"-0",
        b"-0.0",
        b"17",
        b"5e-324",
    ],
)
@pytest.mark.parametrize("has_hash", [False, True])
def test_forget_changes_only_selected_json_bytes(tmp_path, number, has_hash):
    selected = rb"Session ID: target\r\u000Aremove this.\n"
    retained = rb"\u00c4\\n\/\t\uD83D\uDE00\n"
    key = rb'"content\u0048ash" : '
    digest = sha256(json.loads(b'"' + retained + b'"').encode()).hexdigest().encode()
    before_hash = b", " + key + b'"old"' if has_hash else b""
    raw = (
        b'{\r\n\t"metric": N, "opaque": {"escaped": "\\u0041"}, "entries" : [\r\n'
        b'  {"content": N}, null, "[},]", {"content":"unchanged", "metric": N},\r\n'
        rb'  {"co\u006Etent": "'
        + retained
        + selected
        + b'", "other": [N]'
        + before_hash
        + b'}\r\n], "last":N}\r\n'
    ).replace(b"N", number)
    path = _seed(tmp_path, raw)
    preview = _forget(tmp_path, dry_run=True)
    assert path.read_bytes() == raw
    assert len(preview.byte_ranges) == 1 and preview.byte_ranges[0]["backupIndex"] == 2
    assert _forget(tmp_path).byte_ranges == preview.byte_ranges
    expected = raw.replace(selected, b"")
    if has_hash:
        expected = expected.replace(b'"old"', b'"' + digest + b'"')
    else:
        expected = expected.replace(b"}\r\n]", b',"contentHash":"' + digest + b'"}\r\n]')
    assert path.read_bytes() == expected
    assert _forget(tmp_path).byte_ranges == []
    assert path.read_bytes() == expected


@pytest.mark.parametrize(
    "raw",
    [
        rb'{"entries":[],"entries":[{"content":"Session ID: target"}]}',
        rb'{"entries":[{"content":"one","co\u006etent":"Session ID: target"}]}',
        rb'{"entries":[{"content":"Session ID: target","contentHash":0,"contentHash":1}]}',
        rb'{"entries":[{"content":"Session ID: target"}],"meta":1,"meta":2}',
        rb'{"entries":[{"content":"Session ID: target"},{"nested":{"a":1,"a":2}}]}',
    ],
)
def test_ambiguous_backup_documents_are_refused_before_publication(tmp_path, raw):
    path = _seed(tmp_path, raw)
    for apply in (
        lambda: _forget(tmp_path, dry_run=True),
        lambda: _forget(tmp_path),
        lambda: store_memory_preimage(tmp_path, "New.", 1000),
    ):
        with pytest.raises(MemoryWriteConflictError):
            apply()
        assert path.read_bytes() == raw
        assert not (tmp_path / "ledger.sqlite").exists()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"entries":{} }',
        b'{"entries": [',
        b'{"entries":[{"value":NaN}]}',
        b"\xff",
        b"",
    ],
)
def test_append_refuses_an_unreadable_existing_document(tmp_path, raw):
    path = _seed(tmp_path, raw)
    with pytest.raises(MemoryWriteConflictError):
        store_memory_preimage(tmp_path, "New.", now_ms=1000)
    assert path.read_bytes() == raw


def test_rotation_preserves_opaque_rows_and_custom_envelope(tmp_path):
    raw = (
        rb'{"extra":1e400,"entries" : [null, {"content" : 1e-499}, '
        rb'{"unknown":"\u00ff"}, "opaque", {"content":"\u0070reserved"}], "version":9}'
    )
    path = _seed(tmp_path, raw)
    with memory_workspace_lock(tmp_path):
        for stamp in (1, 2, 3, 4, 5, 6, 9, 7, 8, 8):
            store_memory_preimage(tmp_path, f"note {stamp}", now_ms=1000 * stamp)
    updated = path.read_bytes()
    assert updated.startswith(raw.split(b"],")[0] + b",")
    assert updated.endswith(b'], "version":9}')
    entries = read_memory_preimages(tmp_path)
    assert entries[2]["content"] == "preserved"
    assert [item["content"] for item in entries[3:]] == [f"note {i}" for i in range(2, 10)]


def test_a_pending_backup_append_cannot_restore_a_forgotten_claim(tmp_path: Path, monkeypatch):
    selected = "Session ID: target\nRemove this.\n"
    keep = "\nIndependent note.\n"
    store_memory_preimage(tmp_path, selected + keep, now_ms=1000)
    started = threading.Event()
    resume = threading.Event()
    original = Path.read_bytes
    owner = threading.get_ident()

    def pause(path):
        result = original(path)
        if path == preimage_path(tmp_path) and threading.get_ident() != owner:
            started.set()
            assert resume.wait(5)
        return result

    with ThreadPoolExecutor(max_workers=1) as executor:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_bytes", pause)
            writer = executor.submit(store_memory_preimage, tmp_path, "New independent note.", 2000)
            try:
                assert started.wait(5)
                assert _forget(tmp_path).artifacts["backups"] == 1
            finally:
                resume.set()
            with pytest.raises(MemoryWriteConflictError):
                writer.result(timeout=5)
    assert [item["content"] for item in read_memory_preimages(tmp_path)] == [keep]
    store_memory_preimage(tmp_path, "New independent note.", now_ms=2000)
    assert [item["content"] for item in read_memory_preimages(tmp_path)] == [
        keep,
        "New independent note.",
    ]
    assert _forget(tmp_path, dry_run=True).byte_ranges == []


@pytest.mark.parametrize("bad_field", ["createdAt", "contentHash"])
def test_rotation_does_not_evict_a_malformed_snapshot(tmp_path, bad_field):
    malformed = {
        "content": "Kept.",
        "createdAt": "1970-01-01T00:00:00.000Z",
        "contentHash": sha256(b"Kept.").hexdigest(),
    }
    malformed[bad_field] = "1969-11-31T00:00:00.000Z" if bad_field == "createdAt" else "0" * 64
    raw = json.dumps(malformed).encode()
    path = _seed(tmp_path, b'{"entries":[' + raw + b"]}")
    for stamp in range(1, 11):
        store_memory_preimage(tmp_path, f"note {stamp}", now_ms=1000 * stamp)
    assert path.read_bytes().startswith(b'{"entries":[' + raw + b",")
    assert len(read_memory_preimages(tmp_path)) == 9


def test_repeated_append_keeps_snapshot_extensions_and_escapes(tmp_path):
    digest = sha256(b"A").hexdigest().encode()
    raw = (
        rb'{"entries" : [0, {"content" : "\u0041","extension":1e-500,'
        b'"createdAt":"1970-01-01T00:00:01.000Z","contentHash":"' + digest + b'"}, false ] }\n'
    )
    path = _seed(tmp_path, raw)
    store_memory_preimage(tmp_path, "A", 1000)
    assert path.read_bytes() == raw


def test_protective_comment_preserves_escaped_neighbors(tmp_path):
    before = rb"- 1. \u0041\r\u000a"
    selected = rb"# Session ID: target\r\u000ASecret.\r\n\r\n"
    after = rb"    \u0042\r\u000A"
    raw = b'{"entries":[{"contentHash":"old","content":"' + before + selected + after + b'"}]}'
    path = _seed(tmp_path, raw)
    preview = _forget(tmp_path, dry_run=True)
    assert path.read_bytes() == raw
    assert _forget(tmp_path).byte_ranges == preview.byte_ranges
    separator = rb"<!-- -->\r\n\r\n"
    expected = json.loads(b'"' + before + separator + after + b'"').encode()
    assert path.read_bytes() == raw.replace(selected, separator).replace(
        b"old", sha256(expected).hexdigest().encode()
    )


def test_nonstandard_numeric_tokens_are_never_republished(tmp_path):
    _raw = rb'{"value":NaN,"entries":[{"content":"Session ID: target"}]}'
    path = _seed(tmp_path, _raw)
    for preview in (True, False):
        assert _forget(tmp_path, dry_run=preview).byte_ranges == []
        assert path.read_bytes() == _raw


@pytest.mark.parametrize("after_write", [False, True], ids=["before", "after"])
def test_interrupted_backup_publication_retries_without_losing_metadata(
    tmp_path, monkeypatch, after_write
):
    from memory_remains.consolidation import forget

    selected = rb"Session ID: target\nRemove this.\n"
    raw = (
        rb'{"metric":1e400,"entries":[{"content":"'
        + selected
        + rb'\n\u0041","contentHash":"old"}]}'
    )
    path = _seed(tmp_path, raw)
    expected = raw.replace(selected, b"").replace(b"old", sha256(b"\nA").hexdigest().encode())
    publish = forget.write_json_atomic

    def interrupt(target, *args, **kwargs):
        if target != path:
            return publish(target, *args, **kwargs)
        if after_write:
            publish(target, *args, **kwargs)
        raise InterruptedError("backup publication")

    with monkeypatch.context() as patch:
        patch.setattr(forget, "write_json_atomic", interrupt)
        with pytest.raises(InterruptedError, match="backup publication"):
            _forget(tmp_path)
    assert path.read_bytes() == (expected if after_write else raw)
    _forget(tmp_path)
    assert path.read_bytes() == expected
    assert _forget(tmp_path).byte_ranges == []
    assert path.read_bytes() == expected
