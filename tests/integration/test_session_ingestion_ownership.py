"""Live transcript admission and the ordering of Forget against corpus publication."""

from dataclasses import replace
import json
import os
from pathlib import Path

import pytest

from memory_remains import MemoryConfig
from memory_remains.consolidation import session_ingestion as ingestion
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.store import read_recall_store, recall_store_path

NOW = 1_797_076_800_000
PRIVATE = "The private blueglen meeting moved to a different location."
RETAINED = "The public hazelwood meeting is still on the schedule."


@pytest.fixture(params=["file", "sqlite"])
def mode(request):
    return request.param


def _source(root, mode, *, agent="main", session="target", text=PRIVATE):
    file = root / "agents" / agent / "sessions" / f"{session}.jsonl"
    file.parent.mkdir(parents=True, exist_ok=True)
    message = {"role": "user", "timestamp": NOW - 1_000, "content": text}
    file.write_text(json.dumps({"type": "message", "message": message}) + "\n", encoding="utf-8")
    return ingestion.SessionCorpusEntry(
        agent, session, str(file), session_key=f"agent:{agent}:direct:room", transcript_source=mode,
    )


def _ingest(root, entries, ledger, *, agent="main", events=None, metadata=None, redact=None):
    return ingestion.ingest_session_transcript_signals(
        config=MemoryConfig(root), agent_ids=[agent], now_ms=NOW, timezone="UTC", lookback_days=7,
        corpus_entries=entries if callable(entries) else lambda _: entries, origins=ledger,
        admission_policy=ingestion.SessionAdmissionPolicy(channels=("private",)),
        load_session_metadata=metadata, redact_text=redact, on_event=events.append if events is not None else None,
    )


def _body(root):
    folder = root / "memory/.dreams/session-corpus"
    return "".join(path.read_text(encoding="utf-8") for path in folder.glob("*.txt"))


def _records(root):
    return list(read_recall_store(recall_store_path(root), NOW)["entries"].values())


