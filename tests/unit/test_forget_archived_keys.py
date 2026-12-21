"""Forget selectors from a host-supplied retained session inventory."""

import pytest

from memory_remains.config import MemoryConfig
from memory_remains.consolidation import (
    MemoryEntryOrigin,
    MemoryEntryOriginLedger,
    SessionArchive,
    SessionInstance,
    forget_memory_entries,
    resolve_memory_session_targets,
)
from memory_remains.flags import FeatureFlags
from memory_remains.index.sqlite_store import SQLiteMemoryStore
from memory_remains.workspace import MemoryWorkspace

KEY = "agent:main:source-session"
PEER_KEY = "agent:peer:source-session"
OLD = "source-" + "x" * 300
ARCHIVE = SessionArchive(OLD, KEY, 1000)
LATER = SessionArchive("later", KEY, 2000)
LIVE = SessionInstance("main", "active", KEY, 3000)


def _targets(*selectors, archives=(ARCHIVE,), instances=(), agent="main", **filters):
    targets = resolve_memory_session_targets(
        agent, session_ids=selectors, archives=archives, instances=instances, **filters
    )
    return [(t.session_id, t.session_key, t.resolution) for t in targets]


@pytest.mark.parametrize("selectors", [(KEY,), (OLD,), (KEY, OLD, KEY)], ids=["key", "id", "both"])
def test_retained_session_resolves_once_by_exact_id_or_key(selectors):
    assert _targets(*selectors) == [(OLD, KEY, "archived")]
    assert _targets(*selectors, since=1001) == []
    assert _targets(*selectors, since=1000) == [(OLD, KEY, "archived")]


def test_known_archive_keys_do_not_create_unknown_tombstones_after_date_filtering():
    assert _targets(KEY, "unknown", since=1001) == [("unknown", None, "unresolved")]
    assert _targets(hook_sources=["gmail"], participants=["member"]) == []
    assert _targets(KEY.upper()) == [(KEY.upper(), None, "unresolved")]


def test_reused_key_matches_all_retained_ids_with_live_precedence_and_creation_order():
    earlier = SessionArchive("earlier", KEY, 500)
    old_live = SessionArchive(LIVE.session_id, KEY, 2500)
    archives = [old_live, LATER, ARCHIVE, earlier, ARCHIVE]
    assert _targets(KEY, archives=archives, instances=[LIVE]) == [
        ("active", KEY, "live"),
        ("earlier", KEY, "archived"),
        (OLD, KEY, "archived"),
        ("later", KEY, "archived"),
    ]
    assert _targets(KEY, archives=archives, instances=[LIVE], since=1500) == [
        ("active", KEY, "live"),
        ("later", KEY, "archived"),
    ]


@pytest.mark.parametrize("opaque_live", [False, True])
def test_opaque_session_id_equal_to_an_owned_key_matches_both_identities(opaque_live):
    alternate = "agent:main:other"
    instances = [SessionInstance("main", KEY, alternate, 500)] if opaque_live else []
    archives = [ARCHIVE] if opaque_live else [ARCHIVE, SessionArchive(KEY, alternate, 500)]
    assert _targets(KEY, instances=instances, archives=archives) == [
        (KEY, alternate, "live" if opaque_live else "archived"),
        (OLD, KEY, "archived"),
    ]


def test_foreign_archive_id_cannot_substitute_for_an_owned_key_or_live_result():
    foreign = SessionArchive(KEY, PEER_KEY, 200)
    assert _targets(KEY, archives=[foreign, ARCHIVE], instances=[LIVE]) == [
        ("active", KEY, "live"),
        (OLD, KEY, "archived"),
    ]
    assert _targets(KEY, archives=[foreign]) == [(KEY, None, "unresolved")]
    # An opaque ID may itself look like a different agent's key.
    assert _targets(PEER_KEY, archives=[SessionArchive(PEER_KEY, KEY, 300)]) == [
        (PEER_KEY, KEY, "archived")
    ]


