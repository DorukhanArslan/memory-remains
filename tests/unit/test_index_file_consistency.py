"""Keep file bytes, metadata and published search provenance in one generation."""
from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path

import pytest

from memory_remains.index.sqlite_store import (
    MemoryIndexSourceChangedError,
    SQLiteMemoryStore,
    read_index_source,
)
from memory_remains.workspace import MemoryFile
from tests.unit.test_incremental_index import cache_rows, create_store


NOTE = "memory/a.md"
STAMP = 1_790_000_002_875_000_000


def _replace(path, body):
    other = path.with_suffix(".temp")
    other.write_bytes(body)
    os.utime(other, ns=(STAMP, STAMP))
    other.replace(path)


def _modify_on_open(monkeypatch, path, mutate, *, before=False):
    original = os.open
    calls = []

    def open_note(name, *args, **kwargs):
        if not isinstance(name, int) and Path(name) == path:
            calls.append(name)
            if before:
                mutate()
            elif len(calls) == 1:
                descriptor = original(name, *args, **kwargs)
                mutate()
                return descriptor
        return original(name, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_note)
    return calls


@pytest.mark.parametrize("replacement", [
    b"\xef\xbb\xbfCaf\xc3\xa9 \xf0\x9f\xa6\x8a\r\n", b"\xe2\x82a\xff", b"", b"first",
])
def test_replacement_before_open_uses_the_descriptor_for_bytes_and_stat(tmp_path, monkeypatch, replacement):
    file = MemoryFile("MEMORY.md", tmp_path / "MEMORY.md")
    file.abs_path.write_bytes(b"first")
    _modify_on_open(monkeypatch, file.abs_path, lambda: _replace(file.abs_path, replacement), before=True)
    read = read_index_source(file)
    assert read.text == replacement.decode("utf-8", "replace")
    assert read.hash == hashlib.sha256(read.text.encode()).hexdigest()
    assert (read.mtime, read.size) == (STAMP / 1_000_000, len(replacement))
    assert file.abs_path.read_bytes() == replacement


@pytest.mark.parametrize("timing", ["before-open", "after-open"])
@pytest.mark.parametrize("vector", [False, True])
def test_vanished_note_removes_only_its_own_rows(tmp_path, monkeypatch, vector, timing):
    store, workspace, provider = create_store(tmp_path, {NOTE: "gonecedar", "memory/b.md": "retainedfir"}, vector=vector)
    store.reindex(workspace)
    path = workspace.root / NOTE
    calls = _modify_on_open(monkeypatch, path, path.unlink, before=timing == "before-open")
    assert store.reindex(workspace) == 1 and calls == [path]
    reopened = SQLiteMemoryStore(store.config, provider)
    index = reopened.read_published_index()
    for key in ("chunks", "sources", "paths", "fts"):
        assert [row["path"] for row in index[key]] == ["memory/b.md"]
    assert not reopened.search_memory_keywords("gonecedar")
    assert reopened.search_memory_keywords("retainedfir")


@pytest.mark.parametrize("mutation", ["replace", "symlink", "append", "overwrite"])
def test_guarded_read_rejects_changes_after_open(tmp_path, monkeypatch, mutation):
    path = tmp_path / "MEMORY.md"
    path.write_bytes(b"first")
    replacement = tmp_path / "other"
    replacement.write_bytes(b"second")
    if mutation in {"replace", "symlink"}:
        def swap():
            if mutation == "replace":
                replacement.replace(path)
            else:
                path.unlink()
                path.symlink_to(replacement)

        _modify_on_open(monkeypatch, path, swap)
    else:
        original = os.fstat
        seen = False

        def stat_then_write(fd):
            nonlocal seen
            info = original(fd)
            if not seen and os.path.samestat(info, path.stat()):
                seen = True
                path.write_bytes(b"first revised" if mutation == "append" else b"third")
                os.utime(path, ns=(STAMP, STAMP))
            return info

        monkeypatch.setattr(os, "fstat", stat_then_write)
    with pytest.raises(MemoryIndexSourceChangedError, match="Memory source changed"):
        read_index_source(MemoryFile("MEMORY.md", path))


