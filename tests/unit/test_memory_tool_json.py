"""Exact text and original details in the built-in memory tools' jsonResult envelope."""

import json
from copy import deepcopy

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.supplements import (
    RegisteredMemoryCorpusSupplement,
    StaticMemoryCorpusSupplement,
)
from memory_remains.tools.get_factory import create_memory_get_tool, serialize_get_tool_result
from memory_remains.tools.search_factory import serialize_search_tool_result


@pytest.mark.parametrize(
    "args",
    [
        {"path": "MEMORY.md"},
        {"path": "MEMORY.md", "lines": 1},
        {"path": "memory/other.md"},
        {"path": "memo.md", "corpus": "wiki"},
        {"path": "MEMORY.md", "corpus": "all"},
        {"path": "other.txt"},
    ],
    ids=["read", "range", "missing", "wiki", "all", "invalid"],
)
def test_get_returns_compact_json_for_success_partial_and_error(tmp_path, args):
    (tmp_path / "MEMORY.md").write_text("Tea 🍵\nSecond line\n", encoding="utf-8")
    supplement = RegisteredMemoryCorpusSupplement(
        "wiki",
        StaticMemoryCorpusSupplement([]),
        reader=lambda **_: {"path": "memo.md", "content": "Tea 🌱", "extra": {"ok": True}},
    )
    result = create_memory_get_tool(MemoryConfig(tmp_path), supplements=[supplement]).execute(
        "id", args
    )
    expected = json.dumps(result["details"], ensure_ascii=False, separators=(",", ":"))
    assert result["content"] == [{"type": "text", "text": expected}]


@pytest.fixture(
    params=[serialize_get_tool_result, serialize_search_tool_result], ids=["get", "search"]
)
def serialize(request):
    return request.param


@pytest.mark.parametrize(
    ("payload", "text"),
    [
        ({}, "{}"),
        ({"results": [{"score": 9.99999000001e-7}]}, '{"results":[{"score":9.99999000001e-7}]}'),
        ({"score": 1.0}, '{"score":1}'),
        ({"score": -0.0}, '{"score":0}'),
        ({"scores": [1e-6, 1e21, 5e-324]}, '{"scores":[0.000001,1e+21,5e-324]}'),
        ({"z": 0, "2": "two", "1": "one", "01": True}, '{"1":"one","2":"two","z":0,"01":true}'),
        (
            {"meta": {"7\n": 0, "4294967295": 1, "4294967294": 2}},
            '{"meta":{"4294967294":2,"7\\n":0,"4294967295":1}}',
        ),
        ({"text": '🚀\n"quoted"\t'}, '{"text":"🚀\\n\\"quoted\\"\\t"}'),
        ({"text": "\ud800"}, '{"text":"\\ud800"}'),
        ({"__proto__": {"constructor": "literal"}}, '{"__proto__":{"constructor":"literal"}}'),
    ],
)
def test_json_result_matches_javascript_text_without_mutating_details(serialize, payload, text):
    before = deepcopy(payload)
    result = serialize(payload)
    assert result["details"] is payload
    assert payload == before
    assert result["content"] == [{"type": "text", "text": text}]
    assert json.loads(text) == payload


def test_non_finite_metadata_is_null_in_text_only(serialize):
    payload = {"scores": [float("nan"), float("inf"), float("-inf")]}
    result = serialize(payload)
    assert result["details"] is payload
    assert result["content"][0]["text"] == '{"scores":[null,null,null]}'


def test_python_metadata_retains_legacy_json_encodings_and_errors(serialize):
    payload = {"meta": {3: ("x",), "empty": ()}}
    result = serialize(payload)
    assert result["details"] is payload
    assert result["content"][0]["text"] == '{"meta":{"3":["x"],"empty":[]}}'
    assert serialize({"tuple": (1.0, (), 1e-7)})["content"][0]["text"] == '{"tuple":[1,[],1e-7]}'
    assert serialize({7: float("inf")})["content"][0]["text"] == '{"7":null}'
    with pytest.raises(TypeError):
        serialize({"unsupported": set()})
    circular = {}
    circular["self"] = circular
    with pytest.raises(ValueError, match="Circular"):
        serialize(circular)


def test_only_tool_text_uses_the_model_number_range(serialize):
    values = [2**53 - 1, 2**53 + 1, -(2**53 + 1), 10**21, 10**400]
    original = list(values)
    payload = {"values": values}
    result = serialize(payload)
    assert result["details"] is payload
    assert result["details"]["values"] is values
    assert values == original and all(type(value) is int for value in values)
    assert result["content"][0]["text"] == (
        '{"values":[9007199254740991,9007199254740992,-9007199254740992,1e+21,null]}'
    )


def test_numeric_metadata_uses_number_values_without_custom_formatting(serialize):
    class Count(int):
        def __str__(self):
            return "37 objects"

    class Rate(float):
        def __repr__(self):
            return "a quarter"

        def __abs__(self):
            return self

    count, rate = Count(37), Rate(0.25)
    result = serialize({"meta": [count, rate]})
    assert result["details"]["meta"][0] is count
    assert result["details"]["meta"][1] is rate
    assert result["content"][0]["text"] == '{"meta":[37,0.25]}'
