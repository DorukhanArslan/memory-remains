"""UP-38. A repair and a concurrent recall must preserve each other's changes."""

from __future__ import annotations

import json
import multiprocessing
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import recall, repair_short_term_promotion_artifacts, store
from memory_remains.consolidation._util import DAY_MS, iso_ms
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY

GONE = "memory/2026-12-01.md"
LIVE = "memory/2026-12-02.md"
NEW = "memory/2026-12-03.md"
EXPIRED = "memory/2026-12-04.md"


def _key(path):
    return f"memory:{path}:1:1"


def _signal(root, now, path):
    count = recall.record_short_term_phase_signals(
        config=MemoryConfig(root), keys=[_key(path)], phase="light", now_ms=now
    )
    assert count == 1


def _publish(root, now, path=NEW):
    hit = {"path": path, "snippet": f"A preference from {path}.", "score": 0.9}
    count = recall.record_short_term_recalls(
        config=MemoryConfig(root), query="preference", results=[hit], now_ms=now
    )
    assert count == 1
    _signal(root, now, path)


def _repair(root, now):
    result = repair_short_term_promotion_artifacts(
        MemoryConfig(root), now, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY
    )
    assert result.removed_dangling_entries == 1


def _first(root, now, action, ready, blocked):
    replace = Path.replace

    def pause_before_publish(source, target):
        if target == store.recall_store_path(root):
            # The writer has prepared its update. A repair has also pruned phase signals.
            assert store.workspace_lock_held(root)
            ready.set()
            assert blocked.wait(15), "The competing process never encountered the lock"
        return replace(source, target)

    with patch.object(Path, "replace", pause_before_publish):
        action(root, now)


def _second(root, now, action, ready, blocked):
    acquire = store._acquire_workspace_lock

    @contextmanager
    def observe_acquisition(*args, **kwargs):
        with acquire(*args, **kwargs) as lock:
            if not lock.acquired:
                assert lock.path == store.promotion_lock_path(root)
                blocked.set()
            yield lock

    assert ready.wait(15), "The first process never reached publication"
    with patch.object(store, "_acquire_workspace_lock", observe_acquisition):
        action(root, now)


def _on_disk(root):
    paths = store.recall_store_path(root), store.phase_signal_store_path(root)
    return tuple(json.loads(path.read_bytes())["entries"] for path in paths)


def _verify_reopened(root, now):
    # A filtered SDK read alone could hide an expired signal left on disk.
    entries, signals = _on_disk(root)
    expected = {_key(LIVE), _key(NEW)}
    assert set(entries) == expected, f"Recall keys on disk were {sorted(entries)}"
    assert set(signals) == expected, f"Phase signal keys on disk were {sorted(signals)}"
    assert set(store.read_recall_store(store.recall_store_path(root), now)["entries"]) == expected
    assert (
        set(store.read_phase_signal_store(store.phase_signal_store_path(root), now)["entries"])
        == expected
    )
    for path, recorded in ((LIVE, now - 30 * DAY_MS), (NEW, now)):
        entry = entries[_key(path)]
        signal = signals[_key(path)]
        assert entry["path"] == path and entry["snippet"] == f"A preference from {path}."
        assert entry["recallCount"] == signal["lightHits"] == 1
        assert entry["lastRecalledAt"] == signal["lastLightAt"] == iso_ms(recorded)
    retry = repair_short_term_promotion_artifacts(
        MemoryConfig(root), now, identity=OPENCLAW_COMPAT_RUNTIME_IDENTITY
    )
    assert not retry.changed
    assert _on_disk(root) == (entries, signals)


def _run_processes(*workers):
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(25)
            assert worker.exitcode == 0, worker
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join()


@pytest.mark.parametrize(
    ("first", "second"),
    [(_repair, _publish), (_publish, _repair)],
    ids=["cleanup-first", "writer-first"],
)
def test_recall_cleanup_and_publication_survive_restart(tmp_path, first, second):
    now = time.time_ns() // 1_000_000
    (tmp_path / "memory").mkdir()
    for path in (GONE, LIVE, NEW):
        (tmp_path / path).write_text(f"A preference from {path}.\n", encoding="utf-8")

    # Both signals are live at setup. Only EXPIRED crosses the 30-day cutoff at now.
    _signal(tmp_path, now - 30 * DAY_MS - 1, EXPIRED)
    _publish(tmp_path, now - 30 * DAY_MS, LIVE)
    # GONE has a fresh signal, so only the missing source can trigger its removal.
    _publish(tmp_path, now - 1, GONE)
    (tmp_path / GONE).unlink()
    entries, signals = _on_disk(tmp_path)
    assert set(entries) == {_key(GONE), _key(LIVE)}
    assert set(signals) == set(entries) | {_key(EXPIRED)}

    ctx = multiprocessing.get_context("spawn")
    ready, blocked = ctx.Event(), ctx.Event()
    _run_processes(
        ctx.Process(target=_first, args=(tmp_path, now, first, ready, blocked)),
        ctx.Process(target=_second, args=(tmp_path, now, second, ready, blocked)),
    )
    assert ready.is_set() and blocked.is_set()
    _run_processes(ctx.Process(target=_verify_reopened, args=(tmp_path, now)))