@pytest.mark.parametrize("error,failures,attempts", [
    (errno.EAGAIN, 1, 2), (errno.EWOULDBLOCK, 2, 3), (errno.EDEADLK, 3, 3), (errno.EACCES, 1, 1),
])
def test_transient_file_errors_reopen_only_while_recoverable(tmp_path, monkeypatch, error, failures, attempts):
    path = tmp_path / "MEMORY.md"
    path.write_bytes(b"first")
    file = MemoryFile("MEMORY.md", path)

    def interrupt():
        if len(calls) <= failures:
            _replace(path, b"fresh")
            raise OSError(error, "synthetic local read error")

    calls = _modify_on_open(monkeypatch, path, interrupt, before=True)
    delays = []
    monkeypatch.setattr("memory_remains.index.sqlite_store.time.sleep", delays.append)
    if attempts > failures:
        assert read_index_source(file).text == "fresh"
    else:
        with pytest.raises(OSError) as caught:
            read_index_source(file)
        assert caught.value.errno == error
    assert len(calls) == attempts and delays == [0.025, 0.05][:attempts - 1]


@pytest.mark.parametrize("vector", [False, True])
@pytest.mark.parametrize("refresh", ["full", "incremental", "selected"])
@pytest.mark.parametrize("save", ["timestamp", "replacement-byte", "different", "missing"])
def test_file_save_after_chunking_compares_content_and_publishes_final_metadata(
    tmp_path, monkeypatch, vector, refresh, save,
):
    store, workspace, provider = create_store(tmp_path, {NOTE: "oldcedar", "memory/b.md": "retainedfir"}, vector=vector)
    store.reindex(workspace)
    before = store.read_published_index()
    cache = cache_rows(store) if vector else []
    path = workspace.root / NOTE
    original = "freshmaple \ufffd\r\n".encode()
    path.write_bytes(original)
    os.utime(path, ns=(STAMP + 5_000_000_000,) * 2)
    final = {"timestamp": original, "replacement-byte": b"freshmaple \xff\r\n",
             "different": b"differentelm", "missing": None}[save]
    prepare = store._prepare_source_chunks
    saved = False

    def save_after_preparation(entry, *args):
        nonlocal saved
        chunks = prepare(entry, *args)
        if entry.path == NOTE and not saved:
            saved = True
            if final is None:
                path.unlink()
            else:
                _replace(path, final)
        return chunks

    monkeypatch.setattr(store, "_prepare_source_chunks", save_after_preparation)

    def publish():
        if refresh == "selected":
            return store.reindex_sources(workspace, sources={"memory"}, paths={NOTE})
        return store.reindex(workspace, force=refresh == "full")

    if save in {"different", "missing"}:
        with pytest.raises(MemoryIndexSourceChangedError, match="Memory source changed"):
            publish()
        assert saved and store.read_published_index() == before
        if vector:
            assert cache_rows(store) == cache
        publish()
        reopened = SQLiteMemoryStore(store.config, provider)
        assert not reopened.search_memory_keywords("freshmaple")
        assert not reopened.search_memory_keywords("oldcedar")
        assert bool(reopened.search_memory_keywords("differentelm")) == (save == "different")
        assert reopened.search_memory_keywords("retainedfir")
        return

    publish()
    assert saved and path.read_bytes() == final
    reopened = SQLiteMemoryStore(store.config, provider)
    index = reopened.read_published_index()
    row = next(row for row in index["sources"] if row["path"] == NOTE)
    assert row["hash"] == hashlib.sha256(original).hexdigest()
    assert (row["mtime"], row["size"]) == (STAMP / 1_000_000, len(final))
    hits = [chunk for chunk in index["chunks"] if chunk["path"] == NOTE]
    assert len(hits) == 1 and hits[0]["provenance"]["observedAt"] == STAMP // 1_000_000
    assert reopened.search_memory_keywords("freshmaple") and not reopened.search_memory_keywords("oldcedar")
    assert reopened.search_memory_keywords("retainedfir")
    if vector:
        assert sum("freshmaple" in text for call in provider.calls for text in call) == 1


