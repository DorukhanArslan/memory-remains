"""Phase writers must respect the actual stored signals, including fields outside their read view."""

from decimal import Decimal
import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.atomic_publication import MemoryWriteConflictError
from memory_remains.consolidation import forget
from memory_remains.consolidation.light_phase import LightDreamingOptions, prepare_light_phase
from memory_remains.consolidation.origins import MemoryEntryOrigin, MemoryEntryOriginLedger
from memory_remains.consolidation.recall import record_short_term_phase_signals
from memory_remains.consolidation.rem_phase import RemDreamingOptions, _is_pending, prepare_rem_phase
from memory_remains.consolidation.store import (
    phase_signal_store_path,
    read_canonical_phase_signal_store,
    recall_store_path,
)

NOW = 1775210460000
STAMP = "2026-04-03T10:01:00.000Z"
OLD = "2026-01-01T10:01:00.000Z"
NOTE = "memory/2026-04-03.md"


def _write(path, entries):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = {"version": 1, "updatedAt": OLD, "entries": entries, "annotation": {"saved": ["yes", 2]}}
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def _row(key, timestamp=STAMP):
    return {"key": key, "lightHits": 2, "remHits": 0, "lastLightAt": timestamp,
            "lastRemConsideredAt": timestamp, "custom": {"keep": [True, "prior"]}}


@pytest.fixture
def workspace(tmp_path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "agent.sqlite")
    ledger.record("main", [MemoryEntryOrigin("target", "main", "sid", None, "owner", 1)])
    _write(recall_store_path(tmp_path), {
        key: {"key": key, "path": NOTE, "source": "memory", "startLine": i, "endLine": i,
              "snippet": text, "recallCount": 3, "totalScore": 2.8, "maxScore": .99, "recallDays": ["2026-04-03"],
              "lastRecalledAt": STAMP, "promotedAt": STAMP if key == "other" else None}
        for i, (key, text) in enumerate([("target", "Tea is best served warm."), ("other", "Lake hiking route.")], 1)
    })
    (tmp_path / NOTE).write_text("Tea is best served warm.\nLake hiking route.\n", encoding="utf-8")
    return MemoryConfig(tmp_path), ledger, phase_signal_store_path(tmp_path)


def _run(workspace, operation, on_event=None, dry_run=False):
    config, ledger, _ = workspace
    if operation == "forget":
        return forget.forget_memory_entries(
            config=config, origins=ledger, agent_id="main", session_ids=["sid"], now_ms=NOW, dry_run=dry_run
        )
    if operation in ("record", "record-rem"):
        phase = "light" if operation == "record" else "rem"
        return record_short_term_phase_signals(config=config, keys=["target"], phase=phase, now_ms=NOW)
    kwargs = dict(config=config, now_ms=NOW, timezone="UTC", limit=2, lookback_days=10, on_event=on_event)
    if operation == "light":
        return prepare_light_phase(**kwargs, options=LightDreamingOptions())
    return prepare_rem_phase(**kwargs, options=RemDreamingOptions())


DAMAGE = {
    "utf8": b'{"entries":{"other":{"lightHits":2}},"saved":"\xff"}',
    "truncated": b'{"entries":{"other":{"lightHits":2}}',
    "array": b'{"entries":["other"]}',
    "missing": b'{"other": {"lightHits":2}}',
    "row": b'{"entries":{"other": 7}}',
    "duplicate": b'{"entries":{"other":{"lightHits":5},"other":{"lightHits":2}}}',
    "nonfinite": b'{"entries":{"other":{"lightHits":2}},"saved":NaN}',
    "overflow": b'{"entries":{"other":{"lightHits":2}},"saved":1e400}',
}


@pytest.mark.parametrize("operation", ["light", "rem", "record", "forget"])
@pytest.mark.parametrize("damage", DAMAGE)
def test_unreadable_signal_store_is_never_authority_for_an_update(workspace, operation, damage):
    config, ledger, path = workspace
    before = recall_store_path(config.workspace_dir).read_bytes()
    path.write_bytes(DAMAGE[damage])
    events = []
    with pytest.raises(ValueError):
        _run(workspace, operation, events.append)
    assert not events and not (path.parent.parent / "dreaming").exists()
    assert path.read_bytes() == DAMAGE[damage]
    assert recall_store_path(config.workspace_dir).read_bytes() == before
    assert not ledger.list_session_tombstones("main")

    _write(path, {"target": _row("target", OLD), "other": _row("other")})
    _run(workspace, operation)
    rows = read_canonical_phase_signal_store(path, NOW)["entries"]
    assert "other" in rows
    assert ("target" in rows) == (operation != "forget")


