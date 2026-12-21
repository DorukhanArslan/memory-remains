"""Current USER.md writes must leave unrelated profile data and ownership intact."""

import pytest

from memory_remains.bootstrap import build_workspace_context
from memory_remains.consolidation.forget import scrub_memory_content
from memory_remains.consolidation.markers import (
    LINEAGE_MARKER_PREFIXES,
    format_promotion_marker,
)
from memory_remains.curation import (
    CurationError,
    CurationPolicy,
    MemoryCurator,
    upsert_user_directive_text,
)

DAY = "2026-09-25"
OLD = "Prefer amber."
NEW = "Prefer jade."
ACTIVE = f"<!-- observed: {DAY} | status: active -->"
PAST = f"<!-- observed: {DAY} | status: superseded -->"
SCOPE = "<!-- project: example.org/private -->"


def _replace(source, text=NEW):
    return upsert_user_directive_text(source, text, observed=DAY, supersede=OLD, mode="current")


@pytest.mark.parametrize("marker", ["", ACTIVE + "\r\n\r\n"])
@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_replacement_keeps_bom_newline_and_adjacent_bytes(marker, ending):
    source = f"\ufeff{marker}- {OLD}{ending}"
    assert _replace(source) == (f"\ufeff- {NEW}{ending}", "superseded")
    prefix = f"# Preferences\r\n\n{PAST}\n\n- Earlier preference.\n\n"
    suffix = "\n- Independent.\r\n\n## Notes\n\nUnrelated text.  "
    updated, action = _replace(f"{prefix}{marker}- {OLD}{suffix}")
    assert action == "superseded"
    assert updated == f"{prefix}- {NEW}{suffix}"


@pytest.mark.parametrize("marker", ["", ACTIVE + "\n\n"])
def test_only_the_requested_project_can_see_the_new_preference(tmp_path, marker):
    source = f"- Always visible.\n\n{marker}- {OLD} {SCOPE}\n- Public neighbor.\n"
    text = f"{NEW} <!-- PROJECT: Example.ORG/private -->"
    updated, _ = _replace(source, text)
    assert updated == f"- Always visible.\n\n- {text}\n- Public neighbor.\n"
    (tmp_path / "USER.md").write_text(updated)
    for project, visible in [("example.org/private", True), ("example.org/public", False)]:
        prompt = build_workspace_context(tmp_path, active_project_keys=[project]).prompt_text
        assert "Always visible." in prompt and "Public neighbor." in prompt
        assert (NEW in prompt) == visible and OLD not in prompt
    with pytest.raises(CurationError, match="project scope"):
        _replace(source)
    with pytest.raises(CurationError, match="project scope"):
        _replace(source, f"{NEW} <!-- project: another -->")


@pytest.mark.parametrize(
    "source",
    [
        f"- {OLD}\n- {OLD}",
        f"{ACTIVE}\n- {OLD}\n- {OLD}",
        f"{PAST}\n- {OLD}",
        f"- {OLD}\n- {NEW}",
        f"- {OLD}\n  - Nested constraint.",
        f"{ACTIVE}\n- {OLD}\n  Except on Fridays.",
        f"- {OLD}\n\n  More details.",
        f"> - {OLD}",
        f"1. Example\n   - {OLD}",
        f"    - {OLD}",
        f"```md\n- {OLD}\n```",
        f"<pre>\n- {OLD}\n</pre>",
        f"<!-- observed: 2026-02-30 | status: active -->\n- {OLD}",
        f"<!-- observed: {DAY} | status: invalid -->\n\n- {OLD}",
        f"- {OLD} <!-- owner: someone -->",
        f"{ACTIVE}\n- {OLD} <!-- owner: someone -->",
        f"{format_promotion_marker('memory:item')}\n- {OLD}",
        f"{format_promotion_marker('memory:item')}\n{ACTIVE}\n- {OLD}",
        f"<!-- {LINEAGE_MARKER_PREFIXES[0]}note -->\n\n- {OLD}",
        f"<!-- openclaw:dreaming:profile:start -->\nHeader\n\n- {OLD}\n<!-- openclaw:dreaming:profile:end -->",
        f"- {OLD}\r",
        f"- {OLD} <!-- project: -->",
    ],
)
def test_does_not_take_ownership_of_ambiguous_or_structured_entries(source):
    with pytest.raises(CurationError):
        _replace(source)


