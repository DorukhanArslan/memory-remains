"""User-visible Unicode ranking in a populated SQLite workspace and after reopen."""

import json
import os

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.host import HostKit, SessionState
from memory_remains.runtime_identity import (
    MEMORY_REMAINS_RUNTIME_IDENTITY,
    OPENCLAW_COMPAT_RUNTIME_IDENTITY,
)
from memory_remains.tools.memory_search import MemorySearchToolContext
from memory_remains.tools.search_factory import create_memory_search_tool

NOW = 1_794_182_400_000
SESSION = SessionState.new(session_key="agent:main:dm:fixture", session_id="fixture")
UNBOOSTED = 0.4029856716411941
BOOSTED = 0.46091698113153645
NEUTRAL = {"aa.md": "iris", "\u0131ris.md": "iris"}
PRIORITY = {**NEUTRAL, "iris.md": "iris", "iris-project.md": "iris", "\u0130ris-copy.md": "iris"}
FALLBACK = {"aa.md": "ibis beacon", "bb.md": "\u0131ris beacon", "cc.md": "island", "dd.md": "beacon"}
RECENT_LETTERS = {
    "\u1c89.md": "first",
    "note\u1c89x.md": "second",
    "\U00016ea0.md": "third",
    "note\U00016ea0x.md": "fourth",
    "unrelated.md": "fifth",
}


@pytest.mark.parametrize(
    "identity",
    [MEMORY_REMAINS_RUNTIME_IDENTITY, OPENCLAW_COMPAT_RUNTIME_IDENTITY],
    ids=["default", "compat"],
)
@pytest.mark.parametrize(
    ("notes", "query", "limit", "threshold", "expected"),
    [
        (NEUTRAL, "iris", 10, 0, [("aa.md", UNBOOSTED), ("\u0131ris.md", UNBOOSTED)]),
        (NEUTRAL, "IRIS", 1, 0, [("aa.md", UNBOOSTED)]),
        # With no result above the threshold the keyword fallback keeps both.
        (NEUTRAL, "iris", 10, 0.45, [("aa.md", UNBOOSTED), ("\u0131ris.md", UNBOOSTED)]),
        (PRIORITY, "iris", 2, 0, [("iris.md", 1), ("iris-project.md", BOOSTED)]),
        (PRIORITY, "iris", 10, 0.45, [("iris.md", 1), ("iris-project.md", BOOSTED)]),
        (PRIORITY, "\u0131ris", 10, 0, [("\u0131ris.md", 1)]),
        # The initial AND probe misses. The OR fallback finds beacon in three
        # notes, and none earns a second word match for the dotless spelling.
        (
            FALLBACK,
            "iris beacon",
            10,
            0,
            [
                ("dd.md", 0.31624010796129653),
                ("aa.md", 0.2825118421519108),
                ("bb.md", 0.2825118421519108),
            ],
        ),
        (FALLBACK, "beacon iris", 1, 0, [("dd.md", 0.31624010796129653)]),
        # The exact stem precedes a literal substring even if current
        # Python Unicode data predates either alphabet.
        (RECENT_LETTERS, "\u1c8a", 10, 0, [("\u1c89.md", 1), ("note\u1c89x.md", 1)]),
        (RECENT_LETTERS, "\u1c89", 10, 0, [("\u1c89.md", 1), ("note\u1c89x.md", 1)]),
        (RECENT_LETTERS, "\U00016ebb", 10, 0, [("\U00016ea0.md", 1), ("note\U00016ea0x.md", 1)]),
        (RECENT_LETTERS, "\U00016ea0", 10, 0, [("\U00016ea0.md", 1), ("note\U00016ea0x.md", 1)]),
    ],
    ids=[
        "tie",
        "cap",
        "relaxed",
        "exact",
        "threshold",
        "dotless",
        "body",
        "body-cap",
        "tje-lower",
        "tje-upper",
        "beria-lower",
        "beria-upper",
    ],
)
def test_ranked_tool_reply_survives_reopen(
    tmp_path, identity, notes, query, limit, threshold, expected
):
    directory = tmp_path / "memory"
    directory.mkdir()
    for name, text in notes.items():
        file = directory / name
        file.write_text(text, encoding="utf-8")
        os.utime(file, (NOW / 1000, NOW / 1000))
    config = MemoryConfig(tmp_path, session_search=False)
    request = {"query": query, "maxResults": limit, "minScore": threshold}
    replies = []
    for _ in range(2):
        with HostKit.open(tmp_path, config=config, identity=identity, now_ms=lambda: NOW) as kit:
            tool = create_memory_search_tool(
                config,
                kit.memory.store,
                agent_session_key=SESSION.session_key,
                context=MemorySearchToolContext(clock=lambda: NOW),
                dreaming_enabled=False,
                runtime_identity=identity,
            )
            reply = tool.execute("fixture", tool.prepare_arguments(request))
            details = reply["details"]
            assert json.loads(reply["content"][0]["text"]) == details
            assert kit.dispatch("memory_search", json.dumps(request), session=SESSION) == details
            replies.append(details["results"])

    assert replies[0] == replies[1]
    assert [(r["path"], r["score"]) for r in replies[0]] == [
        (f"memory/{name}", score) for name, score in expected
    ]
    for row, (name, _) in zip(replies[0], expected, strict=True):
        assert row["citation"] == f"memory/{name}#L1"
        assert row["snippet"] == f"{notes[name]}\n\nSource: memory/{name}#L1"
        if notes in (NEUTRAL, PRIORITY) and query != "\u0131ris":
            assert row["textScore"] == 9.99999000001e-7
        if notes is RECENT_LETTERS:
            assert row["textScore"] == 0
