"""A degraded diary entry is history, but cannot supply continuity evidence."""

import pytest

from memory_remains.consolidation import read_recent_dream_diary_entries
from memory_remains.consolidation.dream_narrative import (
    append_narrative_entry,
    run_dream_narrative,
)

FALLBACK = "A memory trace surfaced, but details were unavailable in this run."
OLDER = "The archive remembered a durable fact."
NEWER = "A tram rattled past the map room."
LONGER = FALLBACK + " Then I remembered the archive."
NOW = 1770100760000


def _diary(path, blocks):
    content = (
        "# Dream Diary\n\n<!-- openclaw:dreaming:diary:start -->\n---\n\n"
        + "\n---\n\n".join(blocks)
        + "\n\n<!-- openclaw:dreaming:diary:end -->\n"
    ).encode()
    path.write_bytes(content)
    return content


@pytest.mark.parametrize("limit", [0, 1, 3, 4, 8])
@pytest.mark.parametrize(
    ("blocks", "expected"),
    [
        ([FALLBACK], []),
        ([OLDER, FALLBACK], [OLDER]),
        ([OLDER, NEWER, "Third", "Fourth", FALLBACK], ["Fourth", "Third", NEWER, OLDER]),
        ([OLDER, FALLBACK, FALLBACK, FALLBACK, FALLBACK], [OLDER]),
        ([FALLBACK, OLDER, FALLBACK, NEWER, FALLBACK], [NEWER, OLDER]),
        (["*date*\n# Heading\n<!-- note -->\n" + FALLBACK], []),
        (["*date*\n" + FALLBACK.replace("trace", "  trace\t")], []),
        ([OLDER], [OLDER]),
        ([OLDER, NEWER, "Third", "Fourth"], ["Fourth", "Third", NEWER, OLDER]),
        ([OLDER, NEWER, "Third", "Fourth", OLDER], [OLDER, "Fourth", "Third", NEWER, OLDER]),
        ([OLDER, LONGER], [LONGER, OLDER]),
        ([FALLBACK + "!"], [FALLBACK + "!"]),
        ([FALLBACK.lower()], [FALLBACK.lower()]),
        ([FALLBACK.upper()], [FALLBACK.upper()]),
        ([FALLBACK[:-1]], [FALLBACK[:-1]]),
        (["# Heading\n*date*\n<!-- note -->"], []),
        (["*date*\nhello\n\nworld"], ["hello world"]),
        (["z" * 359 + "😀z"], ["z" * 359 + "..."]),
        (["x" * 361], ["x" * 360 + "..."]),
        (["z" * 360], ["z" * 360]),
        ([], []),
    ],
)
def test_only_the_exact_normalized_fallback_is_omitted_before_limiting(
    tmp_path, blocks, expected, limit
):
    path = tmp_path / "DREAMS.md"
    before = _diary(path, blocks)
    assert read_recent_dream_diary_entries(tmp_path, limit) == expected[:limit]
    assert path.read_bytes() == before


@pytest.mark.parametrize("quote", [FALLBACK, OLDER])
@pytest.mark.parametrize("blocks", [[FALLBACK], [OLDER, FALLBACK], [OLDER], [OLDER, NEWER], []])
def test_diary_publication_requires_a_surviving_non_fallback_quote(tmp_path, blocks, quote):
    path = tmp_path / "dreams.md"
    before = _diary(path, blocks)
    result = append_narrative_entry(
        workspace=tmp_path,
        narrative="A fresh reflection.",
        recent_diary_entries=[quote],
        now_ms=NOW,
        timezone="UTC",
    )
    if quote == OLDER and OLDER in blocks:
        assert result == path
        assert "A fresh reflection." in path.read_text("utf-8")
    else:
        assert result is None
        assert path.read_bytes() == before
    assert not (tmp_path / "DREAMS.md").exists()


@pytest.mark.parametrize("name", ["DREAMS.md", "dreams.md"])
def test_one_fallback_quote_invalidates_an_otherwise_current_batch(tmp_path, name):
    path = tmp_path / name
    before = _diary(path, [OLDER, FALLBACK, NEWER])
    result = append_narrative_entry(
        workspace=tmp_path,
        narrative="This quote was never available.",
        recent_diary_entries=[OLDER, FALLBACK, NEWER],
        now_ms=NOW,
        timezone="UTC",
    )
    assert result is None
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", ["DREAMS.md", "dreams.md"])
def test_degraded_history_survives_without_displacing_real_entries_in_the_next_prompt(
    tmp_path, name
):
    path = tmp_path / name
    _diary(path, [OLDER])
    requests = []

    def complete(request):
        requests.append(request)
        return {"text": "  \n " if len(requests) == 1 else "A fresh reflection."}

    def run(snippet, recent=()):
        return run_dream_narrative(
            workspace_dir=tmp_path,
            agent_id="main",
            complete=complete,
            model=None,
            snippets=[snippet],
            source_entry_keys=(),
            now_ms=NOW,
            timezone="UTC",
            recent_diary=recent,
        )

    assert run("A private staging fragment.") == "degraded"
    history = path.read_text("utf-8")
    assert FALLBACK in history and "A private staging fragment." not in history
    assert append_narrative_entry(
        workspace=tmp_path, narrative=LONGER, now_ms=NOW, timezone="UTC"
    ) == path
    recent = read_recent_dream_diary_entries(tmp_path, limit=2)
    assert run("An archive.", recent) == "completed"
    assert f"  - {LONGER}\n  - {OLDER}" in requests[1]["message"]
    assert f"  - {FALLBACK}\n" not in requests[1]["message"]
    assert recent == [LONGER, OLDER]
    assert path.read_text("utf-8").count(FALLBACK) == 2


def test_a_placeholder_cannot_replace_a_quote_removed_during_generation(tmp_path):
    path = tmp_path / "DREAMS.md"
    _diary(path, [OLDER, FALLBACK])
    latest = []

    def forget_before_reply(_request):
        latest.append(_diary(path, [FALLBACK]))
        return {"text": "This relied on a removed quote."}

    status = run_dream_narrative(
        workspace_dir=tmp_path,
        agent_id="main",
        complete=forget_before_reply,
        model=None,
        snippets=["An archive."],
        source_entry_keys=(),
        now_ms=NOW,
        timezone="UTC",
        recent_diary=read_recent_dream_diary_entries(tmp_path, limit=1),
    )
    assert status == "skipped"
    assert latest == [path.read_bytes()]
