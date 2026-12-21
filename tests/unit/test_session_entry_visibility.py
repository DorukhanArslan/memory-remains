"""Export visibility affects rendered memory without removing original transcript events."""

import json

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_entry import build_session_entry, parse_jsonl_records
from memory_remains.workspace import MemoryWorkspace

_OWNER = {"__openclaw": {"senderIsOwner": True}}
_WAKE = {"provenance": {"kind": "internal_system", "sourceTool": "exec"}}
_TIME = 1_800_000_000_000


def _event(role, text, number, **fields):
    return {
        "type": "message",
        "message": {"role": role, "content": text, "timestamp": _TIME + number, **fields},
    }


@pytest.mark.parametrize("source", ["events", "records"])
@pytest.mark.parametrize(
    "role,fields,visible,reply_origin",
    [
        ("user", {"display": False}, False, "untrusted"),
        ("assistant", {"display": False}, False, "agent"),
        ("user", {"display": True}, True, "untrusted"),
        ("assistant", {"display": True}, True, "agent"),
        ("user", _WAKE, False, "system"),
        ("assistant", _WAKE, True, "agent"),
        ("user", {**_WAKE, "display": True, **_OWNER}, False, "system"),
        ("user", {"display": False, **_OWNER}, False, "agent"),
        ("user", {"display": 0}, True, "untrusted"),
        ("assistant", {"display": None}, True, "agent"),
        (
            "user",
            {"provenance": {"kind": "external_user", "sourceTool": "exec"}},
            True,
            "untrusted",
        ),
    ],
)
def test_export_visibility_preserves_turn_origin_and_observer(
    source, role, fields, visible, reply_origin
):
    events = [
        _event("user", "Opening", 1, **_OWNER),
        _event(role, "Sample", 2, **fields),
        _event("assistant", "Follow-up", 3),
    ]
    if source == "events":
        inputs = {"events": events}
        positions = [1, 2, 3]
    else:
        inputs = {"records": parse_jsonl_records("\n\n".join(map(json.dumps, events)))}
        positions = [1, 3, 5]
    observed = []
    redacted = []

    def redact(text):
        redacted.append(text)
        return text

    entry = build_session_entry(
        **inputs,
        on_transcript_message=lambda msg, stamp: observed.append((msg["content"], stamp)),
        redact_text=redact,
    )
    assert observed == [("Opening", _TIME + 1), ("Sample", _TIME + 2), ("Follow-up", _TIME + 3)]
    assert redacted == (["Opening", "Sample", "Follow-up"] if visible else ["Opening", "Follow-up"])
    lines = ["User: Opening", "Assistant: Follow-up"]
    if visible:
        lines.insert(1, f"{role.title()}: Sample")
    assert entry.content == "\n".join(lines)
    assert entry.line_map == (positions if visible else positions[::2])
    assert entry.message_timestamps_ms == [ts for text, ts in observed if text in redacted]
    assert entry.line_provenance[-1]["originClass"] == reply_origin


@pytest.mark.parametrize("tool", ["heartbeat", "memory_search", "memory_get"])
def test_hidden_internal_turn_still_excludes_its_reply_and_ends_on_the_next_user(tool):
    entry = build_session_entry(
        [
            _event(
                "user",
                "Runtime",
                1,
                display=False,
                provenance={"kind": "internal_system", "sourceTool": tool},
            ),
            _event("assistant", "Internal reply", 2),
            _event("user", "Ordinary", 3, **_OWNER),
            _event("assistant", "Visible reply", 4),
        ]
    )
    assert entry.content == "User: Ordinary\nAssistant: Visible reply"
    assert entry.line_map == [3, 4]
    assert [line["originClass"] for line in entry.line_provenance] == ["owner", "agent"]


@pytest.mark.parametrize("source", ["sqlite", "archive"])
@pytest.mark.parametrize(
    "role,fields",
    [
        ("user", {"display": False}),
        ("assistant", {"display": False}),
        ("user", _WAKE),
    ],
)
def test_reindex_drops_newly_suppressed_text_but_preserves_raw_history(
    tmp_path, source, role, fields
):
    path = tmp_path / "state/agents/main/sessions/sessions.json"
    path.parent.mkdir(parents=True)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", store_path=path)
    archive = path.with_name("s1.jsonl.reset.2027-03-12T00-00-00.000Z")
    key = "agent:main:main"
    if source == "sqlite":
        catalog.upsert_session(key, {"sessionId": "s1", "updatedAt": _TIME})
    else:
        catalog.record_archive(archive.name, "s1", session_key=key, path=archive)

    root = tmp_path / "workspace"
    root.mkdir()
    workspace = MemoryWorkspace(root, session_catalog=catalog, index_sources=["sessions"])
    config = MemoryConfig(
        root, flags=FeatureFlags(vector_search=False, mmr=False, temporal_decay=False)
    )
    store = SQLiteMemoryStore(config, None)
    events = [
        _event("user", "Pineforest", 1, **_OWNER),
        _event(role, "Lakeshore", 2),
        _event("assistant", "Hilltop", 3),
    ]

    def publish():
        if source == "sqlite":
            catalog.replace_events("s1", events)
        else:
            archive.write_text("\n".join(map(json.dumps, events)))
        store.reindex(workspace)

    publish()
    assert store.search("lakeshore", min_score=0, sources={"sessions"})
    events[1]["message"].update(fields)
    publish()
    reopened = SQLiteMemoryStore(config, None)
    assert not reopened.search("lakeshore", min_score=0, sources={"sessions"})
    assert reopened.search("pineforest", min_score=0, sources={"sessions"})
    assert reopened.search("hilltop", min_score=0, sources={"sessions"})
    if source == "sqlite":
        assert catalog.read_transcript("s1").events == tuple(events)
    else:
        assert list(map(json.loads, archive.read_text().splitlines())) == events


def test_hidden_text_is_absent_from_the_fingerprint_but_its_turn_origin_still_matters():
    user = _event("user", "Initial", 1, display=False)
    reply = _event("assistant", "Visible", 2)
    first = build_session_entry([user, reply])
    user["message"]["content"] = "Replacement"
    changed_text = build_session_entry([user, reply])
    assert first.content == changed_text.content == "Assistant: Visible"
    assert first.hash == changed_text.hash
    user["message"].update(_OWNER)
    trusted = build_session_entry([user, reply])
    assert trusted.content == first.content
    assert trusted.hash != first.hash
    assert trusted.line_provenance[0]["originClass"] == "agent"
    reply["message"]["__openclaw"] = {"turnTainted": True}
    assert build_session_entry([user, reply]).hash == first.hash
