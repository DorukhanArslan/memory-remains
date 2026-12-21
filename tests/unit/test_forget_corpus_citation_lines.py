"""Selective Forget must not retarget another session's grounded corpus citation."""

import json

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains import consolidation as sdk
from memory_remains.consolidation import forget
from memory_remains.consolidation.store import (
    SHORT_TERM_RECALL_MAX_ENTRIES,
    phase_signal_store_path,
    recall_store_path,
)

NOW = 1_800_000_000_000
DAY = "2026-11-01"
CORPUS = f"memory/.dreams/session-corpus/{DAY}.txt"
WORDS = ("Copperquartz", "Silvermaple", "Indigothrush", "Newcedars")


def _config(root):
    return MemoryConfig(
        root,
        session_search=False,
        store_path=root.parent / "index.sqlite",
        flags=FeatureFlags(vector_search=False, mmr=False, temporal_decay=False),
    )


def _backfill(config, ledger, source, count=3, start=0):
    def sessions(agent):
        for index in range(start, count):
            sid = f"item{index}"
            entry = sdk.SessionCorpusEntry(
                agent,
                sid,
                f"/host/agents/{agent}/sessions/{sid}.jsonl",
                session_key=f"agent:{agent}:{sid}",
                transcript_source=source,
            )
            yield sdk.SessionHistorySource(entry, private=False, deleted=False)

    def read(entry):
        index = int(entry.session_id[-1])
        # The first two records are both 01:30 on opposite sides of the autumn transition.
        event = {
            "type": "message",
            "timestamp": 1_793_511_000_000 + index * 3_600_000,
            "message": {
                "role": "user",
                "content": f"{WORDS[index]} synthetic historical observation.",
                "__openclaw": {"senderIsOwner": True},
            },
        }
        return sdk.SessionHistoryTranscript([event], NOW - 1, len(json.dumps(event)))

    return sdk.execute_session_backfill_batch(
        config=config,
        ledger=ledger,
        provider=sdk.SessionBackfillProvider(sessions, read),
        timezone="America/New_York",
        now_ms=NOW,
        apply=True,
    )


def _forget(config, ledger, target="item0", **kw):
    return sdk.forget_memory_entries(
        config=config, origins=ledger, agent_id="main", session_ids=[target], now_ms=NOW, **kw
    )


def _entries(root):
    return json.loads(recall_store_path(root).read_bytes())["entries"]


def _assert_citations(root, expected):
    lines = (root / CORPUS).read_bytes().split(b"\n")
    assert {entry["snippet"].split()[0] for entry in _entries(root).values()} == expected
    for entry in _entries(root).values():
        assert entry["path"] == CORPUS
        assert entry["startLine"] == entry["endLine"]
        assert entry["snippet"].encode() in lines[entry["startLine"] - 1]


