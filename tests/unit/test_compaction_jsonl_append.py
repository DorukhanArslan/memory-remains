"""Session-file tool result recovery must leave a complete, readable branch on disk."""

import json
import re

import pytest

from memory_remains import preemptive_compaction as compaction


def messages(separator):
    tool = {
        "role": "toolResult",
        "toolCallId": "call_1",
        "toolName": "read",
        "content": [{"type": "text", "text": "alpha bravo " * 500}],
    }
    return [
        {
            "id": "a",
            "parentId": None,
            "type": "message",
            "message": {"role": "user", "content": "start"},
        },
        {"id": "b", "parentId": "a", "type": "message", "message": tool},
        {
            "id": "c",
            "parentId": "b",
            "type": "message",
            "message": {"role": "user", "content": f"before{separator}after"},
        },
    ]


def encoded(rows, newline=b"\n"):
    return newline.join(json.dumps(row, ensure_ascii=False).encode() for row in rows)


def recover(path):
    return compaction.truncate_oversized_tool_results_in_session_file(
        path, context_window_tokens=128_000, max_chars_override=120
    )


@pytest.mark.parametrize("separator", [" ", "\u0085", "\u2028", "\u2029"])
@pytest.mark.parametrize("newline", [b"\n", b"\r\n", b"\r"])
@pytest.mark.parametrize("terminated", [True, False])
def test_append_preserves_original_rows_and_reopened_branch(
    tmp_path, separator, newline, terminated
):
    path = tmp_path / "session.jsonl"
    original = messages(separator)
    source = encoded(original, newline) + (newline if terminated else b"")
    path.write_bytes(source)

    assert recover(path).truncated
    raw = path.read_bytes()
    assert raw.startswith(source)
    rows = [json.loads(line) for line in raw.split(newline) if line]
    assert rows[:3] == original
    assert len(rows) == 5
    compacted, tail = rows[3:]
    assert tail["message"] == original[-1]["message"]
    assert tail["parentId"] == compacted["id"] and compacted["parentId"] == original[0]["id"]
    assert len(compacted["message"]["content"][0]["text"]) <= 120
    assert not recover(path).truncated
    assert path.read_bytes() == raw


@pytest.mark.parametrize("tail", [b"   ", b"\t", b"\r\n  "])
def test_mixed_newlines_and_trailing_whitespace(tmp_path, tail):
    path = tmp_path / "session.jsonl"
    rows = messages("\u2028")
    raw = encoded(rows[:2], b"\n") + b"\r\n" + encoded(rows[2:]) + tail
    path.write_bytes(raw)
    assert recover(path).truncated
    result = path.read_bytes()
    assert result.startswith(raw)
    records = [json.loads(line) for line in re.split(rb"\r\n|\r|\n", result) if line.strip()]
    assert records[:3] == rows and records[-1]["message"] == rows[-1]["message"]
    assert len(records) == 5


@pytest.mark.parametrize("corrupt", [b"\xff", b'{"id":"\xc3"}', b'{"id":', b"[]", b'{"v":NaN}'])
@pytest.mark.parametrize("position", [0, 2, 3])
def test_refuse_unreadable_records_before_append(tmp_path, corrupt, position):
    path = tmp_path / "session.jsonl"
    rows = [encoded([row]) for row in messages(" ")]
    rows.insert(position, corrupt)
    original = b"\n".join(rows)
    path.write_bytes(original)
    result = recover(path)
    assert not result.truncated and result.truncated_count == 0 and result.reason
    assert path.read_bytes() == original


@pytest.mark.parametrize("operation", ["append", "replace", "remove"])
def test_stale_plan_does_not_override_a_later_turn(tmp_path, monkeypatch, operation):
    path = tmp_path / "session.jsonl"
    source = encoded(messages(" ")) + b"\n"
    path.write_bytes(source)
    extra = (
        b'{"type":"message","id":"d","parentId":"c","message":{"role":"user","content":"new"}}\n'
    )
    expected = {"append": source + extra, "replace": source.replace(b"start", b"other")}.get(
        operation
    )
    plan = compaction.build_tool_result_replacement_plan

    def update_during_planning(**kwargs):
        result = plan(**kwargs)
        if operation == "remove":
            path.unlink()
        else:
            path.write_bytes(expected)
        return result

    monkeypatch.setattr(compaction, "build_tool_result_replacement_plan", update_during_planning)
    result = recover(path)
    assert not result.truncated and result.reason
    if operation == "remove":
        assert not path.exists()
    else:
        assert path.read_bytes() == expected


def test_two_recoveries_of_the_same_leaf_publish_one_replacement(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "session.jsonl"
    original = messages(" ")
    path.write_bytes(encoded(original) + b"\n")
    plan = compaction.build_tool_result_replacement_plan
    ready = Barrier(2, timeout=5)

    def wait_for_second_reader(**kwargs):
        result = plan(**kwargs)
        ready.wait()
        return result

    monkeypatch.setattr(compaction, "build_tool_result_replacement_plan", wait_for_second_reader)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(recover, (path, path)))
    assert sorted(r.truncated for r in results) == [False, True]
    rows = [json.loads(line) for line in path.read_bytes().split(b"\n") if line]
    assert rows[:3] == original
    assert len(rows) == 5 and rows[-1]["message"] == original[2]["message"]


@pytest.mark.parametrize("replace", [True, False])
def test_identical_content_requires_the_original_file(tmp_path, monkeypatch, replace):
    path = tmp_path / "session.jsonl"
    source = encoded(messages(" ")) + b"\n"
    path.write_bytes(source)
    plan = compaction.build_tool_result_replacement_plan

    def reopen_during_planning(**kwargs):
        result = plan(**kwargs)
        if replace:
            replacement = tmp_path / "new.jsonl"
            replacement.write_bytes(source)
            replacement.replace(path)
        assert path.read_bytes() == source
        return result

    monkeypatch.setattr(compaction, "build_tool_result_replacement_plan", reopen_during_planning)
    result = recover(path)
    if replace:
        assert not result.truncated and result.truncated_count == 0 and result.reason
        assert path.read_bytes() == source
    else:
        assert result.truncated and result.truncated_count == 1
        assert path.read_bytes().startswith(source) and len(path.read_bytes()) > len(source)