@pytest.mark.parametrize("operation", ["light", "rem"])
@pytest.mark.parametrize("damage", DAMAGE)
def test_phase_revalidates_after_the_host_callback_and_recovers(workspace, operation, damage):
    _, _, path = workspace
    _write(path, {"other": _row("other")})
    before = path.read_bytes()
    events = []

    def replace(event):
        events.append(event["phase"])
        path.write_bytes(DAMAGE[damage])

    with pytest.raises(ValueError):
        _run(workspace, operation, replace)
    assert events == [operation] and path.read_bytes() == DAMAGE[damage]
    path.write_bytes(before)
    _run(workspace, operation)
    rows = read_canonical_phase_signal_store(path, NOW)["entries"]
    assert rows["target"][operation + "Hits"] == 1
    assert rows["other"]["lightHits"] == 2


@pytest.mark.parametrize("old", [True, False])
@pytest.mark.parametrize("alias", [True, False])
@pytest.mark.parametrize("only_lineage", [True, False])
def test_forget_prunes_only_target_signal_aliases_without_age_eviction(workspace, old, alias, only_lineage):
    config, ledger, path = workspace
    if only_lineage:
        recall_store_path(config.workspace_dir).unlink()
    else:
        ledger.delete("main", ["target"])
        _write(recall_store_path(config.workspace_dir), {
            "target": {"key": "target", "path": "sessions/main/sid.jsonl", "snippet": "Test session"}
        })
    retained = {
        "target" if alias else "other": _row("other"),
        "aged": _row("aged", OLD),
        "metadata": {"sourceAnnotation": {"opaque": 1}},
    }
    targets = {"source" if alias else "target": _row(" target ", OLD if old else STAMP)}
    if alias:
        targets["additional"] = _row("target", OLD if old else STAMP)
    original = _write(path, {**retained, **targets})
    before = path.read_bytes()
    _run(workspace, "forget", dry_run=True)
    assert path.read_bytes() == before
    _run(workspace, "forget")
    assert json.loads(path.read_bytes()) == {**original, "entries": retained, "updatedAt": STAMP}
    ranked = read_canonical_phase_signal_store(path, NOW)["entries"]
    assert set(ranked) == {"other", "aged"} and not _is_pending(ranked["other"])
    after = path.stat(), path.read_bytes()
    _run(workspace, "forget")
    assert (path.stat(), path.read_bytes()) == after


@pytest.mark.parametrize("operation", ["light", "rem", "record"])
@pytest.mark.parametrize("alias", [False, True])
def test_active_writers_keep_unrelated_fields_and_observation_state(workspace, operation, alias):
    _, _, path = workspace
    selected, unrelated = ("other", "target") if alias else ("target", "other")
    target = _row("target", "2026-04-02T10:01:00.000Z")
    other = _row("other")
    original = _write(path, {selected: target, unrelated: other})
    _run(workspace, operation)
    current = json.loads(path.read_bytes())
    assert current["annotation"] == original["annotation"]
    assert current["entries"][unrelated] == other
    row = current["entries"][selected]
    assert row["custom"] == target["custom"]
    assert row["lastRemConsideredAt"] == target["lastRemConsideredAt"]
    assert row["lightHits"] == (2 if operation == "rem" else 3)
    assert row["remHits"] == int(operation == "rem")
    assert not _is_pending(read_canonical_phase_signal_store(path, NOW)["entries"]["other"])


@pytest.mark.parametrize("operation", ["light", "rem"])
def test_successful_callback_updates_are_merged_at_publication(workspace, operation):
    _, _, path = workspace
    _write(path, {"other": _row("other")})

    def publish(_):
        _write(path, {"other": _row("other"), "target": {**_row("target"), "lightHits": 41, "remHits": 25}})

    _run(workspace, operation, publish)
    rows = json.loads(path.read_bytes())["entries"]
    assert rows["other"] == _row("other")
    assert rows["target"]["custom"] == _row("target")["custom"]
    assert rows["target"]["lightHits"] == 41 + (operation == "light")
    assert rows["target"]["remHits"] == 25 + (operation == "rem")


def test_forget_conflict_leaves_replay_evidence_and_preserves_later_writer(workspace, monkeypatch):
    config, ledger, path = workspace
    _write(path, {"target": _row("target")})
    recall = recall_store_path(config.workspace_dir).read_bytes()
    previous = forget.purge_memory_index
    changed = []

    def publish(*args, **kwargs):
        previous(*args, **kwargs)
        _write(path, {"later": _row("later"), "target": _row("target")})
        changed.append(path.read_bytes())

    with monkeypatch.context() as patch:
        patch.setattr(forget, "purge_memory_index", publish)
        with pytest.raises(MemoryWriteConflictError):
            _run(workspace, "forget")
    assert changed == [path.read_bytes()]
    assert recall_store_path(config.workspace_dir).read_bytes() == recall
    assert ledger.list("main") and ledger.list_session_tombstones("main")
    _run(workspace, "forget")
    assert json.loads(path.read_bytes())["entries"] == {"later": _row("later")}
    assert not ledger.list("main")


