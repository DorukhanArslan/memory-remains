"""Cron ancestry controls from OpenClaw session-transcript-corpus-policy.ts (ba32dcf0)."""
from contextlib import closing
from itertools import permutations
import json

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.session_catalog import MemorySessionCatalog
from memory_remains.session_corpus import MemoryRemainsSessionCorpus, _cron_generated_session_keys
from memory_remains.workspace import MemoryWorkspace

CRON = "agent:main:cron:task:run:job"
A, B, C = "agent:main:a", "agent:main:b", "agent:main:c"
ORDINARY = "agent:main:ordinary"


def _cycle():
    # A's second parent establishes the cron origin after the A -> B -> A cycle.
    return {
        A: {"parentSessionKey": B, "spawnedBy": CRON},
        B: {"parentSessionKey": A},
        C: {"parentSessionKey": B},
    }


@pytest.mark.parametrize("order", list(permutations((A, B, C))))
@pytest.mark.parametrize("registered", [False, True])
def test_cycle_and_descendants_follow_either_parent_in_any_order(order, registered):
    graph = _cycle()
    entries = {key: graph[key] for key in order}
    if registered:
        entries[CRON] = {}
    entries[ORDINARY] = {}
    generated = _cron_generated_session_keys(entries)
    assert generated.intersection(entries) == set(entries) - {ORDINARY}


def test_alternate_ancestry_propagates_through_cycles_without_marking_unrelated_parents():
    bridge = "agent:main:bridge"
    graph = {
        A: {"parentSessionKey": f" {B} ", "spawnedBy": bridge},
        B: {"parentSessionKey": A, "spawnedBy": ORDINARY},
        C: {"spawnedBy": B},
        bridge: {"parentSessionKey": bridge, "spawnedBy": f" {CRON} "},
        ORDINARY: {"parentSessionKey": "agent:main:peer"},
        "agent:main:peer": {"parentSessionKey": ORDINARY},
        "agent:main:unknown": {"parentSessionKey": 123, "spawnedBy": " "},
    }
    assert _cron_generated_session_keys(graph).intersection(graph) == {A, B, C, bridge}


def test_long_parent_chain_does_not_depend_on_python_recursion_limit():
    keys = [f"agent:main:child-{i}" for i in range(2000)]
    graph = {key: {"parentSessionKey": parent} for key, parent in zip(keys, keys[1:] + [CRON])}
    assert _cron_generated_session_keys(graph).issuperset(keys)


def _event():
    return {"type": "message", "message": {
        "role": "user", "content": "Cobalt scheduling prompt", "__openclaw": {"senderIsOwner": True},
    }}


def test_file_store_excludes_cron_descendants_from_index_but_keeps_explicit_observer(tmp_path):
    corpus = MemoryRemainsSessionCorpus(tmp_path)
    corpus.sessions_dir.mkdir(parents=True)
    entries = {**_cycle(), ORDINARY: {}}
    for key, entry in entries.items():
        name = key.split(":")[-1] + ".jsonl"
        entry["sessionFile"] = name
        (corpus.sessions_dir / name).write_text(json.dumps(_event()) + "\n", encoding="utf-8")
    (corpus.sessions_dir / "sessions.json").write_text(json.dumps(entries), encoding="utf-8")

    files = {item.session_key: item for item in corpus.discover_files()}
    assert {key for key, item in files.items() if item.generated_by_cron_run} == {A, B, C}
    observed = []
    entry = corpus.read_index_entry(
        files[C], on_transcript_message=lambda message, _: observed.append(message),
    )
    assert entry.content == ""
    assert observed == [_event()["message"]]
    workspace = MemoryWorkspace(tmp_path, openclaw_state_dir=tmp_path, index_sources=["sessions"])
    assert [f.rel_path for f in workspace.discover_indexable_files()] == ["sessions/main/ordinary.jsonl"]


def _search(store):
    return {hit.path for hit in store.search("cobalt", min_score=0, sources={"sessions"})}


@pytest.mark.parametrize("refresh", ["full", "sessions", "paths"])
def test_metadata_change_retires_existing_cron_rows_and_preserves_transcripts(tmp_path, refresh):
    directory = tmp_path / "agents/main/sessions"
    directory.mkdir(parents=True)
    catalog = MemorySessionCatalog(tmp_path / "catalog.sqlite", store_path=directory / "sessions.json",
                                   clock_ms=lambda: 1000)
    corpus = MemoryRemainsSessionCorpus(tmp_path, catalog=catalog)
    entries = {**_cycle(), ORDINARY: {}}
    entries[A].pop("spawnedBy")
    for key, metadata in entries.items():
        identity = key.split(":")[-1]
        catalog.upsert_session(key, {"sessionId": identity, "updatedAt": 100, **metadata})
        catalog.append_events(identity, [_event()])
    archive = directory / "prior.jsonl.reset.2027-03-12T00-00-00.000Z"
    archive.write_text(json.dumps(_event()) + "\n", encoding="utf-8")
    catalog.record_archive(archive.name, "b", session_key=B, path=archive)
    workspace = MemoryWorkspace(tmp_path, session_catalog=catalog, index_sources=["sessions"])
    flags = FeatureFlags(vector_search=False, mmr=False, temporal_decay=False)
    config = MemoryConfig(tmp_path, flags=flags)
    store = SQLiteMemoryStore(config, None)
    store.reindex(workspace)
    ordinary = {"sessions/main/ordinary.jsonl"}
    linked = {f"sessions/main/{name}.jsonl" for name in "abc"} | {f"sessions/main/{archive.name}"}
    assert _search(store) == ordinary | linked

    # Only the ancestor metadata changes. The descendants and archive keep their bytes.
    catalog.upsert_session(A, {"sessionId": "a", "updatedAt": 100, **_cycle()[A]})
    if refresh == "full":
        store.reindex(workspace)
    else:
        paths = linked if refresh == "paths" else None
        store.reindex_sources(workspace, sources={"sessions"}, paths=paths)
    reopened = SQLiteMemoryStore(config, None)
    assert _search(store) == _search(reopened) == ordinary
    with closing(reopened.connect()) as db:
        assert {row[0] for row in db.execute("SELECT path FROM chunks")} == ordinary
    assert {row["sessionId"] for row in corpus.discover_admitted_entries()} == {"ordinary"}
    assert {row["sessionId"] for row in corpus.discover_entries()} == {"a", "b", "c", "ordinary"}
    assert catalog.read_transcript("c", session_key=C).events[0]["message"] == _event()["message"]
    assert json.loads(archive.read_text(encoding="utf-8")) == _event()

    # A targeted incremental update must not republish a cron descendant.
    catalog.append_events("c", [_event()])
    reopened.reindex_sources(workspace, sources={"sessions"}, paths={"sessions/main/c.jsonl"})
    assert _search(reopened) == ordinary

    # A later metadata correction must admit the original content again.
    catalog.upsert_session(A, {"sessionId": "a", "updatedAt": 100, "parentSessionKey": B})
    reopened.reindex_sources(workspace, sources={"sessions"})
    assert _search(SQLiteMemoryStore(config, None)) == ordinary | linked