@pytest.mark.parametrize(
    "key",
    [
        "agent:peer:source",
        "agent::source",
        "agent:main",
        "agent:main:",
        "agent:main::source",
        "agent:main:   ",
        "agent: main :source",
        "agent:main!:source",
        " agent:peer:source",
        "unscoped",
    ],
)
def test_ambiguous_or_foreign_archive_keys_cannot_expand_to_a_local_id(key):
    assert _targets(key, archives=[SessionArchive(OLD, key, 200)]) == [(key, None, "unresolved")]


def test_ledger_owners_do_not_collapse_to_the_same_catalog_path():
    key = "agent:team.ops:task"
    archive = SessionArchive(OLD, key, 200)
    assert _targets(key, agent="team-ops", archives=[archive]) == [(key, None, "unresolved")]
    assert _targets(key, agent=" Team.Ops ", archives=[archive]) == [(OLD, key, "archived")]


def test_unscoped_archive_key_requires_host_owner_but_literal_id_stays_compatible():
    key = "local-task"
    assert _targets(OLD, archives=[SessionArchive(OLD, key, 100)]) == [(OLD, key, "archived")]
    owned = SessionArchive(OLD, key, 100, agent_id="Main")
    assert _targets(key, archives=[owned]) == [(OLD, key, "archived")]
    assert _targets(key, agent="peer", archives=[owned]) == [(key, None, "unresolved")]


@pytest.mark.parametrize("owner,key", [("peer", KEY), ("main", PEER_KEY), ("main", "agent::task")])
def test_disagreeing_or_malformed_archive_scope_cannot_claim_an_id(owner, key):
    archive = SessionArchive(OLD, key, 100, agent_id=owner)
    assert _targets(key, OLD, archives=[archive]) == [
        (key, None, "unresolved"),
        (OLD, None, "unresolved"),
    ]


@pytest.mark.parametrize(
    "selectors,live,since,removed",
    [
        ([KEY], [], None, {OLD}),
        ([KEY], [LIVE], None, {OLD, "active"}),
        ([KEY], [LIVE], 1500, {"active"}),
        ([KEY], [], 1500, set()),
        ([PEER_KEY], [], None, set()),
    ],
    ids=["archived", "reused", "new-live-only", "expired", "foreign"],
)
def test_forget_archived_key_removes_only_owned_facts_through_reindex_and_retry(
    tmp_path, selectors, live, since, removed
):
    root = tmp_path / "workspace"
    root.mkdir()
    note = root / "MEMORY.md"
    tokens = {OLD: "Aquamarine", "active": "Cinnamon", "kept": "Violet"}
    origins = MemoryEntryOriginLedger(lambda _: tmp_path / "ledger.sqlite")
    rows = []
    content = "# Facts\n\n"
    for i, (sid, word) in enumerate(tokens.items()):
        entry = f"source-{i}"
        content += f"<!-- memory-remains-memory-promotion:{entry} -->\n- {word} fact.\n"
        key = KEY if sid != "kept" else "agent:main:unrelated"
        rows.append(MemoryEntryOrigin(entry, "main", sid, key, "owner", 1))
    note.write_text(content, encoding="utf-8")
    origins.record("main", rows)
    other = MemoryEntryOrigin("foreign", "peer", OLD, PEER_KEY, "owner", 1)
    origins.record("peer", [other])
    cfg = MemoryConfig(
        root, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )
    store = SQLiteMemoryStore(cfg, None, revision_fence=origins.revision_fence("main"))
    workspace = MemoryWorkspace(root)
    assert store.reindex(workspace) == 1

    def forget(*, dry_run=False):
        return forget_memory_entries(
            config=cfg,
            origins=origins,
            store=store,
            agent_id="main",
            now_ms=5000,
            session_ids=selectors,
            since=since,
            dry_run=dry_run,
            instances=[*live, SessionInstance("peer", "kept", PEER_KEY, 1000)],
            archives=[ARCHIVE, SessionArchive("kept", PEER_KEY, 1000)],
        )

    def assert_visible(expected):
        text = note.read_text(encoding="utf-8")
        assert {sid for sid, word in tokens.items() if word in text} == expected
        assert {o.session_id for o in origins.list("main")} == expected
        for sid, word in tokens.items():
            hits = store.search(word, min_score=0)
            assert any(word in hit.snippet for hit in hits) == (sid in expected)
        assert origins.list("peer") == [other]
        assert origins.list_session_tombstones("peer") == []

    before = origins.index_revision("main")
    preview = forget(dry_run=True)
    assert_visible(set(tokens))
    assert origins.list_session_tombstones("main") == []
    assert origins.index_revision("main") == before
    report = forget()
    assert report.session_ids == preview.session_ids
    assert report.byte_ranges == preview.byte_ranges
    assert not report.refusals
    # A foreign key remains an unknown literal selector in the caller's namespace.
    expected_markers = {PEER_KEY} if selectors == [PEER_KEY] else removed
    markers = origins.list_session_tombstones("main")
    assert {t.session_id for t in markers} == expected_markers
    store.reindex(workspace)
    assert_visible(set(tokens) - removed)
    revision = origins.index_revision("main")
    retry = forget()
    assert not retry.refusals and not retry.byte_ranges
    assert origins.list_session_tombstones("main") == markers
    assert origins.index_revision("main") == revision
    assert_visible(set(tokens) - removed)