def _snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("source", ["file", "sqlite"])
@pytest.mark.parametrize("selected", [0, 1, 2])
@pytest.mark.parametrize("edited", [False, True])
def test_batch_keeps_neighbor_claims_and_accepts_new_same_day_record(
    tmp_path, source, selected, edited
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    batch = _backfill(config, ledger, source)
    assert batch.days == ((DAY, 3),)
    path = root / CORPUS
    before = _entries(root)
    if edited:
        path.write_bytes(path.read_bytes().replace(WORDS[selected].encode(), b"Revisedobservation"))
        with pytest.raises(sdk.SessionBackfillConflict):
            sdk.rollback_session_backfill_batch(
                config=config, ledger=ledger, batch_id=batch.batch_id
            )
    original = path.read_bytes()
    target = f"item{selected}"
    keep = set(WORDS[:3]) - {WORDS[selected]}
    with Memory.from_workspace(root, config=config, initialize=False) as memory:
        preview = _forget(config, ledger, target, store=memory.store, dry_run=True)
        assert path.read_bytes() == original
        report = _forget(config, ledger, target, store=memory.store)
        assert report.byte_ranges == preview.byte_ranges
        assert report.artifacts["sessionCorpusLines"] == 1
        for doc in (path, root / "DREAMS.md", recall_store_path(root)):
            assert WORDS[selected].encode() not in doc.read_bytes()
            assert b"Revisedobservation" not in doc.read_bytes()
        _assert_citations(root, keep)
        assert _entries(root) == {
            key: row for key, row in before.items() if row["snippet"].split()[0] in keep
        }
        assert {r.session_id for r in ledger.list("main")} == {"item0", "item1", "item2"} - {target}
        memory.store.reindex(memory.workspace)

    with Memory.from_workspace(root, config=config, initialize=False, reindex=False) as memory:
        snapshot = _snapshot(root)
        revision = ledger.index_revision("main")
        markers = ledger.list_session_tombstones("main")
        origins = ledger.list("main")
        retry = _forget(config, ledger, target, store=memory.store)
        assert not retry.byte_ranges and not any(retry.artifacts.values())
        assert _snapshot(root) == snapshot
        assert ledger.index_revision("main") == revision
        assert ledger.list_session_tombstones("main") == markers
        assert ledger.list("main") == origins
        for token in (*keep, WORDS[selected], "Revisedobservation"):
            hits = memory.store.search(token, sources={"sessions"}, min_score=0)
            assert bool(hits) == (token in keep)
            assert memory.search(token)["results"] == []
    assert not _backfill(config, ledger, source).candidate_count
    result = _backfill(config, ledger, source, 4)
    assert result.days == ((DAY, 1),)
    _assert_citations(root, keep | {WORDS[3]})
    assert sdk.rollback_session_backfill_batch(
        config=config, ledger=ledger, batch_id=result.batch_id
    )
    _assert_citations(root, keep)


@pytest.mark.parametrize("after", [False, True])
def test_interrupted_corpus_commit_can_retry_without_retargeting_neighbors(
    tmp_path, monkeypatch, after
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _backfill(config, ledger, "file")
    commit = forget.commit_memory_content

    def interrupt(path, **kw):
        if path != root / CORPUS:
            return commit(path, **kw)
        if after:
            commit(path, **kw)
        raise InterruptedError

    with monkeypatch.context() as hook:
        hook.setattr(forget, "commit_memory_content", interrupt)
        with pytest.raises(InterruptedError):
            _forget(config, ledger)
    _forget(config, ledger)
    _assert_citations(root, set(WORDS[1:3]))
    assert _backfill(config, ledger, "file", 4).candidate_count == 1
    _assert_citations(root, set(WORDS[1:]))


@pytest.mark.parametrize("anchor", [None, 1, 4])
@pytest.mark.parametrize("ending", [b"", b"\r\n"])
def test_only_needed_separators_survive_and_match_the_byte_preview(tmp_path, anchor, ending):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    path = root / CORPUS
    path.parent.mkdir(parents=True)
    first = b"[other/sessions/other/item0#L1] User: Adjacent foreign note.\r\n"
    selected = (
        b"[main/sessions/main/item0#L1] User: First removed row.\r\n"
        b"[main/sessions/main/item0#L2] User: Second removed row.\n"
    )
    last = b"[main/sessions/main/keep#L1] User: Retain these bytes.\xff" + ending
    path.write_bytes(first + selected + last)
    if anchor:
        row = {"path": CORPUS, "startLine": anchor, "endLine": anchor, "snippet": "Retain this."}
        store = recall_store_path(root)
        store.write_text(json.dumps({"entries": {"independent": row}}), encoding="utf-8")
        previous = store.read_bytes()
    replacements = b"\r\n\n" if anchor == 4 else b""
    preview = _forget(config, ledger, dry_run=True)
    assert preview.byte_ranges == [
        dict(
            relativePath=CORPUS,
            startByte=len(first),
            endByte=len(first + selected),
            replacementBytes=len(replacements),
        )
    ]
    assert _forget(config, ledger).byte_ranges == preview.byte_ranges
    assert path.read_bytes() == first + replacements + last
    if anchor:
        assert store.read_bytes() == previous
    assert not _forget(config, ledger).byte_ranges


def test_forget_at_capacity_keeps_existing_keys_signals_and_later_deletions(tmp_path):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _backfill(config, ledger, "sqlite")
    entries = _entries(root)
    sibling = next(k for k, row in entries.items() if WORDS[1] in row["snippet"])
    extras = {
        f"prior-{i}": {"path": "memory/elsewhere.md", "snippet": f"Retained record {i}"}
        for i in range(SHORT_TERM_RECALL_MAX_ENTRIES - len(entries))
    }
    recall_store_path(root).write_text(
        json.dumps({"entries": {**entries, **extras}}), encoding="utf-8"
    )
    sdk.record_short_term_phase_signals(config=config, keys=[sibling], phase="light", now_ms=NOW)
    signals = phase_signal_store_path(root).read_bytes()
    _forget(config, ledger)
    remaining = _entries(root)
    assert len(remaining) == SHORT_TERM_RECALL_MAX_ENTRIES - 1
    assert all(remaining[key] == row for key, row in extras.items())
    assert phase_signal_store_path(root).read_bytes() == signals
    assert remaining[sibling] == entries[sibling]
    assert WORDS[1].encode() in (root / CORPUS).read_bytes().splitlines()[1]
    _forget(config, ledger, "item1")
    assert WORDS[2].encode() in (root / CORPUS).read_bytes().splitlines()[2]
    _forget(config, ledger, "item2")
    assert not (root / CORPUS).exists()
    assert _entries(root) == extras


@pytest.mark.parametrize(
    ("layout", "start", "end", "path_alias", "expected"),
    [
        ("BAC", 1, 2, CORPUS, "B_C"),
        ("BA", 1, 2, CORPUS, "B_"),
        ("BA", 1, 1, CORPUS, "B"),
        ("ABA", 1, 3, CORPUS, "_B_"),
        ("ABC", 2, 2, "./././" + CORPUS, "_BC"),
        ("ABC", 2, 2, ".\\" + CORPUS.replace("/", "\\"), "_BC"),
        ("ABC", 2, 3, CORPUS, "_BC"),
    ],
)
@pytest.mark.parametrize("terminated", [False, True])
def test_independent_range_cannot_shift_onto_another_session(
    tmp_path, layout, start, end, path_alias, expected, terminated
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    path = root / CORPUS
    path.parent.mkdir(parents=True)
    rows = {
        "A": b"[main/sessions/main/item0#L1] User: Remove this row.",
        "B": b"Retain this independent observation.",
        "C": b"[main/sessions/main/other#L1] User: Distinct citation.",
        "_": b"",
    }

    def render(sequence):
        return b"\n".join(rows[token] for token in sequence) + (b"\n" if terminated else b"")

    path.write_bytes(render(layout))
    hit = {
        "path": path_alias,
        "startLine": start,
        "endLine": end,
        "score": 0.75,
        "snippet": rows["B"].decode(),
    }
    assert (
        sdk.record_short_term_recalls(
            config=config, query="observation", results=[hit], now_ms=NOW, origins=ledger
        )
        == 1
    )
    stored = recall_store_path(root).read_bytes()
    report = _forget(config, ledger)
    assert sum(edit["replacementBytes"] for edit in report.byte_ranges) == expected.count("_")
    # An unterminated selected tail needs an empty physical line for an inclusive range.
    last_removed = layout.endswith("A")
    assert path.read_bytes() == render(expected) + (
        b"\n" if last_removed and not terminated else b""
    )
    assert recall_store_path(root).read_bytes() == stored
    assert _backfill(config, ledger, "file", 2).candidate_count == 1
    lines = path.read_bytes().splitlines()
    assert rows["B"] in lines[start - 1 : end]
    assert (rows["C"] in lines[start - 1 : end]) == ("C" in layout[start - 1 : end])


def _live(config, ledger, indices, mode="file", previous=False):
    entries = []
    now = 1_793_534_400_000
    for index in indices:
        sid = f"item{index}"
        path = config.workspace_dir.parent / "agents" / "main" / "sessions" / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        message = {
            "role": "user",
            "timestamp": now - 1000 + index - (86_400_000 if previous and index == 3 else 0),
            "content": f"{WORDS[index]} synthetic live observation.",
        }
        path.write_text(
            json.dumps({"type": "message", "message": message}) + "\n", encoding="utf-8"
        )
        entries.append(
            sdk.SessionCorpusEntry(
                "main",
                sid,
                str(path),
                session_key="agent:main:direct:room",
                transcript_source=mode,
            )
        )
    return sdk.ingest_session_transcript_signals(
        config=config,
        agent_ids=["main"],
        now_ms=now,
        timezone="America/New_York",
        lookback_days=7,
        origins=ledger,
        corpus_entries=lambda _: entries,
        admission_policy=sdk.SessionAdmissionPolicy(channels=("private",)),
    )


@pytest.mark.parametrize("mode", ["file", "sqlite"])
@pytest.mark.parametrize("interrupt", [False, True])
def test_daily_content_keys_compact_once_even_if_the_corpus_commit_is_interrupted(
    tmp_path, monkeypatch, mode, interrupt
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _live(config, ledger, [0, 1, 2], mode)
    path = root / CORPUS
    before = path.read_bytes().splitlines(keepends=True)
    first = next(i for i, w in enumerate(WORDS) if w.encode() in before[0])
    old = _entries(root)
    if interrupt:
        with monkeypatch.context() as hook:

            def refuse(*args, **kwargs):
                raise InterruptedError

            hook.setattr(forget, "commit_memory_content", refuse)
            with pytest.raises(InterruptedError):
                _forget(config, ledger, f"item{first}")
        assert path.read_bytes() == b"".join(before)
    _forget(config, ledger, f"item{first}")
    assert path.read_bytes() == b"".join(before[1:])
    rows = _entries(root)
    assert len(rows) == 2
    for key, row in rows.items():
        position = old[key]["startLine"] - 1
        assert row == {**old[key], "startLine": position, "endLine": position}
        assert row["snippet"].encode() in before[position]
    snapshot = _snapshot(root)
    assert not _forget(config, ledger, f"item{first}").byte_ranges
    assert _snapshot(root) == snapshot
    assert _backfill(config, ledger, mode, count=4).candidate_count == 3


@pytest.mark.parametrize("target", ["live", "backup", "report", "consolidation"])
def test_published_citations_outlive_recall_retention(tmp_path, target):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _backfill(config, ledger, "sqlite")
    memory = root / "MEMORY.md"
    if target in ("live", "backup"):
        with Memory.from_workspace(root, config=config, initialize=False) as handle:
            sdk.run_short_term_promotion(
                config=config,
                store=handle.store,
                now_ms=NOW,
                timezone="UTC",
                agent_id="main",
                origins=ledger,
                min_score=0,
                min_recall_count=0,
                min_unique_queries=0,
            )
        assert f"source={CORPUS}:2-2" in memory.read_text(encoding="utf-8")
        if target == "backup":
            sdk.store_memory_preimage(root, memory.read_text(encoding="utf-8"), now_ms=NOW + 1)
            memory.write_text("Later manual replacement.\n", encoding="utf-8")
    else:
        source = f"  - evidence: {CORPUS}:2-2" if target == "report" else f"Source: {CORPUS}#L2-L2"
        memory.write_text(f"- {WORDS[1]} retained observation.\n{source}\n", encoding="utf-8")
    hits = [
        dict(
            path="memory/2026-11-02.md",
            startLine=i,
            endLine=i,
            score=1,
            snippet=f"Later independent observation number {i}.",
        )
        for i in range(1, SHORT_TERM_RECALL_MAX_ENTRIES + 1)
    ]
    assert sdk.record_short_term_recalls(
        config=config, query="other day", results=hits, now_ms=NOW + 2, origins=ledger
    ) == len(hits)
    assert not any(row["path"] == CORPUS for row in _entries(root).values())
    stored = recall_store_path(root).read_bytes()
    _forget(config, ledger)
    assert recall_store_path(root).read_bytes() == stored
    lines = (root / CORPUS).read_bytes().splitlines()
    assert WORDS[1].encode() in lines[1]
    assert WORDS[2].encode() in lines[2]
    surviving = (
        sdk.read_memory_preimages(root)[-1]["content"]
        if target == "backup"
        else memory.read_text(encoding="utf-8")
    )
    assert WORDS[1] in surviving and WORDS[0] not in surviving


def _additional_claim(config, ledger, alias, foreign):
    hit = dict(
        path=alias, startLine=1, endLine=1, snippet="Unrelated retained reference.", score=0.8
    )
    if foreign:
        hit["sessionOrigin"] = dict(agentId="other", sessionId="item0")
    assert (
        sdk.record_short_term_recalls(
            config=config, origins=ledger, now_ms=NOW, query="separate", results=[hit]
        )
        == 1
    )


@pytest.mark.parametrize("mode", ["file", "sqlite"])
@pytest.mark.parametrize("foreign", [False, True])
@pytest.mark.parametrize("alias", [CORPUS, "./././" + CORPUS])
@pytest.mark.parametrize("recreated_empty", [False, True])
def test_full_unlink_never_lends_an_independent_claim_to_a_new_session(
    tmp_path, mode, foreign, alias, recreated_empty
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _backfill(config, ledger, mode, count=1)
    _additional_claim(config, ledger, alias, foreign)
    rows = _entries(root)
    assert len(rows) == 2
    independent = {k: r for k, r in rows.items() if "Unrelated" in r["snippet"]}
    others = ledger.list("other")
    sdk.record_short_term_phase_signals(config=config, keys=list(rows), phase="light", now_ms=NOW)
    report = _forget(config, ledger)
    assert any(edit.get("removeFile") for edit in report.byte_ranges)
    assert not (root / CORPUS).exists()
    assert _entries(root) == independent
    assert (
        set(json.loads(phase_signal_store_path(root).read_bytes())["entries"]) == independent.keys()
    )
    assert not ledger.list("main")
    if recreated_empty:
        (root / CORPUS).touch()
    snapshot = _snapshot(root)
    with pytest.raises(sdk.SessionBackfillConflict, match="corpus range"):
        _backfill(config, ledger, mode, count=2)
    with pytest.raises(forget.MemoryWriteConflictError, match="missing session corpus"):
        _live(config, ledger, [1, 3], mode, previous=True)
    assert _snapshot(root) == snapshot
    assert ledger.list("other") == others
    assert not ledger.list("main")
    assert len(_live(config, ledger, [3], mode, previous=True).batches) == 1


def test_rollback_cannot_remove_a_line_held_by_an_independent_path_alias(tmp_path):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    batch = _backfill(config, ledger, "file", count=1)
    _additional_claim(config, ledger, "./././" + CORPUS, True)
    prior = _snapshot(root)
    with pytest.raises(sdk.SessionBackfillConflict, match="corpus range"):
        sdk.rollback_session_backfill_batch(config=config, ledger=ledger, batch_id=batch.batch_id)
    assert _snapshot(root) == prior


@pytest.mark.parametrize("mode", ["file", "sqlite"])
@pytest.mark.parametrize("writer", ["live", "historical"])
def test_retry_recalculates_daily_coordinates_after_an_intervening_append(
    tmp_path, monkeypatch, mode, writer
):
    root = tmp_path / "workspace"
    config = _config(root)
    ledger = sdk.MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    _live(config, ledger, [0, 1, 2], mode)
    path = root / CORPUS
    before = path.read_bytes().splitlines(keepends=True)
    first = next(i for i, word in enumerate(WORDS) if word.encode() in before[0])

    def interrupt(*args, **kwargs):
        raise InterruptedError

    with monkeypatch.context() as hook:
        hook.setattr(forget, "commit_memory_content", interrupt)
        with pytest.raises(InterruptedError):
            _forget(config, ledger, f"item{first}")
    assert path.read_bytes() == b"".join(before)
    assert len(_entries(root)) == 2
    if writer == "live":
        _live(config, ledger, [3], mode)
    else:
        assert _backfill(config, ledger, mode, start=3, count=4).candidate_count == 1
    append = path.read_bytes().splitlines(keepends=True)[3]
    prior = _entries(root)
    assert len(prior) == 3
    document = json.loads(recall_store_path(root).read_bytes())
    document["extra"] = {"record": 17}
    recall_store_path(root).write_text(json.dumps(document), encoding="utf-8")
    result = _forget(config, ledger, f"item{first}")
    assert result.artifacts["shortTermEntries"] == 0
    assert json.loads(recall_store_path(root).read_bytes())["extra"] == {"record": 17}
    expected = (b"\n" if writer == "historical" else b"") + b"".join(before[1:]) + append
    assert path.read_bytes() == expected
    rows = _entries(root)
    assert rows.keys() == prior.keys()
    for key, row in rows.items():
        position = row["startLine"]
        assert row == {**prior[key], "startLine": position, "endLine": position}
        assert row["snippet"].encode() in expected.splitlines()[position - 1]
    snapshot = _snapshot(root)
    assert not _forget(config, ledger, f"item{first}").byte_ranges
    assert _snapshot(root) == snapshot
