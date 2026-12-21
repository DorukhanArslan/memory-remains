"""Charge the reported output usage of a saved Responses window exactly once."""

from copy import deepcopy
import json

import pytest

from memory_remains import compaction_replay as cr
from memory_remains import preemptive_compaction as pc


MODEL = cr.ReplayModel("openai", "openai-responses", "gpt-x", "https://api.openai.com/v1")
IDENTITY = cr.ReplayIdentity()
INVALID = [None, False, True, "3", -1, 1.5, 2**53, float("inf"), float("nan"), [], {}]


def _owner(boundary="retained-users", size=3, **options):
    item = {"type": "compaction", "encrypted_content": "opaque" * size}
    user = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "keep"}]}
    owner = {"role": "assistant", "content": [], "usage": {}}
    cr.capture_openai_responses_compaction(
        owner, item, boundary, MODEL, compacted_output=[user, item], **options
    )
    return owner


def _pressure(owner, text=len):
    estimator = cr.ReplayPressureEstimator(text=text, image=lambda: 2000, json=lambda _: 1)
    return cr.resolve_compaction_replay_pressure([owner], MODEL, IDENTITY, estimator)


def test_reloaded_window_uses_persisted_usage_for_the_compaction_item():
    # Same size and estimators as the pinned provider-compaction-replay regression.
    owner = _owner(size=100_000)
    owner["providerReplay"]["compactedWindow"]["outputTokens"] = 123
    restored = json.loads(json.dumps(owner))
    assert _pressure(restored)["prefixTokens"] == 130
    assert restored == owner


@pytest.mark.parametrize("boundary", ["retained-users", 0])
@pytest.mark.parametrize("value", [0, 3, 42.0, 2**53 - 1])
def test_reported_usage_skips_only_the_opaque_item_text(boundary, value):
    owner = _owner(boundary)
    owner["providerReplay"]["compactedWindow"]["outputTokens"] = value
    seen = []
    result = _pressure(owner, lambda s: seen.append(s) or len(s))
    assert result["prefixTokens"] == value + 7
    assert seen == ["keep"]
    assert "measuredTokens" not in result
    assert cr.resolve_compaction_source([owner], MODEL, IDENTITY)["outputTokens"] == value


@pytest.mark.parametrize("value", [0, 123, 3.0])
def test_capture_persists_reported_usage_without_changing_the_wire_items(value):
    fresh = _owner(output_tokens=value)
    stored = json.loads(json.dumps(fresh))
    replay = stored["providerReplay"]
    assert replay["compactedWindow"]["outputTokens"] == value
    original = _owner()["providerReplay"]
    assert replay["compactedWindow"]["output"] == original["compactedWindow"]["output"]
    assert _pressure(stored)["prefixTokens"] == value + 7


@pytest.mark.parametrize("value", INVALID)
def test_invalid_saved_usage_requires_refresh_instead_of_guessing(value):
    owner = _owner()
    replay = owner["providerReplay"]
    replay["compactedWindow"]["outputTokens"] = value
    assert cr.read_openai_responses_compaction_window(replay, MODEL) is None
    with pytest.raises(cr.CompactionReplayRefreshRequiredError):
        _pressure(owner)


@pytest.mark.parametrize("value", INVALID)
def test_invalid_capture_preserves_the_previous_checkpoint(value):
    owner = _owner()
    previous = deepcopy(owner)
    item = {"type": "compaction", "encrypted_content": "new"}
    with pytest.raises(cr.ResponsesCompactionCaptureError):
        cr.capture_openai_responses_compaction(
            owner, item, "retained-users", MODEL, compacted_output=[item], output_tokens=value
        )
    assert owner == previous


def test_legacy_window_still_accounts_for_the_opaque_text():
    owner = _owner()
    assert "outputTokens" not in owner["providerReplay"]["compactedWindow"]
    assert _pressure(owner)["prefixTokens"] == len("opaque" * 3) + 7


def test_usage_does_not_apply_to_prefix_checkpoints():
    owner = {"role": "assistant", "content": [], "usage": {}}
    item = {"type": "compaction", "encrypted_content": "prefix"}
    cr.capture_openai_responses_compaction(owner, item, 0, MODEL, output_tokens=100)
    assert "compactedWindow" not in owner["providerReplay"]
    assert _pressure(owner)["prefixTokens"] == len("prefix")


def test_preflight_estimate_tracks_usage_and_ignores_opaque_size_after_reopen():
    def estimate(size, usage):
        owner = _owner(size=size)
        owner["providerReplay"]["compactedWindow"]["outputTokens"] = usage
        return pc.estimate_llm_boundary_token_pressure(
            messages=json.loads(json.dumps([owner])),
            prompt="next",
            replay=pc.CompactionReplayPressureContext(MODEL),
        )

    # The preflight adds its normal 20 percent margin to the local estimate.
    assert estimate(1000, 100) == estimate(5, 100) == estimate(5, 0) + 120


def test_measured_context_still_replaces_the_estimated_window():
    owner = _owner()
    window = owner["providerReplay"]["compactedWindow"]
    window["outputTokens"] = 123
    wire = json.loads(window["output"])
    context = cr.build_provider_replay_context(MODEL)
    counts = {"promptTokens": 80, "totalTokens": 90}
    usage = {
        **{k: v for k, v in context.items() if v is not None},
        **counts,
        "projection": "transport",
        "prefixLength": len(wire),
        "prefixHash": cr.responses_context_fingerprint(wire),
    }
    later = {
        "role": "assistant", "content": [], "model": MODEL.id, "provider": MODEL.provider,
        "api": MODEL.api, "usage": {"contextUsage": {"state": "available", **counts}},
        "openclawResponsesInputReplay": {"contextUsage": usage},
    }
    estimate = cr.ReplayPressureEstimator(text=len, image=lambda: 2000, json=lambda _: 1)
    suffix = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "tail"}]}
    result = cr.resolve_compaction_replay_pressure(
        [owner, later], MODEL, IDENTITY, estimate, projector=lambda *_: [*wire, suffix]
    )
    assert result == {"messages": [], "measuredTokens": 90, "prefixTokens": 96}


def test_reported_usage_counts_toward_the_storage_limit(monkeypatch):
    replay = _owner()["providerReplay"]
    size = len(cr.js_json_stringify(replay).encode())
    monkeypatch.setattr(cr, "_COMPACTION_WINDOW_MAX_BYTES", size)
    assert cr.read_openai_responses_compaction_window(replay, MODEL)
    replay["compactedWindow"]["outputTokens"] = 0
    assert cr.read_openai_responses_compaction_window(replay, MODEL) is None


@pytest.mark.parametrize("value", [v for v in INVALID if v is not None])
def test_direct_estimate_rejects_invalid_output_usage(value):
    item = {"type": "compaction", "encrypted_content": "opaque"}
    with pytest.raises(ValueError, match="non-negative safe integer"):
        cr.estimate_responses_input([item], cr.default_replay_pressure_estimator(), compaction_output_tokens=value)
