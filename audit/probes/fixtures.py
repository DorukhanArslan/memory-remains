"""Offline differential inputs. No upstream expectations live in this module."""

from __future__ import annotations

from itertools import product
from random import Random
from typing import Any

NOW = 1796428800000
TEXT = {
    "empty": "",
    "ascii": "iris",
    "dotless": "\u0131ris",
    "mixed-script": "\u5c71API\u6c34",
    "technical": "Search API 123 on 2026-12-04 /foo_v1.ts",
    "repeated": "Which API was the API for agent memory?",
    "runs": "\u5c71\u6c34 \u5c71\u6c34",
    "syllable": "API\ub97c",
    "astral": "x\U0001f680y",
    "decomposed": "cafe\u0301 Caf\u00e9",
    "leading-mark": "\u0301abc \u0301",
    "bom": "\ufeffReview\ufeffdraft\ufeff",
    "next-line": "Review\u0085draft",
    "line-breaks": " A\r\n B\t C\u00a0D ",
    "quotes": 'test "foo" -baz* NEAR(a, b)',
}
PATHS = {
    "root": "MEMORY.md",
    "legacy": "memory.md",
    "hidden": "memory/.dreams/session-corpus/2026-12-04.txt",
    "backup": "memory/.dreams/session-corpus/2026-12-04.txt.bak",
    "dream": "memory/dreaming/2026-12-04.md",
    "nested": "memory/2026-10-01.md/other.md",
    "separator": ".\\memory\\topic\\2026-12-04-extra.md",
    "daily": "memory/2026-12-04.md",
    "bare": "2026-12-04.md",
    "traversal": "memory/../USER.md",
    "profile": "users/reader/USER.md",
    "newline": "users/reader/USER.md\n",
    "dot": "memory/./topic.md",
}


