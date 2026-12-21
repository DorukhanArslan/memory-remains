"""A generated recall key cannot choose which other row or phase signal repair removes."""
from __future__ import annotations

import json

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import audit_short_term_promotion_artifacts, repair_short_term_promotion_artifacts
from memory_remains.consolidation import dreaming_repair
from memory_remains.consolidation.store import (
    phase_signal_store_path, read_canonical_recall_store, recall_store_path,
)
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY as IDENTITY

NOW = 1775210460000
STAMP = "2026-04-03T10:01:00.000Z"


def _seed(root, *, explicit_first, claim, explicit_live=True, fallback_live=True, unrelated=False):
    recall = recall_store_path(root)
    phase = phase_signal_store_path(root)
    recall.parent.mkdir(exist_ok=True, parents=True)
    derived = "memory:memory/2026-04-02.md:1:1" + (":claim" if claim else "")

    def row(key, day, fact, live):
        path = f"memory/2026-04-{day:02}.md"
        if live:
            (root / path).write_text(fact, encoding="utf-8")
        return {
            "key": key, "source": "memory", "snippet": fact, "path": path,
            "recallCount": 3, "startLine": 1, "endLine": 1, "lastRecalledAt": STAMP,
            "custom": {"owner": day}, "queryHashes": [f"query-{day}"],
        }

    named = row(derived, 1, "Carry a paper map.", explicit_live)
    fallback = row("previous", 2, "Choose the north trail.", fallback_live)
    fallback["path"] = fallback["path"].replace("/", "\\")
    if claim:
        fallback["claimHash"] = " claim "
    pair = [(derived, named), ("", fallback)]
    entries = dict(pair if explicit_first else reversed(pair))
    if unrelated:
        entries["dangling"] = row("dangling", 3, "Deleted file.", False)
    payload = {"version": 1, "updatedAt": STAMP, "entries": entries}
    recall.write_text(json.dumps(payload), encoding="utf-8")
    signals = {
        "alias": {"key": derived, "lightHits": 4, "lastRemConsideredAt": STAMP},
        derived: {"key": "neighbor", "remHits": 2},
    }
    if unrelated:
        signals["dangling"] = {"remHits": 1}
    phase.write_text(json.dumps({"version": 1, "entries": signals}), encoding="utf-8")
    return derived, entries, signals


@pytest.mark.parametrize("explicit_first", [True, False])
@pytest.mark.parametrize("claim", [True, False])
@pytest.mark.parametrize("publication", [True, False])
def test_explicit_reference_wins_independently_of_document_order(tmp_path, explicit_first, claim, publication):
    key, before, _ = _seed(tmp_path, explicit_first=explicit_first, claim=claim)
    path = recall_store_path(tmp_path)
    original = path.read_bytes()
    result = read_canonical_recall_store(path, NOW, for_publication=publication)
    assert list(result["entries"]) == [key]
    assert result["entries"][key]["snippet"] == before[key]["snippet"]
    assert result["entries"][key]["queryHashes"] == before[key]["queryHashes"]
    assert path.read_bytes() == original


@pytest.mark.parametrize("explicit_first", [True, False])
@pytest.mark.parametrize("claim", [True, False])
@pytest.mark.parametrize("explicit_live,fallback_live", [(True, False), (False, True), (True, True), (False, False)])
@pytest.mark.parametrize("unrelated", [True, False])
def test_repair_checks_both_sources_before_deleting_shared_signal(
    tmp_path, explicit_first, claim, explicit_live, fallback_live, unrelated
):
    key, before, signals = _seed(
        tmp_path, explicit_first=explicit_first, claim=claim, explicit_live=explicit_live,
        fallback_live=fallback_live, unrelated=unrelated,
    )
    config = MemoryConfig(tmp_path)
    recall, phase = recall_store_path(tmp_path), phase_signal_store_path(tmp_path)
    initial = recall.read_bytes(), phase.read_bytes()
    expected = {k for k, present in ((key, explicit_live), ("", fallback_live)) if present}
    dangling = len(before) - len(expected)
    audit = audit_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)
    assert audit.invalid_entry_count == 0 and audit.dangling_entry_count == dangling
    assert (recall.read_bytes(), phase.read_bytes()) == initial

    result = repair_short_term_promotion_artifacts(config, NOW, identity=IDENTITY)
    assert result.removed_invalid_entries == 0 and result.removed_dangling_entries == dangling
    remaining = json.loads(recall.read_bytes())["entries"]
    assert set(remaining) == expected
    for slot in expected:
        for field in ("key", "path", "snippet", "queryHashes", "custom"):
            assert remaining[slot][field] == before[slot][field]
        assert remaining[slot]["recallDays"] == ["2026-04-03"]
    expected_signals = {key: signals[key]}
    if expected:
        expected_signals["alias"] = signals["alias"]
    assert json.loads(phase.read_bytes())["entries"] == expected_signals
    if expected and not unrelated:
        assert phase.read_bytes() == initial[1]

    current = read_canonical_recall_store(recall, NOW)["entries"]
    assert set(current) == ({key} if expected else set())
    if expected:
        assert current[key]["snippet"] == before[key if explicit_live else ""]["snippet"]
    snapshot = recall.read_bytes(), phase.read_bytes()
    retry = repair_short_term_promotion_artifacts(config, NOW + 1, identity=IDENTITY)
    assert not retry.changed
    assert (recall.read_bytes(), phase.read_bytes()) == snapshot