@pytest.mark.parametrize("conflict", [
    "agent", "other-forgotten", "key", "directory", "alias", "other-ledger",
    "missing-key-owner", "empty-key-tail", "punctuation", "other-store",
])
def test_contradictory_host_rows_never_reach_the_reader(tmp_path, mode, conflict, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
    entry = _source(tmp_path, mode)
    owner = "main"
    if conflict in {"agent", "other-forgotten"}:
        entry = _source(tmp_path, mode, agent="other")
        if conflict == "other-forgotten":
            ledger.record_session_tombstones("other", ["target"])
    elif conflict == "key":
        entry = replace(entry, session_key=" AGENT:other:direct:room ")
    elif conflict in {"directory", "alias"}:
        other = _source(tmp_path, mode, agent="other")
        if conflict == "alias":
            link = tmp_path / "export.jsonl"
            link.symlink_to(other.session_file)
            entry = replace(entry, session_file=str(link))
        else:
            entry = replace(entry, session_file=other.session_file)
    elif conflict == "other-ledger":
        entry = replace(entry, agent_id=" MAIN ")
        ledger.record_session_tombstones(" MAIN ", ["target"])
    elif conflict == "other-store":
        store = tmp_path / "agents/other/sessions/sessions.json"
        entry = replace(entry, store_path=str(store))
    elif conflict == "missing-key-owner":
        entry = replace(entry, session_key="agent::direct:room")
    elif conflict == "empty-key-tail":
        entry = replace(entry, session_key="agent:main:")
    else:
        owner = "team-a"
        entry = _source(tmp_path, mode, agent="team.a")
    metadata, builds, events = [], [], []
    build = ingestion.build_session_file_entry

    def observe(source, **kwargs):
        builds.append(source)
        return build(source, **kwargs)

    monkeypatch.setattr(ingestion, "build_session_file_entry", observe)
    result = _ingest(root, [entry], ledger, agent=owner, events=events, metadata=lambda *args: metadata.append(args))
    assert not builds and not metadata
    assert not result.batches and not result.changed
    assert not _body(root) and not _records(root) and not ledger.list(entry.agent_id)
    assert not events and not result.next_state.files and not result.next_state.seen_messages


@pytest.mark.parametrize("key", [None, "direct:room", " AGENT:Main:direct:room ", "agent: MAIN :main"])
def test_authorized_host_exports_keep_opaque_names_and_local_keys(tmp_path, mode, key):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    source = _source(tmp_path, mode, agent=" MAIN ", session="Target", text=RETAINED)
    exported = tmp_path / "host-export.jsonl"
    Path(source.session_file).rename(exported)
    source = replace(source, session_file=str(exported), session_key=key)
    ledger.record_session_tombstones("main", ["target"])
    result = _ingest(tmp_path, [source], ledger)
    assert len(result.batches) == 1 and RETAINED in _body(tmp_path)
    assert len(_records(tmp_path)) == 1
    assert [row.session_id for row in ledger.list(" MAIN ")] == ["Target"]
    assert not _ingest(tmp_path, [source], ledger).batches
    assert _body(tmp_path).count(RETAINED) == 1


@pytest.mark.parametrize("stage", ["before", "enumerate", "metadata", "redaction", "publication"])
def test_marker_before_publication_omits_only_its_source(tmp_path, mode, stage, monkeypatch):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    target = _source(tmp_path, mode)
    control = _source(tmp_path, mode, session="control", text=RETAINED)
    events, reads = [], []
    build = ingestion.build_session_file_entry

    def mark():
        ledger.record_session_tombstones(" MAIN ", ["target"])

    def observe(source, **kwargs):
        reads.append(source.session_origin["sessionId"])
        return build(source, **kwargs)

    def entries(agent):
        assert agent == "main"
        if stage == "enumerate":
            mark()
        return [target, control]

    def metadata(origin, _):
        if origin["sessionId"] == "target" and stage == "metadata":
            mark()
        return {"channel": "allowed"}

    def redact(text):
        if PRIVATE in text and stage == "redaction":
            mark()
        return text

    if stage == "before":
        mark()
    if stage == "publication":
        guard = ledger.guard_session_publication
        other = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")

        def mark_before_guard(agents):
            other.record_session_tombstones("main", ["target"])
            return guard(agents)

        monkeypatch.setattr(ledger, "guard_session_publication", mark_before_guard)
    monkeypatch.setattr(ingestion, "build_session_file_entry", observe)
    result = _ingest(tmp_path, entries, ledger, events=events, metadata=metadata, redact=redact)
    assert ledger.list_session_tombstones("main")
    assert _body(tmp_path).count(RETAINED) == 1 and PRIVATE not in _body(tmp_path)
    if stage in {"before", "enumerate", "metadata"}:
        assert reads == ["control"]
    assert [row.session_id for row in ledger.list("main")] == ["control"]
    rows = _records(tmp_path)
    assert len(rows) == 1 and RETAINED in rows[0]["snippet"] and rows[0]["startLine"] == 1
    assert [row["startLine"] for event in events for row in event["results"]] == [1]
    assert len(result.batches) == 1 and len(result.batches[0].results) == 1
    source = ingestion.session_ingestion_source_from_corpus(target)
    assert result.next_state.files[source.state_key].excluded_reason == "forgotten"
    assert source.scope not in result.next_state.seen_messages
    assert not _ingest(tmp_path, [target, control], ledger).batches
    assert _body(tmp_path).count(RETAINED) == 1 and PRIVATE not in _body(tmp_path)


def test_shared_roster_omits_a_misrouted_copy_but_keeps_its_own_session(tmp_path, mode):
    main = _source(tmp_path, mode, text=RETAINED)
    other = _source(tmp_path, mode, agent="other")
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
    ledger.record_session_tombstones("other", ["target"])
    result = ingestion.ingest_session_transcript_signals(
        config=MemoryConfig(tmp_path), agent_ids=["main", "other"], now_ms=NOW, timezone="UTC",
        lookback_days=7, corpus_entries=lambda agent: [other, main] if agent == "main" else [other],
        origins=ledger,
    )
    assert _body(tmp_path).count(RETAINED) == 1 and PRIVATE not in _body(tmp_path)
    assert len(result.batches) == 1 and len(result.batches[0].results) == 1
    assert [row.session_id for row in ledger.list("main")] == ["target"]
    assert not ledger.list("other")


@pytest.mark.parametrize("stage", ["metadata", "fingerprint"])
def test_live_export_cannot_switch_to_another_owner_before_the_read(tmp_path, mode, stage, monkeypatch):
    first = _source(tmp_path, mode, text=RETAINED)
    other = _source(tmp_path, mode, agent="other")
    alias = tmp_path / "current.jsonl"
    alias.symlink_to(first.session_file)
    source = replace(first, session_file=str(alias))
    fingerprint = ingestion._stat_fingerprint
    callbacks = []

    def switch():
        replacement = tmp_path / "next.jsonl"
        replacement.symlink_to(other.session_file)
        replacement.replace(alias)

    def metadata(*_):
        if stage == "metadata":
            switch()
        return {}

    def stat(path):
        value = fingerprint(path)
        if stage == "fingerprint":
            switch()
        return value

    monkeypatch.setattr(ingestion, "_stat_fingerprint", stat)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    result = _ingest(tmp_path, [source], ledger, metadata=metadata, redact=lambda text: callbacks.append(text) or text)
    assert alias.resolve() == Path(other.session_file)
    assert not result.batches and not callbacks
    assert not _body(tmp_path) and not _records(tmp_path)


def test_inconsistent_roster_cannot_erase_a_previous_checkpoint(tmp_path, mode):
    first = _source(tmp_path, mode, text=RETAINED)
    other = _source(tmp_path, mode, agent="other")
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    initial = _ingest(tmp_path, [first], ledger)
    assert initial.batches
    mistaken = _ingest(tmp_path, [other], ledger)
    assert not mistaken.changed and not mistaken.batches
    assert mistaken.next_state == initial.next_state
    assert not _ingest(tmp_path, [first], ledger).changed
    assert _body(tmp_path).count(RETAINED) == 1
    # A genuine, complete empty listing can still retire the known checkpoint.
    assert not _ingest(tmp_path, [], ledger).next_state.files


def test_metadata_callback_cannot_reassign_the_source_of_a_late_deletion(tmp_path, mode):
    source = _source(tmp_path, mode)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")

    def lookup(origin, _):
        ledger.record_session_tombstones("main", ["target"])
        origin.update(agentId="other", sessionId="replacement")
        return {"channel": "general"}

    result = _ingest(tmp_path, [source], ledger, metadata=lookup)
    assert not result.batches and not _body(tmp_path) and not _records(tmp_path)
    assert not ledger.list("main") and not ledger.list("other")


@pytest.mark.parametrize("alias", ["MAIN", " main "])
@pytest.mark.parametrize("field", ["entry", "key", "file", "store", "file-link", "store-link"])
@pytest.mark.parametrize("mapping", ["separate", "shared", "unmapped", "no-ledger"])
def test_explicit_owner_alias_requires_the_selected_ledger(tmp_path, mode, alias, field, mapping):
    main_db = tmp_path / "main.sqlite"
    databases = {"main": main_db}
    if mapping != "unmapped":
        databases[alias] = main_db if mapping == "shared" else tmp_path / "other.sqlite"
    ledger = None if mapping == "no-ledger" else MemoryEntryOriginLedger(databases.__getitem__)
    if mapping == "separate":
        ledger.record_session_tombstones(alias, ["target"])
    source = _source(tmp_path, mode)
    control = _source(tmp_path, mode, session="control", text=RETAINED)
    if field == "entry":
        source = replace(source, agent_id=alias)
    elif field == "key":
        source = replace(source, session_key=f"agent:{alias}:direct:room")
    else:
        directory = tmp_path / "agents" / alias / "sessions"
        directory.mkdir(parents=True)
        target = directory / ("export.jsonl" if field.startswith("file") else "sessions.json")
        if field.startswith("file"):
            Path(source.session_file).rename(target)
        else:
            target.write_text("{}", encoding="utf-8")
        if field.endswith("link"):
            link = tmp_path / target.name
            link.symlink_to(target)
            target = link
        source = (replace(source, session_file=str(target)) if field.startswith("file")
                  else replace(source, store_path=str(target)))

    visited = []
    result = _ingest(tmp_path, [source, control], ledger, metadata=lambda origin, _: visited.append(origin["sessionId"]))
    if mapping == "no-ledger":
        assert not visited and not result.batches and not result.changed
        assert not _body(tmp_path) and not _records(tmp_path)
        return
    allowed = mapping == "shared"
    assert visited == (["target", "control"] if allowed else ["control"])
    assert _body(tmp_path).count(RETAINED) == 1
    assert _body(tmp_path).count(PRIVATE) == int(allowed)
    assert len(result.batches) == 1 and len(result.batches[0].results) == 1 + int(allowed)
    assert not _ingest(tmp_path, [source, control], ledger).batches


@pytest.mark.parametrize("stage", ["metadata", "fingerprint"])
@pytest.mark.parametrize("field", ["file", "store"])
def test_retargeted_live_alias_must_keep_the_same_ledger(tmp_path, mode, stage, field, monkeypatch):
    source = _source(tmp_path, mode, text=RETAINED)
    other = _source(tmp_path, mode, agent="MAIN")
    link = tmp_path / "current.jsonl"
    link.symlink_to(source.session_file)
    ledger = MemoryEntryOriginLedger(lambda name: tmp_path / f"{name}.sqlite")
    ledger.record_session_tombstones("MAIN", ["target"])
    source = (replace(source, session_file=str(link)) if field == "file"
              else replace(source, store_path=str(link)))

    def switch():
        replacement = tmp_path / "next.jsonl"
        replacement.symlink_to(other.session_file)
        replacement.replace(link)

    def metadata(*_):
        if stage == "metadata":
            switch()
        return {}

    fingerprint = ingestion._stat_fingerprint

    def stat(path):
        result = fingerprint(path)
        if stage == "fingerprint":
            switch()
        return result

    monkeypatch.setattr(ingestion, "_stat_fingerprint", stat)
    visited = []
    result = _ingest(tmp_path, [source], ledger, metadata=metadata, redact=lambda text: visited.append(text) or text)
    assert link.resolve() == Path(other.session_file)
    assert not visited and not result.batches and not _body(tmp_path)
    assert not _records(tmp_path) and not ledger.list("main")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("stage", ["enumerate", "redaction"])
def test_late_marker_keeps_another_file_export_with_the_same_basename(tmp_path, reverse, stage):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    sources = []
    for session, text in [("target", PRIVATE), ("control", RETAINED)]:
        source = _source(tmp_path, "file", session=session, text=text)
        export = tmp_path / "exports" / session / "messages.jsonl"
        export.parent.mkdir(parents=True)
        Path(source.session_file).rename(export)
        sources.append(replace(source, session_file=str(export)))

    def entries(_):
        if stage == "enumerate":
            ledger.record_session_tombstones("main", ["target"])
        return list(reversed(sources)) if reverse else sources

    def redact(text):
        if stage == "redaction" and PRIVATE in text:
            ledger.record_session_tombstones("main", ["target"])
        return text

    result = _ingest(tmp_path, entries, ledger, redact=redact)
    assert _body(tmp_path).count(RETAINED) == 1 and PRIVATE not in _body(tmp_path)
    assert [row.session_id for row in ledger.list("main")] == ["control"]
    assert len(result.batches) == 1 and len(result.batches[0].results) == 1
    assert "main:target" not in result.next_state.seen_messages
    assert result.next_state.seen_messages["main:control"]
    assert not _ingest(tmp_path, sources, ledger).batches
    assert _body(tmp_path).count(RETAINED) == 1


def _matching_exports(root, mode, *, expired=False):
    exports = []
    for session, text in (("first", "Earlier alders were planted near the lake."),
                          ("second", "Younger cedars were planted near the lake.")):
        source = _source(root, mode, session=session, text=text)
        export = root / "exports" / session / "messages.jsonl"
        export.parent.mkdir(parents=True)
        Path(source.session_file).rename(export)
        if expired and session == "first":
            data = json.loads(export.read_bytes())
            data["message"]["timestamp"] = NOW - 12 * 86_400_000
            export.write_text(json.dumps(data) + "\n", encoding="utf-8")
        os.utime(export, (NOW / 1000, NOW / 1000))
        alias = root / "aliases" / session / export.name
        alias.parent.mkdir(parents=True)
        alias.symlink_to(export)
        exports.append(replace(source, session_file=str(alias)))
    assert len({ingestion._stat_fingerprint(row.session_file) for row in exports}) == 1
    return exports


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("stage", ["before", "enumerate", "metadata", "redaction", "publication"])
def test_checkpoint_for_forgotten_export_cannot_hide_a_matching_neighbor(tmp_path, mode, reverse, stage, monkeypatch):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    peer = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    entries = _matching_exports(tmp_path, mode, expired=True)
    initial = _ingest(tmp_path, entries[:1], ledger)
    assert initial.next_state.files and not initial.batches
    if reverse:
        entries.reverse()
    marked = False

    def mark(step):
        nonlocal marked
        if step == stage and not marked:
            peer.record_session_tombstones(" MAIN ", ["first"])
            marked = True

    def enumerate_sources(_):
        yield entries[0]
        mark("enumerate")
        yield entries[1]

    def metadata(*_):
        mark("metadata")
        return {}

    def redact(text):
        mark("redaction")
        return text

    guard = ledger.guard_session_publication

    def publish(agents):
        mark("publication")
        return guard(agents)

    monkeypatch.setattr(ledger, "guard_session_publication", publish)
    mark("before")
    events = []
    work = _ingest(tmp_path, enumerate_sources, ledger, metadata=metadata, redact=redact, events=events)
    assert marked and len(work.batches) == 1
    assert _body(tmp_path).count("Younger cedars") == 1 and "Earlier alders" not in _body(tmp_path)
    assert [row.session_id for row in ledger.list("main")] == ["second"]
    for order in (entries[::-1], entries):
        assert not _ingest(tmp_path, order, ledger, events=events).batches
    assert _body(tmp_path).count("Younger cedars") == 1 and len(_records(tmp_path)) == 1
    assert sum(len(event["results"]) for event in events) == 1


@pytest.mark.parametrize("retained", [True, False])
@pytest.mark.parametrize("legacy", [True, False])
def test_replacing_a_file_export_keeps_the_seen_messages_of_each_session(tmp_path, retained, legacy):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    first, second = _matching_exports(tmp_path, "file")
    state = _ingest(tmp_path, [first], ledger).next_state
    if legacy:
        # Before owner-specific keys, both files used this one v3 checkpoint.
        state.files = {"main:sessions/messages.jsonl": next(iter(state.files.values()))}
        ingestion.write_session_ingestion_state(tmp_path, state)
    entries = [second, first] if retained else [second]
    batch = _ingest(tmp_path, entries, ledger)
    assert len(batch.batches) == 1 and len(batch.batches[0].results) == 1
    assert sorted(row.session_id for row in ledger.list("main")) == ["first", "second"]
    assert len(batch.next_state.files) == len(entries)
    assert str(tmp_path) not in json.dumps(batch.next_state.to_json())
    assert not _ingest(tmp_path, [first, second], ledger).batches
    assert _body(tmp_path).count("Earlier alders") == _body(tmp_path).count("Younger cedars") == 1
    assert len(_records(tmp_path)) == 2


def test_v3_checkpoint_for_an_opaque_export_resumes_without_republishing(tmp_path):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    first, _ = _matching_exports(tmp_path, "file")
    state = _ingest(tmp_path, [first], ledger).next_state
    state.files = {"main:sessions/messages.jsonl": next(iter(state.files.values()))}
    ingestion.write_session_ingestion_state(tmp_path, state)
    assert not _ingest(tmp_path, [first], ledger).batches

    def unexpected_read(_):
        pytest.fail("The next unchanged sweep must use the upgraded checkpoint")

    assert not _ingest(tmp_path, [first], ledger, redact=unexpected_read).batches
    assert _body(tmp_path).count("Earlier alders") == 1 and len(_records(tmp_path)) == 1


@pytest.mark.parametrize("mode,legacy", [("file", "main:sessions/main/target.jsonl"),
                                         ("sqlite", "main:sessions/main/target")])
def test_existing_logical_checkpoint_still_skips_an_unchanged_source(tmp_path, mode, legacy):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    source = _source(tmp_path, mode)
    state = _ingest(tmp_path, [source], ledger).next_state
    assert list(state.files) == [legacy]

    def unexpected_read(_):
        pytest.fail("An existing logical checkpoint must keep its stat fast path")

    assert not _ingest(tmp_path, [source], ledger, redact=unexpected_read).changed


@pytest.mark.parametrize("reverse", [False, True])
def test_sqlite_session_id_ending_in_jsonl_does_not_alias_a_file_checkpoint(tmp_path, reverse):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    file = _source(tmp_path, "file", session="first", text="Mina kept the original elm tree outside.")
    store = _source(tmp_path, "sqlite", session="first.jsonl", text="Tina kept the original oak tree outside.")
    entries = [store, file] if reverse else [file, store]
    assert ingestion.session_path_from_corpus(file) == ingestion.session_path_from_corpus(store)
    for entry in entries:
        os.utime(entry.session_file, (NOW / 1000, NOW / 1000))
    assert len({ingestion._stat_fingerprint(row.session_file) for row in entries}) == 1
    assert len(_ingest(tmp_path, entries[:1], ledger).batches) == 1
    assert len(_ingest(tmp_path, entries, ledger).batches) == 1
    assert sorted(row.session_id for row in ledger.list("main")) == ["first", "first.jsonl"]
    assert not _ingest(tmp_path, entries[::-1], ledger).batches
    assert _body(tmp_path).count("elm tree") == _body(tmp_path).count("oak tree") == 1
    assert len(_records(tmp_path)) == 2


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("layout", [
    "canonical", "opaque", "both-target", "both-control", "owner-alias",
    "suffix", "suffix-neighbor", "archive", "trajectory",
])
def test_forget_after_live_publication_uses_the_session_instead_of_the_export_name(tmp_path, mode, layout, reverse):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    target, control = {
        "suffix": ("target.jsonl", "target"),
        "suffix-neighbor": ("target", "target.jsonl"),
        "archive": ("target.jsonl.reset.2026-05-26T16-00-00.123Z", "target"),
        "trajectory": ("target.trajectory", "target"),
    }.get(layout, ("target", "control"))
    entries = []
    for session, text in ((target, PRIVATE), (control, RETAINED)):
        entry = _source(tmp_path, mode, session=session, text=text)
        if layout == "opaque":
            export = tmp_path / "exports" / session / "messages.jsonl"
        elif layout in {"both-target", "both-control"}:
            name = layout.removeprefix("both-")
            export = tmp_path / "agents/main/sessions/nested" / session / f"{name}.jsonl"
        else:
            export = None
        if export is not None:
            export.parent.mkdir(parents=True)
            Path(entry.session_file).rename(export)
            entry = replace(entry, session_file=str(export))
        if layout == "owner-alias":
            entry = replace(entry, agent_id=" MAIN ")
        entries.append(entry)
    if reverse:
        entries.reverse()
    work = _ingest(tmp_path, entries, ledger)
    before = _body(tmp_path)
    assert before.count(PRIVATE) == before.count(RETAINED) == 1
    assert len(_records(tmp_path)) == len(work.next_state.files) == len(work.next_state.seen_messages) == 2

    def forget(*, preview=False):
        return forget_memory_entries(
            config=MemoryConfig(tmp_path), agent_id="main", session_ids=[target], origins=ledger,
            corpus_entries=lambda _: entries, now_ms=NOW, dry_run=preview,
        )

    preview = forget(preview=True)
    assert _body(tmp_path) == before and not ledger.list_session_tombstones("main")
    result = forget()
    assert not result.refusals and preview.artifacts["sessionCorpusLines"] == result.artifacts["sessionCorpusLines"] == 1
    survivor = next(line for line in before.splitlines(keepends=True) if RETAINED in line)
    assert _body(tmp_path) == survivor
    assert len(_records(tmp_path)) == 1 and RETAINED in _records(tmp_path)[0]["snippet"]
    assert [row.session_id for row in ledger.list("main", include_owner_aliases=True)] == [control]
    state = ingestion.read_session_ingestion_state(tmp_path)
    assert len(state.files) == len(state.seen_messages) == 1
    assert forget().artifacts["sessionCorpusLines"] == 0
    reopened = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    assert not _ingest(tmp_path, entries[::-1], reopened).batches
    assert _body(tmp_path) == survivor and len(_records(tmp_path)) == 1


@pytest.mark.parametrize("bad_id", ["", "x y", "x\ny", "x[y", "x]y", "x#y", "x;y", "x:y", "x/y", "x)y"])
def test_unrepresentable_session_ids_cannot_publish_another_sessions_citation(tmp_path, mode, bad_id):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    entry = replace(_source(tmp_path, mode), session_id=bad_id)
    neighbor = _source(tmp_path, mode, session="x", text=RETAINED)
    visited = []
    _ingest(tmp_path, [entry, neighbor], ledger, metadata=lambda origin, _: visited.append(origin["sessionId"]))
    assert visited == ["x"]
    assert [row.session_id for row in ledger.list("main")] == ["x"]
    assert _body(tmp_path).count(RETAINED) == 1 and PRIVATE not in _body(tmp_path)


@pytest.mark.parametrize("owner,selector", [
    ("MAIN", "main"), (" main ", "main"), ("main", "MAIN"), ("main", " MAIN "), ("MAIN", "MAIN"),
])
def test_ledger_aliases_can_forget_an_import_from_either_spelling(tmp_path, mode, owner, selector):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    entry = _source(tmp_path, mode, agent=owner)
    _ingest(tmp_path, [entry], ledger, agent=owner)
    assert _body(tmp_path).count(PRIVATE) == 1 and len(_records(tmp_path)) == 1
    result = forget_memory_entries(
        config=MemoryConfig(tmp_path), agent_id=selector, session_ids=["target"], origins=ledger,
        corpus_entries=lambda _: [entry], now_ms=NOW,
    )
    assert result.artifacts["sessionCorpusLines"] == 1
    assert not _body(tmp_path) and not _records(tmp_path)
    state = ingestion.read_session_ingestion_state(tmp_path)
    assert not state.files and not state.seen_messages
    assert not _ingest(tmp_path, [entry], ledger, agent=owner).batches


@pytest.mark.parametrize("selector", ["main", "MAIN"])
def test_equal_normalized_agent_ids_in_different_ledgers_keep_distinct_citations(tmp_path, mode, selector):
    ledger = MemoryEntryOriginLedger(lambda agent: tmp_path / f"{agent}.sqlite")
    survivor = "MAIN" if selector == "main" else "main"
    first = _source(tmp_path, mode, agent=selector)
    second = _source(tmp_path, mode, agent=survivor, text=RETAINED)
    _ingest(tmp_path, [first], ledger, agent=selector)
    _ingest(tmp_path, [second], ledger, agent=survivor)
    assert _body(tmp_path).count(PRIVATE) == _body(tmp_path).count(RETAINED) == 1
    result = forget_memory_entries(
        config=MemoryConfig(tmp_path), agent_id=selector, session_ids=["target"], origins=ledger,
        corpus_entries=lambda _: [first], now_ms=NOW,
    )
    assert result.artifacts["sessionCorpusLines"] == 1
    assert PRIVATE not in _body(tmp_path) and _body(tmp_path).count(RETAINED) == 1
    state = ingestion.read_session_ingestion_state(tmp_path)
    assert len(state.files) == len(state.seen_messages) == len(_records(tmp_path)) == 1
    assert [row.session_id for row in ledger.list(survivor)] == ["target"]
    assert not _ingest(tmp_path, [second], ledger, agent=survivor).batches


@pytest.mark.parametrize("session", ["x" * 400, "\U0001f331" * 170], ids=["ascii", "non-bmp"])
def test_long_live_session_citation_preserves_the_complete_id_and_body(tmp_path, mode, session):
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "shared.sqlite")
    entry = replace(_source(tmp_path, mode), session_id=session)
    _ingest(tmp_path, [entry], ledger)
    assert session in _body(tmp_path) and _body(tmp_path).count(PRIVATE) == 1
    result = forget_memory_entries(
        config=MemoryConfig(tmp_path), agent_id="main", session_ids=[session], origins=ledger,
        corpus_entries=lambda _: [entry], now_ms=NOW,
    )
    assert result.artifacts["sessionCorpusLines"] == 1
    assert not _body(tmp_path) and not _records(tmp_path)
    state = ingestion.read_session_ingestion_state(tmp_path)
    assert not state.files and not state.seen_messages


