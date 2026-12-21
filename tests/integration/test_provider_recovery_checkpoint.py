"""A real provider rejection has its own one-shot checkpoint before compaction."""

import asyncio

import pytest

from equivalence.compaction_assembly_inputs import inputs
from equivalence.compaction_assembly_sdk import drive
from memory_remains.compaction_replay import ReplayModel
from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.host import HostSessionRunner, ProviderTurnExecutor, SessionState
from memory_remains.memory_flush import record_memory_flush_failure
from memory_remains.memory_write_provenance import MemoryWriteProvenanceObserver
from memory_remains.session_catalog import MemorySessionCatalog

OVERFLOW = "the prompt has 17,000 tokens, but the configured context size is 16,000 tokens"
LINE = "Remember to check the orchard at sunrise.\n"


@pytest.mark.parametrize("mode", [
    "clean", "provider", "assistant-error", "repeated", "same-cycle", "disabled", "no-executor",
    "current-success", "current-exhaustion", "current-heartbeat", "current-usage", "current-turn", "during-turn",
    "during-success", "during-heartbeat", "during-cycle",
    "replaced-before", "replaced-during", "cancel-before", "cancel-after", "lost-ack", "summary-failure",
])
def test_provider_overflow_checkpoint_before_compaction(tmp_path, mode, monkeypatch):
    async def exercise():
        seed = inputs()["retained"]
        seed["users"][0] += " Historical orchard record." * 510
        await drive({"input": seed}, tmp_path, "seed")
        clock = seed["attemptMs"]
        key, sid = seed["sessionKey"], seed["sessionId"]
        model = ReplayModel("openai", "openai-responses", "gpt-5.4", seed["model"]["baseUrl"])
        db, workspace = tmp_path / "catalog.sqlite", tmp_path / "workspace"
        catalog = MemorySessionCatalog(db, clock_ms=lambda: clock)
        entry = catalog.get_session_entry(key)
        entry.update(totalTokens=1, totalTokensFresh=True, totalTokensVersion=2)
        if mode == "same-cycle":
            entry["memoryFlush"] = {"kind": "succeeded", "compactionCount": entry.get("compactionCount", 0)}
        catalog.upsert_session(key, entry)
        # The assembled request fits locally. Keep several older turns so a
        # smaller provider-side budget can still be recovered by compaction.
        for index in range(6):
            now = clock - 10 + index
            rows = (
                {"role": "user", "content": "Additional orchard notes. " * 100, "timestamp": now},
                {"role": "assistant", "content": [{"type": "text", "text": "Done."}], "timestamp": now,
                 "model": model.id, "provider": model.provider, "api": model.api, "stopReason": "stop",
                 "usage": {"input": 1, "output": 1, "totalTokens": 2, "cacheRead": 0, "cacheWrite": 0}},
            )
            for row in rows:
                catalog.append_message(sid, row, session_key=key, event_id=f"{row['role']}-{index}", now_ms=now)
        runner = HostSessionRunner.open(
            workspace, catalog=catalog, session=SessionState.new(session_key=key, session_id=sid),
            config=MemoryConfig(workspace_dir=workspace, store_path=tmp_path / "index.sqlite",
                                flags=FeatureFlags(vector_search=False)),
            seed_bootstrap=False, flush_config={"softThresholdTokens": 0, "enabled": mode != "disabled"},
            now_ms=lambda: clock,
        )
        events, targets = [], []

        def replace_owner():
            catalog.upsert_session(key, {"sessionId": "replacement", "hostValue": 42})

        def change_current():
            current = catalog.get_session_entry(key)
            cycle = current.get("compactionCount", 0)
            if mode.endswith("-success"):
                current["memoryFlush"] = {"kind": "succeeded", "compactionCount": cycle}
            elif mode.endswith("-exhaustion"):
                for _ in range(3):
                    current = record_memory_flush_failure(current, error="Synthetic failure").entry
            elif mode.endswith("-heartbeat"):
                current["sdkHostLifecycle"]["kind"] = "heartbeat"
            elif mode.endswith("-turn"):
                current["sdkHostLifecycle"]["lastTurnId"] = "other-turn"
            elif mode.endswith("-cycle"):
                current["compactionCount"] = cycle + 1
            else:
                current.update(totalTokens=15_500, totalTokensVersion=2, totalTokensFresh=True)
            catalog.upsert_session(key, current)

        async def stream(request):
            events.append("model")
            assistant = {"role": "assistant", "api": model.api, "provider": model.provider,
                         "model": model.id, "timestamp": clock, "stopReason": "stop",
                         "content": [{"type": "text", "text": "Done."}]}
            if mode.startswith("current-") and events.count("model") == 1:
                change_current()
            if mode == "replaced-before":
                replace_owner()
            if mode != "clean" and (events.count("model") == 1 or mode == "repeated"):
                if mode == "assistant-error":
                    return {**assistant, "stopReason": "error", "errorMessage": OVERFLOW, "content": []}
                raise RuntimeError(OVERFLOW)
            return assistant

        async def summarize(request):
            events.append("summary")
            if mode == "summary-failure":
                raise RuntimeError("Summary service unavailable")
            return "Reviewed prior cases."

        if mode == "lost-ack":
            original = MemoryWriteProvenanceObserver.write

            def interrupted(observer, *, commit, **metadata):
                def append_then_lose_ack():
                    commit()
                    raise OSError("Lost write acknowledgement")

                return original(observer, commit=append_then_lose_ack, **metadata)

            monkeypatch.setattr(MemoryWriteProvenanceObserver, "write", interrupted)

        async def checkpoint(turn):
            events.append("checkpoint")
            targets.append(workspace / turn.flush_request.target)
            assert turn.flush_request.reason == ("token_threshold" if mode == "current-usage" else "recovery")
            if mode.startswith("during-"):
                change_current()
            if mode == "replaced-during":
                replace_owner()
            if mode.startswith("during-") or mode in {"provider", "lost-ack", "cancel-after", "summary-failure"}:
                args = {"path": turn.flush_request.target, "content": LINE}
                turn.record_message({"role": "assistant", "content": [
                    {"type": "toolCall", "name": "write", "id": "save", "arguments": args},
                ]})
                await turn.dispatch_async("save", "write", args)
            if mode.startswith("cancel-"):
                operation.cancel()
                await asyncio.wait_for(turn.cancel_requested.wait(), 5)
            turn.record_message({"role": "assistant", "content": [{"type": "text", "text": "NO_REPLY"}]})

        operation = asyncio.create_task(runner.run_turn(
            "Continue with the orchard. " * 3, request_id="provider-overflow",
            execute=ProviderTurnExecutor(model, 16_000, stream, summarize, keep_recent_tokens=512),
            execute_flush=None if mode == "no-executor" else checkpoint,
        ))
        if mode.startswith("cancel-"):
            with pytest.raises(asyncio.CancelledError):
                await operation
            outcome = runner.last_outcome
            assert outcome.cancelled
        else:
            outcome = await operation
        assert events[0] == "model" and outcome.transcript_committed
        skipped = mode in {
            "clean", "same-cycle", "disabled", "no-executor", "replaced-before",
            "current-success", "current-exhaustion", "current-heartbeat", "current-turn",
        }
        assert events.count("checkpoint") == (0 if skipped else 1)
        if skipped:
            assert not list((workspace / "memory").glob("*.md"))
        else:
            assert events[:2] == ["model", "checkpoint"]
        saved = MemorySessionCatalog(db).get_session_entry(key)
        if mode.endswith("-turn"):
            assert saved["sdkHostLifecycle"]["lastTurnId"] == "other-turn"
            assert outcome.failures and "summary" not in events
            assert not targets or not targets[0].read_bytes()
            if mode == "during-turn":
                pending = saved["sdkHostLifecycle"]["pendingMemoryPublication"]
                assert pending["turnId"] == "provider-overflow"
                await runner.acknowledge_memory_publication(expected_turn_id=pending["turnId"])
                lifecycle = catalog.get_session_entry(key)["sdkHostLifecycle"]
                assert lifecycle["lastTurnId"] == "other-turn"
                assert lifecycle["needsIndex"] == saved["sdkHostLifecycle"]["needsIndex"]
                assert "pendingMemoryPublication" not in lifecycle
                assert "activeMemoryPublicationProcess" not in lifecycle
                assert lifecycle["lastMemoryPublicationAcknowledgment"]["turnId"] == pending["turnId"]
                assert not targets[0].read_bytes()
            return
        if mode.endswith("-heartbeat"):
            assert saved["sdkHostLifecycle"]["kind"] == "heartbeat"
        if mode.startswith("during-"):
            assert outcome.failures and "summary" not in events
            assert targets[0].read_bytes() == b""
            assert saved.get("compactionCount", 0) == int(mode == "during-cycle")
            if mode == "during-success":
                assert saved["memoryFlush"] == {"kind": "succeeded", "compactionCount": 0}
            else:
                assert not saved.get("memoryFlush")
            return
        if mode.startswith("replaced-"):
            assert outcome.failures and "summary" not in events
            assert saved["sessionId"] == "replacement" and saved["hostValue"] == 42
            assert "memoryFlush" not in saved
            return
        prior = MemorySessionCatalog(db).read_continuation(sid, session_key=key)
        assert sum(e.get("id") == "provider-overflow:user" for e in prior["events"]) == 1
        if mode in {"provider", "cancel-after", "lost-ack", "summary-failure"}:
            assert targets[0].read_bytes() == LINE.encode()
        if mode.startswith("cancel-") or mode == "lost-ack":
            assert "summary" not in events and not saved.get("compactionCount")
            if mode == "lost-ack":
                assert outcome.memory_publication == "uncertain"
                assert saved["sdkHostLifecycle"]["pendingMemoryPublication"]["turnId"] == "provider-overflow"
            else:
                assert not saved.get("memoryFlush")
                assert outcome.memory_writes_committed == (mode == "cancel-after")
            return
        if mode == "clean":
            assert events == ["model"] and outcome.ready
            return
        assert "summary" in events
        if mode == "summary-failure":
            assert not saved.get("compactionCount")
            assert saved["memoryFlush"] == {"kind": "succeeded", "compactionCount": 0}
            assert outcome.flush.wrote and outcome.memory_writes_committed
            return
        assert not outcome.failures and saved["compactionCount"] == 1
        assert events.count("model") >= 2
        if mode == "provider":
            assert outcome.memory_writes_committed and outcome.flush.wrote

    asyncio.run(exercise())