@pytest.mark.parametrize("explicit_first", [True, False])
def test_failed_repair_preserves_retry_ownership_of_both_inputs(tmp_path, monkeypatch, explicit_first):
    key, before, signals = _seed(
        tmp_path, explicit_first=explicit_first, claim=True, fallback_live=False, unrelated=True
    )
    recall, phase = recall_store_path(tmp_path), phase_signal_store_path(tmp_path)
    original = recall.read_bytes()
    publish = dreaming_repair.write_json_atomic

    def fail(path, *args, **kwargs):
        if path == recall:
            raise OSError("Interrupted repair")
        return publish(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(dreaming_repair, "write_json_atomic", fail)
        with pytest.raises(OSError, match="Interrupted repair"):
            dreaming_repair.repair_workspace_recall(tmp_path, NOW)
    assert recall.read_bytes() == original
    assert json.loads(phase.read_bytes())["entries"] == signals
    dreaming_repair.repair_workspace_recall(tmp_path, NOW + 1)
    assert json.loads(recall.read_bytes())["entries"][key]["snippet"] == before[key]["snippet"]
    saved = json.loads(phase.read_bytes())["entries"]
    assert saved == {key: signals[key], "alias": signals["alias"]}


@pytest.mark.parametrize("bad", ["explicit", "fallback"])
def test_invalid_neighbors_do_not_displace_a_valid_row(tmp_path, bad):
    key, rows, _ = _seed(tmp_path, explicit_first=True, claim=False)
    recall = recall_store_path(tmp_path)
    rows[key if bad == "explicit" else ""]["startLine"] = "invalid"
    recall.write_text(json.dumps({"entries": rows}), encoding="utf-8")
    result = dreaming_repair.repair_workspace_recall(tmp_path, NOW)
    assert result.removed_invalid_entries == 1
    kept = read_canonical_recall_store(recall, NOW)["entries"]
    assert kept[key]["snippet"] == rows["" if bad == "explicit" else key]["snippet"]


@pytest.mark.parametrize("named_count", [511, 512])
@pytest.mark.parametrize("explicit_first", [True, False])
def test_a_hidden_duplicate_never_evicts_a_ranked_owner_at_the_store_limit(
    tmp_path, named_count, explicit_first
):
    key, rows, original_signals = _seed(tmp_path, explicit_first=explicit_first, claim=False)
    recall = recall_store_path(tmp_path)
    for index in range(1, named_count):
        name = f"neighbor-{index}"
        rows[name] = {**rows[key], "key": name, "custom": {"number": index}}
    rows[""]["recallCount"] = 500
    recall.write_text(json.dumps({"entries": rows, "annotation": "keep"}), encoding="utf-8")
    canonical = read_canonical_recall_store(recall, NOW)["entries"]
    result = dreaming_repair.repair_workspace_recall(tmp_path, NOW)
    assert result.removed_overflow_entries == int(named_count == 512)
    assert result.removed_invalid_entries == result.removed_dangling_entries == 0
    saved = json.loads(recall.read_bytes())
    assert saved["annotation"] == "keep" and len(saved["entries"]) == 512
    assert set(saved["entries"]) - {""} == set(canonical)
    for name in canonical:
        assert saved["entries"][name]["custom"] == rows[name]["custom"]
    assert saved["entries"][key]["snippet"] == rows[key]["snippet"]
    assert json.loads(phase_signal_store_path(tmp_path).read_bytes())["entries"] == original_signals
    assert not dreaming_repair.repair_workspace_recall(tmp_path, NOW + 1).changed