@pytest.mark.parametrize(
    "prefix", ["```md\n", "    Example\n\n~~~\n", "<!-- unfinished", ACTIVE, PAST]
)
def test_addition_cannot_be_hidden_or_inherit_a_status(prefix):
    with pytest.raises(CurationError):
        upsert_user_directive_text(prefix, NEW, observed=DAY, mode="current")


@pytest.mark.parametrize(
    "text",
    [
        "### Heading",
        "> Quoted text",
        "~~~",
        "Prefer jade. <!-- unrelated -->",
        "Prefer jade. <!-- unclosed",
        "Prefer jade. <!-- project: example.org/private --> <!-- different -->",
        f"Prefer jade. <!-- {LINEAGE_MARKER_PREFIXES[0]}note -->",
    ],
)
def test_new_text_cannot_introduce_hidden_content_or_owner_comments(text):
    with pytest.raises(CurationError):
        _replace(f"- {OLD}\n- Neighbor.", text)


def test_multiple_replacements_keep_only_the_latest_value_and_never_grow_history():
    raw = f"# Instructions\n\n- {OLD}\n"
    prior = OLD
    for index in range(100):
        current = f"Prefer color {index}."
        raw, action = upsert_user_directive_text(
            raw, current, observed=DAY, supersede=prior, mode="current"
        )
        assert raw == f"# Instructions\n\n- {current}\n"
        assert action == "superseded"
        prior = current
    assert upsert_user_directive_text(raw, prior, observed=DAY, mode="current") == (
        raw,
        "unchanged",
    )


@pytest.mark.parametrize(
    "owner",
    ["Session ID: beta", "[sessions/main/beta#L1]", "[other:beta]", "[main:beta]", "main:beta"],
)
def test_refusal_preserves_the_boundary_for_a_later_session_deletion(tmp_path, owner):
    target = f"{OLD} {owner}"
    keep = f"- {target}\n- Keep this unrelated bullet.\n"
    path = tmp_path / "USER.md"
    raw = f"## Decisions [sessions/main/alpha#L1]\n\n{keep}"
    path.write_text(raw)
    curator = MemoryCurator(
        tmp_path, policy=CurationPolicy.for_layout(user_directive_mode="current")
    )
    with pytest.raises(CurationError, match="session"):
        curator.upsert_user_directive(NEW, supersede=target)
    assert path.read_text() == raw
    scrubbed = scrub_memory_content(
        content=path.read_text(), session_ids={"alpha"}, entry_keys=set(),
        corpus_snippets=set(), agent_id="main",
    )
    assert scrubbed.content == keep
    for content, old, new in [(keep, target, NEW), (f"- {OLD}", OLD, target)]:
        with pytest.raises(CurationError, match="session"):
            upsert_user_directive_text(content, new, supersede=old, mode="current")


@pytest.mark.parametrize("section", ["# Session ID: alpha", "# [main:alpha]\n\n## Preferences"])
def test_a_session_section_cannot_claim_a_new_directive(section):
    with pytest.raises(CurationError, match="session"):
        upsert_user_directive_text(section, NEW, mode="current")
    with pytest.raises(CurationError, match="session"):
        _replace(f"{section}\n\n- {OLD}")
    outside = f"{section}\n\n# Standing instructions\n\n"
    assert _replace(f"{outside}- {OLD}") == (f"{outside}- {NEW}", "superseded")


def test_plain_directives_need_no_clock_and_preserve_a_bom_only_file(tmp_path):
    path = tmp_path / "USER.md"
    path.write_text("\ufeff")
    curator = MemoryCurator(
        tmp_path, policy=CurationPolicy.for_layout(user_directive_mode="current"),
        now_ms=lambda: pytest.fail("a plain directive does not need a date"),
    )
    curator.upsert_user_directive("Summarize at 12:30.")
    assert path.read_text() == "\ufeff- Summarize at 12:30.\n"
    with pytest.raises(CurationError, match="observed"):
        upsert_user_directive_text("", NEW)
    with pytest.raises(CurationError, match="observed"):
        upsert_user_directive_text("", NEW, observed="2025-02-29", mode="current")
