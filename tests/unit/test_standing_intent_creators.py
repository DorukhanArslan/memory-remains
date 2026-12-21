"""An existing reminder needs a known creator before it can enter the model context."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.standing_intents import IntentAudience, StandingIntentStore

ALICE = IntentAudience("chat", "alice", "room")
BOB = IntentAudience("chat", "bob", "room")
NOW = 1_800_000_000_000
PARAMS = {"description": "First note.", "triggerKeywords": ["calendar"], "maxFires": 1}


def _amend(store, ident, *, creator=None, details=None):
    with closing(sqlite3.connect(store.path)) as db, db:
        if creator is not None:
            db.execute("UPDATE intents SET creator=? WHERE id=?", (creator, ident))
        if details is not None:
            value = details if isinstance(details, str) else json.dumps(details)
            db.execute("UPDATE intents SET details=? WHERE id=?", (value, ident))


def _row(store, ident):
    with closing(sqlite3.connect(store.path)) as db:
        return db.execute("SELECT * FROM intents WHERE id=?", (ident,)).fetchone()


@pytest.mark.parametrize("sender_scope", ["sender", "anyone"])
@pytest.mark.parametrize(
    "creator",
    [
        "", "unknown", "null", "[]", "invalid-json", b"unknown", '"alice"', '{"sender":"alice"}',
        '["chat","default",null]', '["chat","default",""]', '["chat","default","  "]',
        '["chat","default","unknown"]', '["chat","default","UnKnOwN"]',
        '["chat","default","  UNKNOWN  "]', '["chat","default",7]', '["chat","default","alice",1]',
        '["chat","default","bob"]', '["chat","other","alice"]', '["elsewhere","default","alice"]',
        '["","default","alice"]', '["chat","","alice"]',
    ],
)
def test_unrecognized_owner_cannot_spend_an_existing_reminder(tmp_path, creator, sender_scope):
    path = tmp_path / "intents.sqlite"
    store = StandingIntentStore(path, "main")
    params = {**PARAMS, "senderScope": sender_scope}
    first = store.create(params, ALICE, "old", NOW)
    second = store.create({**params, "description": "Second note."}, BOB, "new", NOW + 1)
    _amend(store, first["id"], creator=creator)
    original = _row(store, first["id"])
    reopened = StandingIntentStore(path, "main")
    recipient = ALICE if sender_scope == "sender" else BOB
    expected = [] if sender_scope == "sender" else [second["id"]]
    assert [r["id"] for r in reopened.match("calendar", recipient, NOW + 2)] == expected
    assert _row(reopened, first["id"]) == original
    assert reopened.cancel(first["id"], BOB, NOW + 3)["status"] == "cancelled"


@pytest.mark.parametrize(
    "damage",
    ["absent", "empty", "unknown", "different", "not-text", "wrong-id", "broken-json", "not-object"],
)
def test_invalid_details_cannot_skip_or_claim_a_valid_neighbor(tmp_path, damage):
    store = StandingIntentStore(tmp_path / "intents.sqlite", "main")
    first = store.create(PARAMS, ALICE, "old", NOW)
    second = store.create({**PARAMS, "description": "Valid note."}, ALICE, "new", NOW + 1)
    with closing(sqlite3.connect(store.path)) as db:
        raw, = db.execute("SELECT details FROM intents WHERE id=?", (first["id"],)).fetchone()
    details = json.loads(raw)
    if damage == "absent":
        del details["creatorSender"]
    elif damage == "wrong-id":
        details["id"] = second["id"]
    elif damage in {"broken-json", "not-object"}:
        details = "{" if damage == "broken-json" else "[]"
    else:
        details["creatorSender"] = {"empty": "", "unknown": "Unknown", "different": "alice2", "not-text": 7}[damage]
    _amend(store, first["id"], details=details)
    original = _row(store, first["id"])
    match, = store.match("calendar", ALICE, NOW + 2)
    assert match["id"] == second["id"] and match["description"] == "Valid note."
    assert match["status"] == "done" and match["fireCount"] == 1
    assert _row(store, first["id"]) == original
    assert not store.match("calendar", ALICE, NOW + 3)


@pytest.mark.parametrize("scope", ["channel", "conversation", "anywhere"])
@pytest.mark.parametrize("keyword", ["calendar", "\u4f1a\u8bae"])
def test_shared_reminder_keeps_the_creator_and_only_one_recipient_claims_it(tmp_path, scope, keyword):
    store = StandingIntentStore(tmp_path / "intents.sqlite", "main")
    creator = IntentAudience("Chat", "\u0130pek", "room")
    recipient = IntentAudience("other", "alice", "another room", "alternate") if scope == "anywhere" else BOB
    saved = store.create(
        {**PARAMS, "triggerKeywords": [keyword], "senderScope": "anyone", "scope": scope}, creator, "old", NOW,
    )
    # JSON formatting and Unicode escape choices do not change the identity.
    _amend(store, saved["id"], creator='["chat","default","\u0130pek"]')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: store.match(keyword, recipient, NOW + 1), range(2)))
    fired, = [match for result in results for match in result]
    assert fired["id"] == saved["id"] and fired["creatorSender"] == "\u0130pek"
    assert fired["status"] == "done" and fired["fireCount"] == 1


@pytest.mark.parametrize("keyword", ["calendar", "\u4f1a\u8bae"])
def test_reopened_host_omits_unknown_creator_and_preserves_the_budget(tmp_path, keyword):
    session = SessionState.new(session_key="agent:main:chat:direct:alice", session_id="local")
    with HostKit.open(tmp_path, now_ms=lambda: NOW) as kit:
        create = {**PARAMS, "action": "create", "triggerKeywords": [keyword]}
        saved = kit.dispatch("intent", create, session=session, intent_audience=ALICE)["intent"]
        _amend(kit._intents, saved["id"], creator='["chat","default","unknown"]')
    with HostKit.open(tmp_path, now_ms=lambda: NOW + 1) as kit:
        assert not kit.matching_reminders(session, keyword, ALICE)
        listed = kit.dispatch("intent", {"action": "list"}, session=session, intent_audience=BOB)
        assert listed["intents"] == [saved]
        _amend(kit._intents, saved["id"], creator=ALICE.sender_scope())
        assert "First note." in kit.matching_reminders(session, keyword, ALICE)
        assert not kit.matching_reminders(session, keyword, ALICE)


def test_nullable_import_skips_missing_creator_without_removing_the_row(tmp_path):
    store = StandingIntentStore(tmp_path / "intents.sqlite", "main")
    old = store.create(PARAMS, ALICE, "old", NOW)
    second = store.create(PARAMS, ALICE, "new", NOW + 1)
    with closing(sqlite3.connect(store.path)) as db, db:
        # The SDK normally requires a creator. Model a nullable imported table.
        db.execute("ALTER TABLE intents RENAME TO source")
        db.execute("CREATE TABLE intents AS SELECT * FROM source WHERE 0")
        db.execute("INSERT INTO intents (rowid, id, agent, creator, channel, sender, created, expires, "
                   "status, fires, last_fired, cooldown, max_fires, details) SELECT rowid, * FROM source")
        db.execute("UPDATE intents SET creator=NULL WHERE id=?", (old["id"],))
    original = _row(store, old["id"])
    visible, = store.match("calendar", ALICE, NOW + 2)
    assert visible["id"] == second["id"]
    assert _row(store, old["id"]) == original


@pytest.mark.parametrize(
    "scope, shared, damage, recipient",
    [
        ("conversation", False, "sender", BOB),
        ("conversation", False, "channel", IntentAudience("chat", "alice", "elsewhere")),
        ("conversation", False, "both", IntentAudience("other", "bob", "away")),
        ("conversation", True, "channel", IntentAudience("chat", "bob", "elsewhere")),
        ("conversation", True, "replace", IntentAudience("chat", "bob", "elsewhere")),
        ("conversation", False, "widen", IntentAudience("chat", "alice", "elsewhere")),
        ("channel", True, "channel", IntentAudience("other", "bob", "away")),
        ("channel", False, "sender", BOB),
        ("anywhere", False, "sender", IntentAudience("other", "bob", "away")),
    ],
)
def test_lost_recipient_binding_cannot_widen_a_stored_reminder(tmp_path, scope, shared, damage, recipient):
    store = StandingIntentStore(tmp_path / "intents.sqlite", "main")
    params = {**PARAMS, "scope": scope, "senderScope": "anyone" if shared else "sender"}
    first = store.create(params, ALICE, "old", NOW)
    second = store.create({**PARAMS, "description": "For the recipient."}, recipient, "new", NOW + 1)
    with closing(sqlite3.connect(store.path)) as db, db:
        if damage in {"sender", "both"}:
            db.execute("UPDATE intents SET sender=NULL WHERE id=?", (first["id"],))
        if damage in {"channel", "both", "replace", "widen"}:
            bound = {"replace": recipient.channel_scope("conversation"), "widen": recipient.channel_scope("channel")}
            db.execute("UPDATE intents SET channel=? WHERE id=?", (bound.get(damage), first["id"]))
    original = _row(store, first["id"])
    reopened = StandingIntentStore(store.path, "main")
    visible, = reopened.match("calendar", recipient, NOW + 2)
    assert visible["id"] == second["id"]
    assert _row(reopened, first["id"]) == original


@pytest.mark.parametrize("key", ["scope", "channelScope", "senderScope"])
@pytest.mark.parametrize("shared", [True, False])
def test_absent_scope_fields_do_not_authorize_a_match(tmp_path, key, shared):
    store = StandingIntentStore(tmp_path / "intents.sqlite", "main")
    params = {**PARAMS, "scope": "anywhere" if shared else "conversation", "senderScope": "anyone" if shared else "sender"}
    saved = store.create(params, ALICE, "old", NOW)
    with closing(sqlite3.connect(store.path)) as db:
        details = json.loads(db.execute("SELECT details FROM intents").fetchone()[0])
    del details[key]
    _amend(store, saved["id"], details=details)
    original = _row(store, saved["id"])
    assert store.match("calendar", BOB if shared else ALICE, NOW + 1) == []
    assert _row(store, saved["id"]) == original