def _rankings() -> dict[str, Any]:
    rng = Random(1204)
    paths = [
        "MEMORY.md",
        "memory/2026-12-01.md",
        "memory/2024-02-29.md",
        "memory/2026-02-29.md",
        "memory/2026-12-05.md",
        "sessions/a",
    ]
    snippets = ["blue bird", "blue bird", "red bird", "!", "?", "\u5c71API\u6c34"]
    cases = {}
    for n in range(48):
        vector, keyword = [], []
        for k, path in enumerate(paths):
            row = {
                "id": str(k),
                "path": path,
                "startLine": 1,
                "endLine": 2,
                "source": "sessions" if k == 5 else "memory",
                "snippet": snippets[k],
                "importance": rng.choice([1, 5, 10]),
                "projectKey": rng.choice(
                    ["team", "team; api", "other", "!invalid-project-annotation"]
                ),
            }
            if k % 3 != 1:
                vector.append({**row, "vectorScore": rng.choice([0, 0.1, 0.75, 1])})
            if k % 3 != 0:
                keyword.append(
                    {
                        **row,
                        "textScore": rng.choice([0, 1e-6, 0.35, 1]),
                        "exactPathSpecificity": rng.choice([0, 0, 1, 2, 3]),
                        "pathScore": rng.choice([0, 0.2]),
                    }
                )
        weight = [0, 0.7, 1][n % 3]
        cases[f"seed-1204-{n:02d}"] = {
            "vector": vector,
            "keyword": keyword,
            "vectorWeight": weight,
            "textWeight": 1 - weight,
            "mmr": {"enabled": n % 2 == 0, "lambda": [0, 0.7, 1][n // 2 % 3]},
            "temporalDecay": {"enabled": n % 4 < 2, "halfLifeDays": 30},
            "nowMs": NOW,
            "activeProjectKeys": ["team"],
            "maxResults": rng.choice([1, 2, 6]),
            "minScore": rng.choice([0, 0.35, 0.8, 1]),
        }
    return cases


def _dream_examples() -> dict[str, dict[str, Any]]:
    def entry(i: int, snippet: str, path: str = "memory/2026-12-01.md") -> dict[str, Any]:
        when = f"2026-12-0{i}"
        return {
            "key": f"memory:{path}:{i}:{i}",
            "path": path,
            "source": "memory",
            "snippet": snippet,
            "startLine": i,
            "endLine": i,
            "recallCount": i,
            "totalScore": i * 0.4,
            "maxScore": 0.3 + i * 0.1,
            "dailyCount": 0,
            "groundedCount": 0,
            "recallDays": [when],
            "conceptTags": [f"tag-{i}"],
            "firstRecalledAt": when + "T00:00:00Z",
            "lastRecalledAt": when + "T01:00:00Z",
            "queryHashes": [str(i) * 12],
            "userQueryHashes": [str(i) * 12],
        }

    first = entry(1, "review draft")
    return {
        "empty": {"entries": [], "threshold": 0.9},
        "duplicate": {"entries": [first, entry(2, "Review draft!")], "threshold": 0.9},
        "boundary": {"entries": [first, entry(2, "review")], "threshold": 0.5},
        "distinct": {"entries": [first, entry(2, "review")], "threshold": 0.51},
        "cross-path": {"entries": [first, entry(2, "review draft", "MEMORY.md")], "threshold": 0.9},
        "tokenless": {"entries": [entry(1, "!"), entry(2, "?")], "threshold": 0.9},
    }


def _policy() -> dict[str, Any]:
    def config(**settings: Any) -> dict[str, Any]:
        return {"config": {"dreaming": settings}}

    result = {"default": {}}
    for key, settings in {
        "disabled": {"enabled": False},
        "false-string": {"enabled": "false"},
        "off-string": {"enabled": "off"},
        "zero": {"phases": {"deep": {"limit": 0, "minScore": 0, "maxAgeDays": 0}}},
        "invalid": {"phases": {"deep": {"minScore": 1.1, "maxAgeDays": "2.5"}}},
        "loss": {"phases": {"deep": {"maxPriorEntryLossFraction": 0.8}}},
    }.items():
        result[key] = {"plugins": {"entries": {"memory-core": config(**settings)}}}
    for owner in ("memory-core", "custom-memory", "none"):
        result[owner] = {
            "plugins": {
                "slots": {"memory": owner},
                "entries": {
                    "memory-core": config(enabled=True),
                    "custom-memory": config(enabled=False),
                },
            }
        }
    return result


def cases() -> dict[str, dict[str, Any]]:
    options = {"extraPaths": [], "searchSources": ["memory"]}
    defs = {"base": options, "extra": {**options, "extraPaths": ["notes"]}}
    hit = {
        "source": "memory",
        "path": "MEMORY.md",
        "startLine": 1,
        "endLine": 1,
        "score": 0.5,
        "snippet": "task <!-- project: team -->  ",
        "citation": "old",
    }
    success = {"corpus": "memory", "outcome": "ok", "value": []}
    optional = {"corpus": "wiki", "outcome": "not-registered"}
    failure = {"corpus": "memory", "outcome": "unavailable", "error": "test", "deadline": True}
    indexed = [{"index": 0, "embedding": [1, 0]}, {"index": 1, "embedding": [0, 1]}]
    reset = {"type": "reset"}
    marker = "<!-- openclaw-memory-promotion:abc -->\n- generated"
    block = "## Promoted From Short-Term Memory (2026-12-01)\n" + marker
    stamp = {"timestamp": "2026-12-04T00:00:00Z"}
    return {
        "search-arguments": {
            "canonical": {"query": "task", "maxResults": 3},
            "limit": {"query": "task", "limit": 1},
            "camel-wins": {"maxResults": 1, "max_results": 2, "limit": 3},
            "snake-wins": {"max_results": 2, "limit": 3},
            "invalid-wins": {"maxResults": None, "limit": 3},
            "zero": {"limit": 0},
            "null": {"limit": None},
            "numeric-text": {"limit": "2"},
            "snake": {"min_score": 0.2, "max_results": 4},
            "non-record": [],
            "missing": None,
        },
        "search-definition": {
            **defs,
            "sessions": {**options, "searchSources": ["memory", "sessions"]},
        },
        "get-definition": defs,
        "recall-prompt": {
            f"{name}-{mode}": {"availableTools": tools, "citationsMode": mode}
            for name, tools in {
                "empty": [],
                "search": ["memory_search"],
                "get": ["memory_get"],
                "both": ["memory_search", "memory_get"],
                "history": ["memory_search", "sessions_history"],
                "sessions": ["memory_search", "sessions_search"],
                "all": ["memory_search", "memory_get", "sessions_search", "sessions_history"],
            }.items()
            for mode in ("auto", "off", "on")
        },
        "search-unavailable": {
            "empty": {"error": " \n "},
            "quota": {"error": "429"},
            "sqlite": {"error": "missing node:sqlite"},
            "worker": {
                "error": "closed",
                "options": {"code": "SQLITE_READONLY_WORKER_SCOPE_CLOSED"},
            },
            "migration": {
                "error": "test",
                "options": {"code": "SESSION_CANONICAL_KEY_MIGRATION_REQUIRED"},
            },
            "deadline": {"error": "timeout", "options": {"deadline": True}},
            "agent": {"error": "timeout", "options": {"deadline": True, "agentId": "audit"}},
            "override": {"error": "429", "options": {"warning": "wait", "action": "retry"}},
        },
        "corpus-outcomes": {
            "optional": [success, optional],
            "only": [optional],
            "timeout": [failure, optional],
            "partial": [success, {"corpus": "wiki", "outcome": "partial", "error": "partial"}],
        },
        "citations": {
            name: {"mode": mode, "sessionKey": key}
            for name, mode, key in (
                ("direct", "auto", "agent:a:direct:alice"),
                ("group", "auto", "agent:a:chat:group:blue"),
                ("channel", "auto", "agent:a:chat:channel:blue"),
                ("case", "auto", " Agent:a:Chat:GROUP:blue "),
                ("missing", "auto", ""),
                ("explicit", "on", "agent:a:group:blue"),
                ("off", "off", "agent:a:direct:alice"),
            )
        },
        "presentation": {
            key: {
                "results": [
                    hit,
                    {
                        **hit,
                        "source": "sessions",
                        "endLine": 4,
                        "snippet": "note <!-- importance: 8 -->",
                    },
                ],
                "include": enabled,
            }
            for key, enabled in (("on", True), ("off", False))
        },
        "keywords": TEXT,
        "fts-tokens": TEXT,
        "bm25": {str(i): n for i, n in enumerate([-1e6, -1, -1e-6, 0, 1e-6, 1, 1e6])},
        "hybrid": _rankings(),
        "chunks": {
            f"{name}-{mode}": {
                "text": text,
                "options": {"tokens": 8, "overlap": 3, "perEntry": entry},
            }
            for name, text in {
                "empty": "",
                "section": "# Notes\n- alpha\n  details\n- beta\n",
                "long": "x" * 31 + "\U0001f680" + "word " * 10,
                "overlap": "a" * 28 + "\n" + "b" * 9 + "\n" + "c" * 22,
                "wide": "\U00020000" * 18 + "\n" + "\u5c71" * 12,
                "crlf": "# Notes\r\n- task\r\n  reviewed\r\n",
            }.items()
            for mode, entry in (("normal", False), ("entry", True))
        },
        "embedding-bytes": {
            f"{name}-{limit}": {"text": TEXT[name], "limit": limit}
            for name, limit in product(["astral", "decomposed", "mixed-script"], [0, 1, 2, 3, 4, 8])
        },
        "embedding-order": {
            "reverse": list(reversed(indexed)),
            "indexed": indexed,
            "positional": [{"embedding": item["embedding"]} for item in indexed],
            "mixed": [indexed[0], {"embedding": [0, 1]}],
            "short": indexed[:1],
            "empty-vector": [indexed[0], {"index": 1, "embedding": []}],
            **{
                name: [{**indexed[0], "index": a}, {**indexed[1], "index": b}]
                for name, a, b in [
                    ("duplicate", 0, 0),
                    ("range", 0, 9),
                    ("one-based", 1, 2),
                    ("booleans", False, True),
                    ("negative", -1, 1),
                ]
            },
        },
        "reset": {
            "absent": [],
            "reset": [reset],
            "blank": [{**reset, "firstKeptEntryId": " "}],
            "missing": [{**reset, "firstKeptEntryId": "old"}],
            "repeat": [{"id": "old"}, reset, {"id": "old"}, {**reset, "firstKeptEntryId": "old"}],
            "later": [{**reset, "firstKeptEntryId": "later"}, {"id": "later"}],
        },
        "session-text": {
            "null": None,
            "string": "raw",
            "tool": [{"type": "toolResult", "text": "skip"}],
            "mixed": [
                {"type": "text", "text": "one"},
                {"type": "image", "text": "skip"},
                {"type": "text", "text": "two"},
            ],
        },
        "timestamp": {
            name: {"record": stamp, "message": {"timestamp": value}}
            for name, value in [
                ("millis", NOW),
                ("seconds", 1700000000.25),
                ("boundary", 1e11),
                ("negative", -1),
                ("iso", "2026-01-01T12:00:00+02:00"),
                ("leap", "2026-02-29"),
                ("invalid", "missing"),
                ("null", None),
            ]
        },
        "origin": {
            f"{name}-{turn}": {"message": item, "turnOrigin": turn}
            for name, item in {
                "plain": {"role": "user"},
                "owner": {"role": "user", "__openclaw": {"senderIsOwner": True}},
                "internal": {"role": "user", "provenance": {"kind": "internal_system"}},
                "assistant": {"role": "assistant"},
                "tainted": {"role": "assistant", "__openclaw": {"turnTainted": True}},
            }.items()
            for turn in ("owner", "untrusted")
        },
        "artifact-path": PATHS,
        "recall-path": PATHS,
        "corpus-path": PATHS,
        "contamination": {
            f"{name}-{mode}": {"snippet": text, "allowTranscriptTurnSnippet": allow}
            for name, text in {
                "turn": "User: review",
                "summary": "Conversation Summary: Session Key: abc",
                "bom-turn": "\ufeffUser: review",
                "normal": "review request",
                "marker": marker,
                "annotated": "Candidate: x confidence: 1 evidence: memory/day.md status: staged recalls: 1",
            }.items()
            for mode, allow in (("strict", False), ("allow", True))
        },
        "claim": TEXT,
        "promotion-text": {
            name: {"text": text, "maxTokens": 4}
            for name, text in {
                "empty": "",
                "long": "a sentence. another longer sentence",
                "astral": "a" * 15 + "\U0001f680" + "abc",
                "list": "-   recent    note",
                "bom": "\ufeff- note\ufeff",
            }.items()
        },
        "dream-dedupe": _dream_examples(),
        "dream-policy": _policy(),
        "budget": {
            f"{name}-{fraction}": {
                "existingMemory": text,
                "newSection": "new\n",
                "budgetChars": 45,
                "maxPriorEntryLossFraction": fraction,
            }
            for name, text in {
                "existing": "# Notes\n" + block,
                "empty": "",
                "mixed": block + "\nkeep this",
                "owner": block.replace("openclaw-memory-promotion", "memory-remains-promotion"),
            }.items()
            for fraction in (0, 1)
        },
        "forget": {
            name: {
                "content": text,
                "agentId": "audit",
                "entryKeys": ["abc"],
                "sessionIds": ["selected"],
                "corpusSnippets": ["match this"],
            }
            for name, text in {
                "marker": marker + "\n  detail\n- keep",
                "lineage": "<!-- openclaw-memory-lineage:x -->\n" + marker,
                "mixed": "a\r\nmatch this\r\nb\r\n",
                "session": "# sessions/audit/selected.jsonl\nprivate\n# keep\nvisible",
                "adjacent": "- Session ID: selected\n  detail\n- Session ID: other",
                "prefix": "Session ID: selected-other\nkeep",
                "heading": "## Session ID: selected\n### nested\nkeep out\n## next",
            }.items()
        },
        "flush-plan": {
            name: {
                "nowMs": NOW,
                "contextWindowTokens": window,
                "cfg": {
                    "agents": {
                        "defaults": {"userTimezone": zone, "compaction": {"memoryFlush": settings}}
                    }
                },
            }
            for name, window, zone, settings in [
                ("default", 128000, "UTC", {}),
                ("small", 8000, "UTC", {}),
                ("disabled", 8000, "UTC", {"enabled": False}),
                ("bytes", 12000, "America/New_York", {"forceFlushTranscriptBytes": "2mb"}),
                ("invalid", 32000, "UTC", {"softThresholdTokens": -1}),
            ]
        },
        "flush-cycle": {
            "none": {},
            "first": {"memoryFlush": {"compactionCount": 0}},
            "fresh": {"compactionCount": 2, "memoryFlush": {"compactionCount": 1}},
            "repeat": {"compactionCount": 2, "memoryFlush": {"compactionCount": 2}},
            "legacy": {"compactionCount": 1, "memoryFlushCompactionCount": 1},
        },
        "intent-expiry": {
            name: {"nowMs": NOW, "expiresAt": stamp}
            for name, stamp in [
                ("rollover", "2030-02-30T12:00:00Z"),
                ("basic", "20300102T05:00:00Z"),
                ("valid", "2030-01-02T05:00:00Z"),
                ("past", "2020-01-01T05:00:00Z"),
                ("invalid", "tomorrow"),
                ("offset", "2030-02-01T02:30:00+03:00"),
            ]
        },
        "embedding-split": {
            name: {"items": list(range(5)), "cap": 2, "message": message}
            for name, message in [
                ("limit", "input array max 2"),
                ("reject", "bad data"),
                ("tokens", "too many tokens overall, split into more batches"),
            ]
        },
        "intent-match": {
            name: {"keyword": keyword, "prompt": prompt}
            for name, keyword, prompt in [
                ("case", "task", "Task today"),
                ("partial", "task", "multitasking"),
                ("phrase", "review task", "task review"),
                ("empty", "task", ""),
                ("hyphen", "follow-up", "follow up"),
                ("han", "\u5c71", "\u5c71\u6c34"),
                ("normalized", "caf\u00e9", "cafe\u0301"),
            ]
        },
    }
