"""Archive cleanup and recall publication share the workspace lock."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event, get_ident

from memory_remains import MemoryConfig
from memory_remains.consolidation import recall, repair_dreaming_artifacts, store


def test_archive_holds_workspace_lock_through_cleanup(tmp_path, monkeypatch):
    config, now = MemoryConfig(tmp_path), 1_800_000_000_000
    corpus = "memory/.dreams/session-corpus/2026-12-11.txt"
    daily = "memory/2026-12-12.md"
    stores = store.recall_store_path(tmp_path), store.phase_signal_store_path(tmp_path)

    def keys():
        return [set(json.loads(path.read_bytes())["entries"]) for path in stores]

    def publish(path):
        hit = {"path": path, "snippet": "A durable preference.", "score": 0.9}
        recall.record_short_term_recalls(config=config, query="note", results=[hit], now_ms=now)
        recall.record_short_term_phase_signals(
            config=config, keys=[f"memory:{path}:1:1"], phase="light", now_ms=now
        )

    (tmp_path / corpus).parent.mkdir(parents=True)
    for source in (corpus, daily):
        (tmp_path / source).write_text("A durable preference.", encoding="utf-8")
    publish(corpus)
    assert keys() == [{f"memory:{corpus}:1:1"}] * 2
    owner, blocked = get_ident(), Event()
    acquire, rename = store._acquire_workspace_lock, Path.rename
    releases, writers = [], []

    @contextmanager
    def observe_acquisition(*args, **kwargs):
        with acquire(*args, **kwargs) as lock:
            if not lock.acquired:
                blocked.set()
            yield lock
            if lock.acquired and get_ident() == owner:
                releases.append(keys())  # The competing writer still cannot enter.

    def move(source, destination):
        result = rename(source, destination)
        if source == (tmp_path / corpus).parent:
            assert store.workspace_lock_held(tmp_path)
            writers.append(pool.submit(publish, daily))
            assert blocked.wait(5), "The recall writer never encountered the archive lock"
        return result

    monkeypatch.setattr(store, "_acquire_workspace_lock", observe_acquisition)
    monkeypatch.setattr(Path, "rename", move)
    with ThreadPoolExecutor(max_workers=1) as pool:
        report = repair_dreaming_artifacts(tmp_path, now_ms=now)
        assert report["archivedSessionCorpus"] and not report["warnings"]
        writers[0].result(timeout=5)
    assert releases[0] == [set(), set()]
    assert keys() == [{f"memory:{daily}:1:1"}] * 2
