"""Application records keep the host's references separate from Markdown search."""

from contextlib import closing
from dataclasses import FrozenInstanceError
import sqlite3

import pytest

from memory_remains.application.records import RecordStore


def test_reads_and_missing_removal_do_not_create_a_workspace(tmp_path):
    root = tmp_path / "absent"
    store = RecordStore(root)
    assert store.get("turn-1") is None
    assert store.recent() == []
    assert store.search("savings") == []
    assert not store.remove("turn-1")
    assert not root.exists()


def test_records_survive_reopen_and_stay_in_one_subject(tmp_path):
    root = tmp_path / "alpha?#"
    metadata = {"source": {"name": "project"}, "tags": ["one", 2, None], "confirmed": True}
    record = RecordStore(root).remember(
        "My savings goal is Snowdrop.",
        reference_id="turn:7/42",
        session_id="session:7",
        metadata=metadata,
    )
    metadata["tags"].append(3)
    assert record.reference_id == "turn:7/42"
    assert record.text == "My savings goal is Snowdrop."
    assert record.session_id == "session:7"
    assert record.score == 0.0
    record.metadata["tags"].append("changed")
    assert record.metadata["tags"] == ["one", 2, None]
    with pytest.raises(FrozenInstanceError):
        record.text = "replacement"
    with pytest.raises(TypeError):
        record.metadata["source"] = "elsewhere"
    assert RecordStore(root).get("turn:7/42") == record
    assert RecordStore(tmp_path / "beta").get("turn:7/42") is None
    assert list(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) == [
        ".application/records.sqlite3"
    ]


def test_search_ranks_records_individually_outside_the_recent_window(tmp_path):
    store = RecordStore(tmp_path)
    store.remember("My savings goal is Snowdrop.", reference_id="first", session_id="one")
    for n in range(12):
        store.remember("I read daily.", reference_id=str(n), session_id="two")
    store.remember("My goal is to run a marathon.", reference_id="last", session_id="three")

    assert [r.reference_id for r in store.recent()] == ["last", "11", "10", "9", "8", "7"]
    assert [r.reference_id for r in store.recent(limit=14)][-1] == "first"
    hits = store.search("What is my savings goal?")
    assert [r.reference_id for r in hits] == ["first", "last"]
    assert hits[0].score > hits[1].score > 0
    assert hits[0].text == "My savings goal is Snowdrop."
    assert hits[0].session_id == "one"
    assert hits[:1] == RecordStore(tmp_path).search("What is my savings goal?", limit=1)
    assert [r.reference_id for r in store.search("daily", limit=2)] == ["11", "10"]


def test_retry_preserves_recency_edit_reindexes_and_removal_is_idempotent(tmp_path):
    store = RecordStore(tmp_path)
    original = store.remember("Blue", reference_id="a", session_id="one", metadata={"z": 1, "a": 2})
    other = store.remember("Yellow", reference_id="b", session_id="two")
    assert (
        store.remember("Blue", reference_id="a", session_id="one", metadata={"a": 2, "z": 1})
        == original
    )
    assert store.recent() == [other, original]
    changed = store.remember("Green", reference_id="a", session_id="three")
    assert store.recent() == [changed, other]
    assert store.search("blue") == []
    assert store.search("green")[0].reference_id == "a"
    assert store.remove("a") is True
    assert store.remove("a") is False
    assert RecordStore(tmp_path).get("a") is None
    assert store.search("green") == []
    assert store.recent() == [other]


def test_search_treats_syntax_as_data_and_only_indexes_the_text(tmp_path):
    store = RecordStore(tmp_path)
    record = store.remember(
        "The telescope is ready.",
        reference_id="external' OR 1=1 --",
        session_id="hidden",
        metadata={"tag": "purple"},
    )
    assert store.get(record.reference_id) == record
    assert store.search("external hidden purple") == []
    assert store.search('telescope") OR (missing*: "')[0].reference_id == record.reference_id
    assert store.search('"; DROP TABLE records; --') == []
    assert store.search("...!?") == []
    assert store.search("") == []
    assert store.search("telescope", limit=0) == []
    assert store.recent(limit=0) == []
    assert store.get(record.reference_id) == record