def test_unmapped_whitespace_owner_cannot_publish_an_unaddressable_citation(tmp_path, mode):
    entry = _source(tmp_path, mode, agent=" main ")
    ledger = MemoryEntryOriginLedger({" main ": tmp_path / "only.sqlite"}.__getitem__)
    for selected in (None, ledger):
        result = _ingest(tmp_path, [entry], selected, agent=" main ")
        assert not result.batches and not result.changed
        assert not _body(tmp_path) and not _records(tmp_path)


def test_corpus_link_refusal_keeps_checkpoint_and_allows_one_retry(tmp_path, mode):
    source = _source(tmp_path, mode)
    ledger = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    target = tmp_path / ingestion.SESSION_CORPUS_RELATIVE_DIR / "2026-12-12.txt"
    target.parent.mkdir(parents=True)
    sibling = tmp_path / "existing.txt"
    sibling.write_bytes(b"Existing note.\n")
    target.hardlink_to(sibling)
    events = []
    state = tmp_path / ingestion.SESSION_INGESTION_STATE_RELATIVE_PATH

    with pytest.raises(OSError):
        _ingest(tmp_path, [source], ledger, events=events)
    assert sibling.read_bytes() == b"Existing note.\n"
    assert not events
    assert not state.exists()
    assert not recall_store_path(tmp_path).exists()

    target.unlink()
    result = _ingest(tmp_path, [source], ledger, events=events)
    assert len(result.batches) == 1
    assert result.batches[0].results[0]["startLine"] == 1
    checkpoint = state.read_bytes()
    assert not _ingest(tmp_path, [source], ledger, events=events).batches
    assert state.read_bytes() == checkpoint
    assert target.read_text().count(PRIVATE) == 1
    assert sibling.read_bytes() == b"Existing note.\n"
