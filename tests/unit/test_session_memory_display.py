"""Visibility belongs to the stored message, before excerpt and filename selection."""

import json

import pytest

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.client import Memory
from memory_remains.host import HostKit
from memory_remains.session_memory import (
    count_session_memory_messages,
    get_recent_session_projection_from_events,
    save_session_memory,
)


def _rows(*messages):
    return [
        {"id": str(i), "parentId": str(i - 1) if i else None, "type": "message", "message": m}
        for i, m in enumerate(messages)
    ]


def _block(text, phase=None):
    block = {"type": "text", "text": text}
    if phase:
        block["textSignature"] = json.dumps({"v": 1, "phase": phase})
    return block


@pytest.mark.parametrize("kind", ["events", "messages", "session_file"])
@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("display", [False, True, None, 0, "false"])
@pytest.mark.parametrize("split", [False, True])
def test_save_selects_complete_visible_rows_before_count_and_callbacks(tmp_path, kind, role, display, split):
    content = "first"
    if split:
        content = [_block("first"), {"type": "image", "text": "ignore"}, 12, _block(1), _block("last")]
    messages = [{"role": "user", "content": "prior"}, {"role": role, "content": content, "display": display}]
    events = _rows(*messages)
    if kind == "session_file":
        source = tmp_path / "history.jsonl"
        source.write_text("".join(json.dumps(e) + "\n" for e in events))
    else:
        source = messages if kind == "messages" else events
    lines, prompts = [], []
    saved = save_session_memory(
        tmp_path, **{kind: source}, session_key="agent:main:main", session_id="sample", now_ms=1000, message_count=1,
        redactor=lambda text: lines.append(text) or text,
        slug_generator=lambda prompt: prompts.append(prompt) or "reset",
    )
    value = "first\nlast" if split else "first"
    expected = 'user: "prior"' if display is False else f"{role}: {json.dumps(value)}"
    assert lines == [expected]
    assert saved.session_content == expected
    assert saved.path.read_text().split("## Conversation Summary\n\n")[-1].rstrip() == expected
    assert len(prompts) == 1 and ("first" in prompts[0]) is (display is not False)
    assert count_session_memory_messages(events) == (1 if display is False else 2)


@pytest.mark.parametrize("role", ["user", "assistant"])
def test_hidden_only_never_reaches_callbacks(tmp_path, role):
    def unexpected(_):
        pytest.fail("hidden input reached an external callback")

    result = save_session_memory(
        tmp_path, session_key="agent:main:main", session_id="sample", now_ms=1000, redactor=unexpected,
        slug_generator=unexpected, messages=[{"role": role, "display": False, "content": "undisplayed"}],
    )
    assert result.session_content is None
    assert "undisplayed" not in result.path.read_text()


@pytest.mark.parametrize("owner", [False, True])
def test_hidden_turn_changes_trust_without_resetting_mirror_deduplication(owner):
    events = _rows(
        {"role": "user", "content": "first", "__openclaw": {"senderIsOwner": not owner}},
        {"role": "assistant", "content": "answer"},
        {"role": "user", "content": "hidden", "display": False, "__openclaw": {"senderIsOwner": owner}},
        {"role": "assistant", "content": "answer", "provider": "openclaw", "model": "delivery-mirror"},
        {"role": "assistant", "content": "follow-up"},
    )
    assert count_session_memory_messages(events) == 3
    projection = get_recent_session_projection_from_events(events, 1)
    assert projection.content == 'assistant: "follow-up"'
    assert projection.origin_class == ("agent" if owner else "untrusted")


@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("command", ["new", "reset"])
def test_reset_and_reopened_search_never_see_hidden_content(tmp_path, role, command):
    cfg = MemoryConfig(workspace_dir=tmp_path, flags=FeatureFlags(vector_search=False))
    kit = HostKit(Memory.from_workspace(tmp_path, config=cfg, initialize=False), now_ms=lambda: 1797076800000)
    ending = SessionState(session_key="agent:main:main", session_id="old", entry={"sessionId": "old"})
    messages = [
        {"role": role, "content": [_block("early"), _block("visible alderstone")]},
        {"role": role, "content": "omitted sumacstone", "display": False},
    ]
    reset = kit.on_new_session(ending, command=command, session_id="new", transcript=messages, source="webchat")
    assert "sumacstone" not in reset.saved.path.read_text()
    assert "alderstone" in reset.reset.startup_context and "sumacstone" not in reset.reset.startup_context
    reopened = Memory.from_workspace(tmp_path, config=cfg, initialize=False)
    assert reopened.search("sumacstone")["results"] == []
    assert reopened.search("alderstone")["results"]


@pytest.mark.parametrize(("content", "expected"), [
    ([_block(""), _block("body")], "body"),
    ([_block("body"), _block(""), _block("tail")], "body\n\ntail"),
    ([_block("body <tool_call>"), _block("details</tool_call> tail")], "body  tail"),
    ([_block("start"), _block("end\u2028middle")], "start\nend\u2028middle"),
    ([_block("/reset"), _block("argument")], None),
    ([_block("answer"), {"type": "thinking", "text": "private"}], "answer"),
])
def test_one_quoted_record_after_joining_and_sanitizing(content, expected):
    projected = get_recent_session_projection_from_events(_rows({"role": "assistant", "content": content}))
    if expected is None:
        assert projected is None
    else:
        assert len(projected.content.splitlines()) == 1
        assert json.loads(projected.content.removeprefix("assistant: ")) == expected