@pytest.mark.parametrize("created_at", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("kind", ["archive-key", "archive-id", "live-key"])
@pytest.mark.parametrize("dry_run", [True, False], ids=["preview", "apply"])
def test_bounded_forget_refuses_unknown_creation_time_before_any_write(
    tmp_path, created_at, kind, dry_run
):
    workspace = MemoryWorkspace(tmp_path)
    note = tmp_path / "MEMORY.md"
    original = "<!-- memory-remains-memory-promotion:marker -->\n- Aquamarine fact.\n"
    note.write_text(original, encoding="utf-8")
    origins = MemoryEntryOriginLedger(lambda _: tmp_path / "origins.sqlite")
    evidence = MemoryEntryOrigin("marker", "main", OLD, KEY, "owner", 1)
    origins.record("main", [evidence])
    cfg = MemoryConfig(
        tmp_path, store_path=tmp_path / "index.sqlite", flags=FeatureFlags(vector_search=False)
    )
    store = SQLiteMemoryStore(cfg, None, revision_fence=origins.revision_fence("main"))
    assert store.reindex(workspace) == 1
    before = origins.index_revision("main")
    live = kind == "live-key"
    with pytest.raises(ValueError, match="creation time"):
        forget_memory_entries(
            config=cfg,
            origins=origins,
            store=store,
            agent_id="main",
            since=5000,
            dry_run=dry_run,
            session_ids=[OLD if kind == "archive-id" else KEY],
            instances=[SessionInstance("main", OLD, KEY, created_at)] if live else [],
            archives=[] if live else [SessionArchive(OLD, KEY, created_at)],
        )
    assert origins.index_revision("main") == before
    assert origins.list_session_tombstones("main") == []
    assert origins.list("main") == [evidence]
    assert note.read_text(encoding="utf-8") == original
    assert any("Aquamarine" in hit.snippet for hit in store.search("Aquamarine", min_score=0))


def test_unrelated_dates_do_not_block_a_valid_key_or_negative_epoch():
    owned = SessionArchive(OLD, KEY, -50)
    unrelated = SessionArchive("other", "agent:main:other", float("inf"))
    foreign = SessionArchive("foreign", PEER_KEY, float("nan"))
    archives = [owned, unrelated, foreign]
    assert _targets(KEY, archives=archives, since=-50) == [(OLD, KEY, "archived")]
    assert _targets(KEY, archives=archives, since=-49) == []