@pytest.mark.parametrize("vector", [False, True])
@pytest.mark.parametrize("refresh", ["full", "selected"])
def test_failed_publication_rolls_back_a_verified_same_content_save(tmp_path, monkeypatch, vector, refresh):
    store, workspace, provider = create_store(tmp_path, {NOTE: "oldcedar", "memory/b.md": "retainedfir"}, vector=vector)
    store.reindex(workspace)
    before = store.read_published_index()
    path = workspace.root / NOTE
    path.write_bytes("newmaple \ufffd".encode())
    os.utime(path, ns=(STAMP + 5_000_000_000,) * 2)
    prepare = store._prepare_source_chunks

    def replace_after_read(entry, *args):
        chunks = prepare(entry, *args)
        if entry.path == NOTE:
            _replace(path, b"newmaple \xff")
        return chunks

    def interrupt(db, *, changes, error):
        assert error is None and changes
        assert db.execute("SELECT count(*) FROM chunks WHERE text LIKE '%newmaple%'").fetchone() == (1,)
        raise RuntimeError("interrupted SQLite publication")

    def refresh_index():
        if refresh == "selected":
            store.reindex_sources(workspace, sources={"memory"}, paths={NOTE})
        else:
            store.reindex(workspace, force=True)

    with monkeypatch.context() as patch:
        patch.setattr(store, "_prepare_source_chunks", replace_after_read)
        patch.setattr(store, "_on_index_publication_write", interrupt)
        with pytest.raises(RuntimeError, match="interrupted SQLite publication"):
            refresh_index()

    reopened = SQLiteMemoryStore(store.config, provider)
    assert reopened.read_published_index() == before
    assert reopened.search_memory_keywords("oldcedar") and not reopened.search_memory_keywords("newmaple")
    assert path.read_bytes() == b"newmaple \xff"
    refresh_index()
    assert reopened.search_memory_keywords("newmaple") and reopened.search_memory_keywords("retainedfir")
    assert not reopened.search_memory_keywords("oldcedar")
    assert next(row for row in reopened.read_published_index()["sources"] if row["path"] == NOTE)["size"] == 10
    if vector:
        assert sum("newmaple" in text for call in provider.calls for text in call) == 1


@pytest.mark.parametrize("replacement", ["directory", "fifo", "symlink"])
def test_non_regular_replacement_before_open_is_skipped_and_any_descriptor_is_closed(
    tmp_path, monkeypatch, replacement,
):
    path = tmp_path / "MEMORY.md"
    path.write_bytes(b"original")
    independent = tmp_path / "independent"
    independent.write_bytes(b"retained")
    original = os.open
    descriptors = []

    def change_type(name, flags):
        assert name == path and flags & os.O_NONBLOCK
        path.unlink()
        if replacement == "directory":
            path.mkdir()
        elif replacement == "fifo":
            os.mkfifo(path)
        else:
            path.symlink_to(independent)
        descriptor = original(name, flags)
        descriptors.append(descriptor)
        return descriptor

    monkeypatch.setattr(os, "open", change_type)
    try:
        assert read_index_source(MemoryFile("MEMORY.md", path)) is None
        assert independent.read_bytes() == b"retained"
    finally:
        for descriptor in descriptors:
            try:
                os.fstat(descriptor)
            except OSError as error:
                assert error.errno == errno.EBADF
            else:
                os.close(descriptor)
                pytest.fail("A rejected source descriptor remained open")
