"""Forget reports selected transcript writes without editing unattributable notes."""

from dataclasses import replace
import sys

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation.forget import forget_memory_entries
from memory_remains.consolidation.origins import MemoryEntryOriginLedger
from memory_remains.consolidation.session_ingestion import SessionCorpusEntry

STAMP = "2026-08-26T12-35-00.000Z"
OBSERVED = 1_787_747_696_000
LIVE = (
    b'{"type":"message","message":{"role":"assistant","timestamp":1787747696000,"content":['
    b'{"type":"toolCall","name":"write","arguments":{"path":"USER.md"}},'
    b'{"type":"toolCall","name":"apply_patch","arguments":{"input":"*** Update File: MEMORY.md"}},'
    b'{"type":"toolCall","name":"edit","input":{"file_path":"memory/profile.md"}},'
    b'{"type":"toolCall","name":"apply_patch","arguments":{"changes":[{"path":"memory/structured.md"}]}},'
    b'{"type":"toolCall","name":"write","arguments":{"path":"README.md"}},'
    b'{"type":"toolCall","name":"read","arguments":{"path":"memory/ignored.md"}}]}}\r\n'
)
ARCHIVED = (
    b'{"type":"message","timestamp":1787747696001,"message":{"role":"assistant","content":['
    b'{"type":"tool_use","name":"edit","input":{"filePath":"memory/archive.md"}}]}}\r\n'
)


def _compress(raw):
    if sys.version_info >= (3, 14):
        from compression import zstd

        return zstd.compress(raw)
    import zstandard

    return zstandard.ZstdCompressor().compress(raw)


def _entry(path, *, session="target"):
    return SessionCorpusEntry(
        "main", session, str(path), session_kind="unknown", artifact_kind="archive-artifact",
    )


def _exercise(root, entries, expected, *, shared_ledger=False):
    note = root / "MEMORY.md"
    original = b"# Curated memory\r\nKeep this note as written.\n"
    note.write_bytes(original)
    ledger = MemoryEntryOriginLedger(lambda agent: root / ("ledger.sqlite" if shared_ledger else f"{agent}.sqlite"))
    for preview in (True, False):
        report = forget_memory_entries(
            config=MemoryConfig(root), agent_id="main", session_ids=["target"],
            origins=ledger, corpus_entries=lambda _: entries, dry_run=preview,
        )
        assert report.curated_writes == [
            {"relativePath": path, "observedAt": ms} for path, ms in expected
        ]
        assert report.artifacts["memoryFiles"] == 0 and not report.byte_ranges
        assert note.read_bytes() == original
        assert [row.session_id for row in ledger.list_session_tombstones("main")] == (
            [] if preview else ["target"]
        )


@pytest.mark.parametrize("suffix", [
    f"deleted.{STAMP}", f"deleted.{STAMP}.zst", f"reset.{STAMP}.zst", f"reset.{STAMP}.{'a' * 32}.zst",
])
def test_selected_live_and_archived_writes_match_without_an_observer(tmp_path, suffix):
    sessions = tmp_path / "agents/main/sessions"
    sessions.mkdir(parents=True)
    live = sessions / "target.jsonl"
    live.write_bytes(LIVE)
    archive = sessions / f"target.jsonl.{suffix}"
    payload = _compress(ARCHIVED) if suffix.endswith(".zst") else ARCHIVED
    archive.write_bytes(payload)
    neighbor = sessions / f"other.jsonl.{suffix}"
    other = ARCHIVED.replace(b"archive.md", b"other.md")
    neighbor.write_bytes(_compress(other) if suffix.endswith(".zst") else other)
    _exercise(tmp_path, [
        SessionCorpusEntry("main", "target", str(live)), _entry(archive), _entry(neighbor, session="other"),
    ], [
        ("MEMORY.md", OBSERVED), ("memory/archive.md", OBSERVED + 1), ("memory/profile.md", OBSERVED),
        ("memory/structured.md", OBSERVED), ("USER.md", OBSERVED),
    ])
    assert archive.read_bytes() == payload and live.read_bytes() == LIVE