@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("display", [None, True, False])
@pytest.mark.parametrize(("text", "prepared"), [
    ("no_REPLY", None),
    ("\ufeffNO_REPLY\t", None),
    ("NO_REPLY\nbody", "body"),
    ("NO_REPLY\nNO_REPLY\nbody", "NO_REPLY\nbody"),
    ("NO_REPLY\r\nbody", "NO_REPLY\r\nbody"),
    ("Use NO_REPLY for silence.", "Use NO_REPLY for silence."),
    ('{"action":"NO_REPLY"}', '{"action":"NO_REPLY"}'),
    ("body\nNO_REPLY", "body\nNO_REPLY"),
    ("<final>no_reply</final>", None),
    ("<final>NO_REPLY\nbody</final>", "body"),
    ("<final>body</final>", "<final>body</final>"),
    ("<think>draft</think><final>NO_REPLY</final>", None),
    ("<thinking><internal>draft</internal></thinking>\n<final>NO_REPLY\nbody</final>", "body"),
    ("<think>sample \x60</think>\x60 snippet</think><final>no_reply</final>", None),
    ("    <final>NO_REPLY</final>", "<final>NO_REPLY</final>"),
    ("prefix <final>NO_REPLY</final>", "prefix <final>NO_REPLY</final>"),
])
def test_reply_controls_apply_only_to_implicit_assistant_text(role, display, text, prepared):
    row = {"role": role, "content": text, "display": display}
    expected = text if role == "user" or display is True else prepared
    value = get_recent_session_projection_from_events(_rows(row))
    if display is False or expected is None:
        assert value is None
    else:
        assert value.content == f"{role}: {json.dumps(expected.strip(chr(0xfeff)).strip())}"


@pytest.mark.parametrize(("extra", "expected"), [
    ({"content": [_block("NO_"), _block("REPLY")]}, None),
    ({"content": [_block("NO_ "), _block("REPLY")]}, "NO_ \nREPLY"),
    ({"content": [_block("NO_REPLY"), _block("ready")]}, "ready"),
    ({"content": [_block("NO_REPLY"), {"type": "thinking"}]}, None),
    ({"content": [_block("NO_REPLY"), {"type": "image"}]}, "NO_REPLY"),
    ({"content": [_block("NO_REPLY"), {"type": "input_text", "text": "caption"}]}, "NO_REPLY"),
    ({"content": [_block("aside", "commentary"), _block("no_reply", "final_answer")]}, None),
    ({"content": [_block("aside"), _block("no_reply", "final_answer")]}, None),
    ({"content": [_block("aside"), {**_block("no_reply"), "textSignature": "{bad"}]}, "aside\nno_reply"),
    ({"content": [_block("aside"), {**_block("no_reply"), "textSignature": '{"v":true,"phase":"final_answer"}'}]},
     "aside\nno_reply"),
    ({"content": [_block("aside"), _block("reported", "final_answer")]}, "aside\nreported"),
    ({"content": "NO_REPLY", "openclawDelivery": {"mediaUrls": [" ", "post.png"]}}, "NO_REPLY"),
    ({"content": "NO_REPLY", "openclawDelivery": {"mediaUrls": [" ", None]}}, None),
    ({"content": "NO_REPLY", "__openclaw": {"media": [{"kind": "audio"}]}}, "NO_REPLY"),
    ({"content": "NO_REPLY", "__openclaw": {"media": [{"kind": "unknown"}]}}, None),
    ({"content": "NO_REPLY", "__openclaw": {"media": [{"path": "chart.png"}]}}, "NO_REPLY"),
    ({"content": "NO_REPLY\nbody", "openclawDeliveryMirror": {
        "kind": "message-tool-source-reply", "sourceTurnId": "source", "final": True}}, "NO_REPLY\nbody"),
    ({"content": "NO_REPLY\nbody", "openclawDeliveryMirror": {
        "kind": "message-tool-source-reply", "sourceTurnId": "\t", "final": True}}, "body"),
    ({"content": [_block("document")], "text": "NO_REPLY"}, None),
    ({"content": [_block("NO_REPLY")], "text": "document"}, "NO_REPLY"),
])
def test_assistant_visibility_uses_persisted_metadata_before_rendering(extra, expected):
    event = {"role": "assistant", **extra}
    result = get_recent_session_projection_from_events(_rows(event))
    if expected is None:
        assert result is None
    else:
        assert result.content == "assistant: " + json.dumps(expected)
    assert count_session_memory_messages(_rows({**event, "display": False})) == 0

@pytest.mark.parametrize("invalid", ["NaN", "Infinity", "-Infinity"])
def test_invalid_signature_cannot_reassign_a_final_phase(invalid):
    block = _block("NO_REPLY")
    block["textSignature"] = '{"v":1,"phase":"final_answer","x":' + invalid + "}"
    events = _rows({"role": "assistant", "content": [_block("Keep"), block]})
    assert get_recent_session_projection_from_events(events).content == 'assistant: "Keep\\nNO_REPLY"'


@pytest.mark.parametrize("kind", [[], {}])
def test_stored_media_uses_host_truth_values(kind):
    row = {"role": "assistant", "content": "NO_REPLY", "__openclaw": {"media": [{"kind": kind}]}}
    assert get_recent_session_projection_from_events(_rows(row)).content == 'assistant: "NO_REPLY"'


@pytest.mark.parametrize("sample", [
    r"<think>\` sample `</think>`</think>",
    "<think>``` xx `</think>`</think>",
    "<think>``` xx ``</think>``</think>",
    "<think>``nested `</think>` ``</think>",
    "<think>\r\n```\r\n</think>\r\n```\r\n</think>",
    "<think>\n\n    </think>\n\n</think>",
    "<think>`first\n</think>`</think>",
])
def test_reasoning_uses_actual_markdown_code_boundaries(sample):
    row = {"role": "assistant", "content": sample + "<final>NO_REPLY</final>"}
    assert get_recent_session_projection_from_events(_rows(row)) is None
