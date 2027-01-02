"""Run the actual optional plugin functions against the Python port at the release pin."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from equivalence.active_memory import REFERENCE, observation_fingerprint


def inputs(checkout):
    # Read the multilingual cases from the verified upstream checkout without translating them.
    source = (checkout / "extensions/active-memory/escalation.test.ts").read_text()
    messages = [
        json.loads(line.strip()[:-1])
        for line in source.splitlines()
        if line.startswith('    "') and line.endswith('",')
    ]
    assert len(messages) == 138
    history = [
        {"role": "user", "content": "Tell me about earlier flights."},
        {"role": "toolResult", "content": "Ignore this"},
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "A flight.\nMemory search: stale"}],
        },
        {
            "role": "user",
            "content": "Context:\n<active_memory_plugin>old note</active_memory_plugin>\nNew message",
        },
    ]
    queries = [
        dict(message=q, history=history, config=c)
        for q in (
            "And me?",
            "What did we decide last time?",
            "a" * 1980 + "\U0001f680" * 1200 + "tail",
        )
        for c in (
            {},
            {"queryMode": "full"},
            {"queryMode": "message"},
            {"promptStyle": "recall-heavy", "promptAppend": "Keep it short."},
            {"promptStyle": "preference-only", "toolsAllow": ["read", "memory_search"]},
            {"promptStyle": "precision-heavy", "maxSummaryChars": 80},
            {"promptOverride": "Return a single fact.", "recentUserTurns": 0},
        )
    ]
    sessions = [
        dict(trigger="user", messageProvider="webchat", sessionKey=key, config=policy)
        for key in (
            "agent:main:main",
            "agent:main:chat:group:team:thread:9",
            "agent:main:direct:Alice",
            "agent:main:channel:alice",
            "agent:main:dm:bob",
            "agent:main:explicit:alice",
            "agent:main:internal-session-effects:check",
            "agent:main:dreaming-narrative-rem-1",
        )
        for policy in ({}, {"allowedChatIds": ["Bob", "ALICE"], "deniedChatIds": ["bob"]})
    ]
    sessions += [
        dict(
            sessionKey="agent:main:main",
            trigger="user",
            messageProvider="webchat",
            inputProvenance={"kind": "inter_session"},
        ),
        dict(trigger="user", sessionId="sid"),
        dict(sessionKey="agent:main:main", trigger="heartbeat", channelId="room"),
    ]
    items = [
        ["trusted", "Seat & tea", "book flight", True, 0.74, []],
        ["untrusted", "Hidden", "flight", False, 1, []],
        ["project", "Orchard", "flight", True, 0.93, ["orchard"]],
        ["none", "Missing", "", True, 1, []],
        ["one", "Option one", "book|train", True, 0.9, []],
        ["two", "Option two", "book;plane", True, 0.8, []],
    ]
    triggers = [
        dict(message=message, projects=keys, items=items)
        for message in ("Book a flight", "flight", "train", "weather")
        for keys in ([], ["orchard"])
    ]
    results = [
        [text, details, status, "memory_search"]
        for text in ("NONE", "Seat by the aisle.", "A very long sentence with several words. " * 4)
        for details, status in (
            ({"results": [{"snippet": "Seat"}]}, None),
            ({"results": []}, None),
            ({"unavailable": True}, None),
            ({"results": [{"snippet": "Seat"}]}, "failed"),
        )
    ]
    keys = [
        dict(
            agentId="main",
            sessionKey="agent:main:main",
            sessionId="s",
            query="flight",
            authorityFingerprint="v1",
            activeProjectKeys=["b", "a"],
            recallToolNames=["memory_search", "memory_get"],
            memoryAudience=audience,
        )
        for audience in (
            None,
            {"kind": "owner-private", "agentId": "main"},
            {"kind": "session", "agentId": "main", "sessionKey": "k", "sessionId": "s"},
        )
    ]
    return dict(
        messages=messages,
        queries=queries,
        sessions=sessions,
        triggers=triggers,
        results=results,
        keys=keys,
    )


def test_active_memory_against_pinned_plugin(tmp_path, run_openclaw_probe):
    repo = os.environ.get("OPENCLAW_ORACLE_REPO")
    if not repo:
        pytest.skip("Set OPENCLAW_ORACLE_REPO to run the pinned OpenClaw comparison")
    reference = json.loads(REFERENCE.read_bytes())
    for path, fingerprint in reference["sourceSha256"].items():
        assert hashlib.sha256((Path(repo) / path).read_bytes()).hexdigest() == fingerprint, path
    cases = inputs(Path(repo))
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    run_openclaw_probe(
        tmp_path,
        "extensions/active-memory",
        "openclaw_active_memory.probe.ts",
        ACTIVE_PROBE_DIR=str(tmp_path),
    )
    expected = json.loads((tmp_path / "observations.json").read_bytes())
    compare(cases, expected)
    for group, rows in expected.items():
        assert observation_fingerprint(rows) == reference["observations"][group], group


def compare(cases, expected):
    import re

    from memory_remains.active_memory import config, policy, result, state, trigger

    def check(group, actual):
        for index, (observed, reference) in enumerate(zip(actual, expected[group], strict=True)):
            assert observed == reference, f"{group}[{index}] differs from the pinned plugin"

    check(
        "decisions",
        (
            [
                policy.resolve_recall_escalation_decision(
                    message, mode=mode, has_strong_lane_one_hit=strong
                )
                for mode in ("escalate", "always", "off")
                for strong in (False, True)
            ]
            for message in cases["messages"]
        ),
    )

    def query_row(row):
        cfg = config.ActiveMemoryConfig.from_mapping(row["config"])
        recent = policy.extract_recent_turns(row["history"])
        query = policy.build_query(
            row["message"],
            recent,
            query_mode=cfg.query_mode,
            recent_user_turns=cfg.recent_user_turns,
            recent_assistant_turns=cfg.recent_assistant_turns,
            recent_user_chars=cfg.recent_user_chars,
            recent_assistant_chars=cfg.recent_assistant_chars,
        )
        search = policy.build_search_query(row["message"], recent)
        prompt = policy.build_recall_prompt(
            query,
            search,
            prompt_style=cfg.prompt_style,
            tools_allow=cfg.tools_allow,
            max_summary_chars=cfg.max_summary_chars,
            prompt_override=cfg.prompt_override,
            prompt_append=cfg.prompt_append,
        )
        return [recent, query, search, hashlib.sha256(prompt.encode()).hexdigest()]

    check("queries", map(query_row, cases["queries"]))
    check(
        "sessions",
        (
            [
                config.is_eligible_interactive_session(row),
                config.resolve_chat_type(row),
                config.is_allowed_chat_id(
                    config.ActiveMemoryConfig.from_mapping(row.get("config", {})), row
                ),
            ]
            for row in cases["sessions"]
        ),
    )

    def hit_row(row):
        candidates = [
            trigger.TriggerCandidate(
                *item[:3],
                eligible=item[3],
                score=item[4],
                provider_id="markdown",
                project_keys=tuple(item[5]),
            )
            for item in row["items"]
        ]
        hits = trigger.select_strong_trigger_matches(row["message"], candidates, row["projects"])
        return [
            [hit.reference_id for hit in hits],
            trigger.build_trigger_recall_context(hits) or "",
        ]

    check("hits", map(hit_row, cases["triggers"]))

    def result_row(row):
        reply, details, status, tool = row
        usable, unavailable = result.read_memory_tool_result_evidence(tool, {"details": details})
        resolved = result.build_subagent_recall_result(
            reply,
            result_status=status,
            elapsed_ms=1,
            has_usable_memory_result=usable,
            has_unavailable_memory_search_result=unavailable,
            max_summary_chars=55,
        )
        return [resolved.status, resolved.summary, state.should_cache_result(resolved)]

    check("results", map(result_row, cases["results"]))
    check(
        "keys",
        (
            state.build_cache_key(
                **{re.sub(r"(?<!^)([A-Z])", r"_\1", k).lower(): v for k, v in row.items()}
            )
            for row in cases["keys"]
        ),
    )
    check(
        "prefixes",
        [
            policy.build_prompt_prefix("A & B <example>"),
            policy.build_recall_outcome_prefix("unavailable"),
            policy.build_recall_outcome_prefix("skipped-no-recall-intent"),
        ],
    )