@pytest.mark.parametrize("operation", ["light", "rem", "record"])
def test_new_observation_cannot_overwrite_an_alias_in_its_physical_slot(workspace, operation):
    _, _, path = workspace
    other = _row("other")
    _write(path, {"target": other})
    _run(workspace, operation)
    assert json.loads(path.read_bytes())["entries"]["target"] == other
    ranked = read_canonical_phase_signal_store(path, NOW)["entries"]
    assert ranked["target"]["remHits" if operation == "rem" else "lightHits"] == 1
    assert ranked["other"]["lightHits"] == 2 and not _is_pending(ranked["other"])


def test_standalone_age_policy_keeps_a_recent_rem_consideration(workspace):
    config, _, path = workspace
    recent = {**_row("other", OLD), "lastRemConsideredAt": STAMP}
    _write(path, {"other": recent, "expired": _row("expired", OLD)})
    assert record_short_term_phase_signals(
        config=config, keys=["target", "target", ""], phase="light", now_ms=NOW
    ) == 2
    saved = json.loads(path.read_bytes())["entries"]
    assert saved["other"] == recent and "expired" not in saved
    assert saved["target"]["lightHits"] == 2 and saved["target"]["lastRemAt"] is None


@pytest.mark.parametrize("operation", ["light", "rem"])
def test_managed_update_preserves_the_ranked_alias_and_its_counter_limit(workspace, operation):
    _, _, path = workspace
    first = {**_row("target", OLD), "lightHits": 6, "remHits": 3}
    winner = {**_row("target", OLD), "lightHits": 9999, "remHits": 9999}
    _write(path, {"alias": winner, "1": first, "other": _row("other"), "orphan": _row("orphan")})
    _run(workspace, operation)
    saved = json.loads(path.read_bytes())["entries"]
    assert saved["1"] == first and "orphan" not in saved
    assert saved["alias"]["custom"] == winner["custom"]
    ranked = read_canonical_phase_signal_store(path, NOW)["entries"]
    assert ranked["target"]["lightHits"] == ranked["target"]["remHits"] == 9999
    assert ranked["target"]["lastLightAt" if operation == "light" else "lastRemAt"] == STAMP


def test_managed_rem_records_consideration_without_recounting_a_promoted_row(workspace):
    _, _, path = workspace
    consumed = {**_row("other"), "lastRemConsideredAt": OLD}
    _write(path, {"other": consumed})
    _run(workspace, "rem")
    saved = json.loads(path.read_bytes())["entries"]
    assert saved["other"] == {**consumed, "lastRemConsideredAt": STAMP}
    assert not _is_pending(read_canonical_phase_signal_store(path, NOW)["entries"]["other"])


@pytest.mark.parametrize("operation", ["light", "rem", "record"])
def test_changed_signal_bytes_abort_the_pending_replace_and_are_reloaded_on_retry(
    workspace, operation, monkeypatch
):
    from memory_remains.consolidation import _util

    _, _, path = workspace
    _write(path, {"other": _row("other")})
    publish = _util.commit_memory_content
    later = []

    def compete(target, **kwargs):
        if target == path:
            _write(path, {"other": _row("other"), "target": _row("target", "2026-04-02T10:01:00.000Z")})
            later.append(path.read_bytes())
        return publish(target, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(_util, "commit_memory_content", compete)
        with pytest.raises(MemoryWriteConflictError):
            _run(workspace, operation)
    assert later == [path.read_bytes()]
    _run(workspace, operation)
    rows = json.loads(path.read_bytes())["entries"]
    assert rows["other"] == _row("other")
    assert rows["target"]["lightHits"] == (2 if operation == "rem" else 3)
    assert rows["target"]["remHits"] == int(operation == "rem")


@pytest.mark.parametrize("operation", ["light", "rem", "record", "record-rem", "forget"])
@pytest.mark.parametrize("token, accepted", [
    ("1e-415", False), ("0.12345678901234567891", False), ("9007199254740993.0", False),
    ("-0", False), ("1e-9999999999999999999999999", False),
    ("6.2500", True), ("9007199254740993", True), ("-0.25", True),
])
def test_writers_preserve_numeric_metadata_or_refuse_before_publication(workspace, operation, token, accepted):
    config, ledger, path = workspace
    rows = {"target": _row("target", OLD), "other": {**_row("other"), "custom": "number"}}
    original = json.dumps({"entries": rows, "metadata": ["number"]}).replace('"number"', token).encode()
    path.write_bytes(original)
    if accepted:
        _run(workspace, operation)
        saved = json.loads(path.read_bytes(), parse_float=Decimal, parse_int=Decimal)
        assert saved["metadata"] == [Decimal(token)]
        assert saved["entries"]["other"]["custom"] == Decimal(token)
        return

    recall = recall_store_path(config.workspace_dir).read_bytes()
    events = []
    with pytest.raises(ValueError):
        _run(workspace, operation, events.append)
    assert not events and not (path.parent.parent / "dreaming").exists()
    assert path.read_bytes() == original
    assert recall_store_path(config.workspace_dir).read_bytes() == recall
    assert ledger.list("main") and not ledger.list_session_tombstones("main")