def test_registered_owner_wins_over_archive_basename_and_frames_are_one_transcript(tmp_path):
    path = tmp_path / f"renamed.jsonl.deleted.{STAMP}.zst"
    body = ARCHIVED.replace(b"archive.md", "caf\u00e9.md".encode())
    split = body.index("\u00e9".encode()) + 1
    original = _compress(body[:split]) + _compress(body[split:] + ARCHIVED)
    path.write_bytes(original)
    _exercise(tmp_path, [_entry(path)], [
        ("memory/archive.md", OBSERVED + 1), ("memory/caf\u00e9.md", OBSERVED + 1),
    ])
    assert path.read_bytes() == original


@pytest.mark.parametrize("damage", ["partial", "trailing", "invalid-utf8", "plain", "missing"])
def test_unreadable_archive_never_reports_a_valid_prefix(tmp_path, damage):
    path = tmp_path / f"target.jsonl.reset.{STAMP}.zst"
    if damage != "missing":
        data = {
            "partial": _compress(ARCHIVED) + _compress(ARCHIVED)[:-1],
            "trailing": _compress(ARCHIVED) + b"invalid frame",
            "invalid-utf8": _compress(ARCHIVED + b"\xff"),
            "plain": ARCHIVED,
        }[damage]
        path.write_bytes(data)
    _exercise(tmp_path, [_entry(path)], [])
    if damage != "missing":
        assert path.read_bytes() == data


@pytest.mark.parametrize("case", [
    "agent", "key", "directory", "store", "other", "alias-ledger", "symlink", "not-an-archive",
    "sqlite", "backup", "invalid-name",
])
def test_only_matching_file_archive_owners_may_contribute_writes(tmp_path, case):
    path = tmp_path / f"target.jsonl.reset.{STAMP}.zst"
    if case == "directory":
        path = tmp_path / "agents/other/sessions" / path.name
        path.parent.mkdir(parents=True)
    if case == "backup":
        path = tmp_path / f"target.jsonl.bak.{STAMP}.zst"
    if case == "invalid-name":
        path = tmp_path / "target.jsonl.reset.unknown.zst"
    if case == "symlink":
        path.symlink_to(tmp_path / "other-file")
    path.write_bytes(_compress(ARCHIVED))
    fields = {
        "agent": {"agent_id": "other"},
        "key": {"session_key": "agent:other:target"},
        "store": {"store_path": str(tmp_path / "agents/other/sessions/sessions.json")},
        "other": {"session_id": "other"},
        "alias-ledger": {"agent_id": "MAIN"},
        "not-an-archive": {"artifact_kind": "active-session"},
        "sqlite": {"transcript_source": "sqlite"},
    }
    _exercise(tmp_path, [replace(_entry(path), **fields.get(case, {}))], [])


def test_same_ledger_owner_alias_reports_the_registered_session(tmp_path):
    path = tmp_path / f"target.jsonl.reset.{STAMP}.zst"
    path.write_bytes(_compress(ARCHIVED))
    row = replace(_entry(path), agent_id="MAIN", session_key="agent:MAIN:chat")
    _exercise(tmp_path, [row], [("memory/archive.md", OBSERVED + 1)], shared_ledger=True)


def test_unavailable_codec_does_not_hide_plain_observations(tmp_path, monkeypatch):
    from memory_remains import session_archive_codec

    def unavailable(*args, **kwargs):
        raise ImportError("No local decoder")

    path = tmp_path / f"target.jsonl.deleted.{STAMP}.zst"
    path.write_bytes(_compress(ARCHIVED))
    live = tmp_path / "target.jsonl"
    live.write_bytes(ARCHIVED.replace(b"archive.md", b"plain.md"))
    monkeypatch.setattr(session_archive_codec, "decode_session_transcript_bytes", unavailable)
    _exercise(tmp_path, [_entry(path), SessionCorpusEntry("main", "target", str(live))],
              [("memory/plain.md", OBSERVED + 1)])


def test_unselected_compressed_archives_are_not_opened_for_observation(tmp_path, monkeypatch):
    from memory_remains.consolidation import forget

    path = tmp_path / f"other.jsonl.reset.{STAMP}.zst"
    path.write_bytes(_compress(ARCHIVED))
    reads = []
    monkeypatch.setattr(forget, "_read_session_transcript_source", reads.append, raising=False)
    _exercise(tmp_path, [_entry(path, session="other")], [])
    assert not reads