@pytest.mark.parametrize("limit", [-1, True, 1.5, 2**64])
def test_bad_limits_never_become_unbounded_reads(tmp_path, limit):
    store = RecordStore(tmp_path)
    with pytest.raises(ValueError):
        store.search("alpha", limit=limit)
    with pytest.raises(ValueError):
        store.recent(limit=limit)


@pytest.mark.parametrize(
    "overrides",
    [
        {"reference_id": " "},
        {"reference_id": "bad\x00id"},
        {"session_id": " "},
        {"session_id": "agent:main:dashboard:incognito-secret"},
        {"session_id": "dashboard:incognito-example"},
        {"session_id": " SUBAGENT:INCOGNITO-OTHER "},
        {"text": "\n "},
        {"text": "bad\x00text"},
        {"metadata": [1, 2]},
        {"metadata": {"key": object()}},
        {"metadata": {"key": float("nan")}},
        {"metadata": {"key": {2: "value"}}},
    ],
)
def test_invalid_or_private_writes_leave_nothing_behind(tmp_path, overrides):
    store = RecordStore(tmp_path)
    fields = dict(text="Blue", reference_id="one", session_id="s")
    with pytest.raises(ValueError):
        store.remember(**{**fields, **overrides})
    assert not (tmp_path / ".application").exists()


@pytest.mark.parametrize("link", ["subject", "directory", "database", "hardlink", "journal"])
def test_refuses_linked_sidecars_on_every_access(tmp_path, link):
    root = tmp_path / "subject"
    other = tmp_path / "other"
    RecordStore(other).remember("Other data", reference_id="ref", session_id="s")
    store = RecordStore(root)
    folder = root / ".application"
    external = other / ".application" / "records.sqlite3"
    target = folder / external.name
    if link == "subject":
        root.symlink_to(other, target_is_directory=True)
    elif link == "directory":
        root.mkdir()
        folder.symlink_to(external.parent, target_is_directory=True)
    else:
        folder.mkdir(parents=True)
        if link == "hardlink":
            target.hardlink_to(external)
        elif link == "journal":
            target.with_suffix(".sqlite3-journal").symlink_to(external)
        else:
            target.symlink_to(external)
    before = external.read_bytes()
    with pytest.raises(ValueError):
        store.get("ref")
    with pytest.raises(ValueError):
        store.remember("Edited", reference_id="ref", session_id="s")
    with pytest.raises(ValueError):
        store.remove("ref")
    assert external.read_bytes() == before


def test_unpublished_schema_is_an_empty_snapshot(tmp_path):
    path = tmp_path / ".application" / "records.sqlite3"
    path.parent.mkdir()
    store = RecordStore(tmp_path)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE records(seq INTEGER PRIMARY KEY)")
        assert store.get("first") is None
        assert store.recent() == []
        assert store.search("first") == []


@pytest.mark.parametrize("edit", [False, True])
def test_writes_compact_obsolete_terms_before_a_snapshot(tmp_path, edit):
    store = RecordStore(tmp_path)
    store.remember("A saved uniquez6a4 token.", reference_id="ref", session_id="s")
    path = tmp_path / ".application" / "records.sqlite3"
    assert b"uniquez6a4" in path.read_bytes()
    if edit:
        store.remember("Another token.", reference_id="ref", session_id="s")
    else:
        assert store.remove("ref")
    # A check on this SQLite file, not a guarantee about backups or disk blocks.
    assert b"uniquez6a4" not in path.read_bytes()


def test_search_uses_content_words_even_when_common_words_dominate(tmp_path):
    store = RecordStore(tmp_path)
    store.remember("Savings target Snowdrop", reference_id="ref", session_id="s")
    store.remember("It was the one you told me about.", reference_id="recent", session_id="s")
    hits = store.search("Can you tell me what the name of my savings target was?")
    assert [record.reference_id for record in hits] == ["ref"]


def test_short_identifiers_survive_without_matching_filler_words(tmp_path):
    store = RecordStore(tmp_path)
    store.remember("My savings goal is Snowdrop.", reference_id="one", session_id="s")
    store.remember("AI team, room 42", reference_id="two", session_id="s")
    assert store.search("What is it?") == []
    for query in ("What is AI?", "42"):
        assert [record.reference_id for record in store.search(query)] == ["two"]
