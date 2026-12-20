"""Selective Forget must preserve the original bytes of independent records."""

from pathlib import Path

import pytest

from memory_remains import FeatureFlags, Memory, MemoryConfig
from memory_remains.consolidation import forget
from memory_remains.consolidation.origins import MemoryEntryOriginLedger

SELECTED = b"Session ID: target\r\nRemove this.\n"


@pytest.mark.parametrize("relative", ["MEMORY.md", "memory/2026-12-01.md"], ids=["root", "daily"])
@pytest.mark.parametrize(
    "retained",
    [
        pytest.param(b"\r\nKeep this.\nSnowman \xe2\x98", id="truncated-tail"),
        pytest.param(b"\r\nKeep this \xff.\n", id="invalid-byte"),
    ],
)
def test_forget_preserves_malformed_bytes_outside_selection(
    tmp_path: Path, relative: str, retained: bytes
) -> None:
    note = tmp_path / relative
    note.parent.mkdir(exist_ok=True)
    original = SELECTED + retained
    note.write_bytes(original)
    config = MemoryConfig(tmp_path, store_path=tmp_path / "control.sqlite")

    for phase, expected, changes in (
        ("preview", original, 1),
        ("apply", retained, 1),
        ("repeat", retained, 0),
    ):
        origins = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
        report = forget.forget_memory_entries(
            config=config,
            agent_id="main",
            session_ids=["target"],
            origins=origins,
            dry_run=phase == "preview",
        )
        assert not report.refusals
        assert note.read_bytes() == expected, phase
        assert report.artifacts["memoryFiles"] == changes
        assert report.artifacts["memoryEntries"] == changes
        marked = [row.session_id for row in origins.list_session_tombstones("main")]
        assert marked == ([] if phase == "preview" else ["target"])


def test_forget_preserves_distinct_bytes_in_notes_and_session_corpus(tmp_path: Path) -> None:
    corpus = tmp_path / "memory/.dreams/session-corpus/2026-12-01.txt"
    corpus.parent.mkdir(parents=True)
    selected = b"User: My selected quotation ends with \xff."
    retained = b"User: My selected quotation ends with \xfe."
    other = b"[main/sessions/main/other#L1] " + retained + b"\r\n"
    corpus.write_bytes(b"[main/sessions/main/target#L1] " + selected + b"\n" + other)
    note = tmp_path / "MEMORY.md"
    keep = retained + b"\r\nKeep the literal replacement character \xef\xbf\xbd.\n"
    note.write_bytes(keep + selected + b"\n")

    report = forget.forget_memory_entries(
        config=MemoryConfig(tmp_path),
        origins=MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite"),
        agent_id="main",
        session_ids=["target"],
    )

    assert note.read_bytes() == keep
    assert corpus.read_bytes() == other
    assert report.artifacts["memoryLines"] == report.artifacts["sessionCorpusLines"] == 1


def test_truncated_bytes_do_not_inflate_the_minimum_quotation_length(tmp_path: Path) -> None:
    corpus = tmp_path / "memory/.dreams/session-corpus/2026-12-01.txt"
    corpus.parent.mkdir(parents=True)
    short = b"User: abc \xe2\x98"
    corpus.write_bytes(b"[main/sessions/main/target#L1] " + short + b"\n")
    note = tmp_path / "MEMORY.md"
    retained = b"Keep this example " + short + b"\n"
    note.write_bytes(retained)
    forget.forget_memory_entries(
        config=MemoryConfig(tmp_path),
        agent_id="main",
        session_ids=["target"],
        origins=MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite"),
    )
    assert note.read_bytes() == retained
    assert not corpus.exists()


def test_forget_purges_stale_index_of_malformed_quotation(tmp_path: Path) -> None:
    corpus = tmp_path / "memory/.dreams/session-corpus/2026-12-01.txt"
    corpus.parent.mkdir(parents=True)
    selected = b"User: The old orchidnote quotation ends with \xe2\x98"
    corpus.write_bytes(b"[main/sessions/main/target#L1] " + selected + b"\n")
    note = tmp_path / "MEMORY.md"
    note.write_bytes(selected + b"\n")
    config = MemoryConfig(
        tmp_path, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )
    ledger = MemoryEntryOriginLedger(lambda _: config.resolved_store_path())
    with Memory.from_workspace(tmp_path, config=config, initialize=False, reindex=True) as memory:
        hits = memory.search("orchidnote", corpus="memory", min_score=0)["results"]
        assert any(hit["path"] == "MEMORY.md" for hit in hits)
        # Another writer already removed the quotation, leaving a stale, decoded index row.
        retained = b"Keep this cedarleaf note \xff.\n"
        note.write_bytes(retained)
        report = forget.forget_memory_entries(
            config=config,
            agent_id="main",
            session_ids=["target"],
            origins=ledger,
            store=memory.store,
        )
        assert report.artifacts["memoryFiles"] == 0
        assert report.artifacts["indexChunks"] == report.artifacts["ftsRows"] > 0
        assert not memory.search("orchidnote", corpus="memory", min_score=0)["results"]
        memory.store.reindex(memory.workspace, force=False)
        assert memory.search("cedarleaf", corpus="memory", min_score=0)["results"]
    assert note.read_bytes() == retained
    assert not corpus.exists()


@pytest.mark.parametrize("remove", [False, True], ids=["rewrite", "unlink"])
@pytest.mark.parametrize("original", [b"\xff", b"\xef\xbf\xbd"], ids=["invalid", "literal"])
def test_forget_detects_edits_that_decode_to_the_same_replacement_character(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, original: bytes, remove: bool
) -> None:
    corpus = tmp_path / "memory/.dreams/session-corpus/2026-12-01.txt"
    corpus.parent.mkdir(parents=True)
    prefix = b"[main/sessions/main/target#L1] User: Selected text "
    tail = b"" if remove else b"\n[main/sessions/main/other#L1] User: Keep this.\n"
    corpus.write_bytes(prefix + original + tail)
    edited = prefix + b"\xfe" + tail
    publish = forget.commit_memory_content

    def edit_before_commit(path: Path, **kwargs) -> None:
        assert path == corpus
        assert (kwargs["content"] is None) == remove
        path.write_bytes(edited)
        publish(path, **kwargs)

    monkeypatch.setattr(forget, "commit_memory_content", edit_before_commit)
    with pytest.raises(forget.MemoryWriteConflictError):
        forget.forget_memory_entries(
            config=MemoryConfig(tmp_path),
            origins=MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite"),
            agent_id="main",
            session_ids=["target"],
        )
    assert corpus.read_bytes() == edited
    assert list(corpus.parent.iterdir()) == [corpus]
