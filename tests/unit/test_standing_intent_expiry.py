"""Standing reminders use the host's selected calendar only when they are created."""

from contextlib import ExitStack, closing
import sqlite3
import time

import pytest

from memory_remains import FeatureFlags, MemoryConfig, SessionState
from memory_remains.host import HostKit
from memory_remains.project_name import workspace_state_dir
from memory_remains.runtime_identity import OPENCLAW_COMPAT_RUNTIME_IDENTITY
from memory_remains.standing_intents import IntentAudience, StandingIntentStore

NOW = 1_796_428_800_000
OWNER = IntentAudience("chat", "alice", "room")
CREATE = {"action": "create", "description": "Check schedule", "triggerKeywords": ["calendar"]}
FUTURE = "expiresAt must be a future ISO 8601 timestamp"
ROLLOVER = "2030-02-30T12:00:00Z"
COMPACT = "20300102T05:00:00Z"
MARCH = 1_898_683_200_000


@pytest.fixture
def dispatcher(tmp_path):
    with ExitStack() as hosts:

        def open_dispatcher(*, compat):
            options = {"identity": OPENCLAW_COMPAT_RUNTIME_IDENTITY} if compat else {}
            config = MemoryConfig(tmp_path, flags=FeatureFlags(vector_search=False))
            kit = hosts.enter_context(
                HostKit.open(tmp_path, config=config, now_ms=lambda: NOW, **options)
            )
            session = SessionState.new(session_key="agent:main:chat:direct:alice", session_id="one")
            return kit.dispatcher(session, intent_audience=OWNER)

        yield open_dispatcher


@pytest.mark.parametrize(
    "stamp,expected",
    [
        (ROLLOVER, MARCH),
        (COMPACT, FUTURE),
        ("2030-01-02T05:00:00Z", 1_893_560_400_000),
        ("2020-01-01T05:00:00Z", FUTURE),
        ("tomorrow", FUTURE),
        ("2030-02-01T02:30:00+03:00", 1_896_132_600_000),
        ("2027-02-29T00:00:00Z", 1_803_859_200_000),
        ("2028-02-29T00:00:00Z", 1_835_395_200_000),
        ("2030-01-02T24:00Z", 1_893_628_800_000),
        ("2030-01-02T05:00:00.12345678912Z", 1_893_560_400_123),
        ("2030-01-02T05:00:00.012345678Z", 1_893_560_400_012),
        ("2030-01-02T05:00:00.0123456789Z", 1_893_560_400_123),
        ("2030-01-02T05:00:00.0001234567Z", 1_893_560_400_001),
        ("2030-01-02T24:00:00.0001Z", FUTURE),
        ("2030-02-32T00:00:00Z", FUTURE),
        ("2030-01-02+01:00", FUTURE),
        ("2026-12-05T00:00:00Z", FUTURE),
        ("2026-12-05T00:00:00.001Z", NOW + 1),
        (None, "expiresAt must be an ISO 8601 timestamp"),
        (True, "expiresAt must be an ISO 8601 timestamp"),
    ],
)
def test_openclaw_calendar(dispatcher, stamp, expected):
    dispatch = dispatcher(compat=True)
    result = dispatch("intent", {**CREATE, "expiresAt": stamp})
    if isinstance(expected, str):
        assert result == {"tool": "intent", "status": "error", "error": expected}
        assert dispatch("intent", {"action": "list"})["intents"] == []
    else:
        assert result["intent"]["expiresAt"] == expected


@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_rollover_deadline_after_reopen(tmp_path, dispatcher, delta):
    dispatch = dispatcher(compat=True)
    intent = dispatch("intent", {**CREATE, "expiresAt": ROLLOVER})["intent"]
    assert intent["expiresAt"] == MARCH
    # Reopening in SDK mode must use the persisted deadline without parsing again.
    path = workspace_state_dir(tmp_path) / "standing-intents.sqlite"
    store = StandingIntentStore(path, "main")
    assert [r["id"] for r in store.match("calendar", OWNER, MARCH + delta)] == (
        [intent["id"]] if delta < 0 else []
    )
    (saved,) = store.list(OWNER, MARCH + delta)
    assert saved["expiresAt"] == MARCH
    assert saved["fireCount"] == int(delta < 0)
    assert saved["status"] == ("fired" if delta < 0 else "expired")


def test_invalid_expiry_cannot_write_or_switch_calendars(tmp_path, dispatcher):
    compat = dispatcher(compat=True)
    sdk = dispatcher(compat=False)
    assert (
        sdk("intent", {**CREATE, "expiresAt": ROLLOVER, "identity": "openclaw"})["error"] == FUTURE
    )
    first = sdk("intent", {**CREATE, "expiresAt": COMPACT})["intent"]
    assert first["expiresAt"] == 1_893_560_400_000
    assert compat("intent", {**CREATE, "expiresAt": COMPACT, "identity": "sdk"})["error"] == FUTURE
    assert compat("intent", {"action": "list"})["intents"] == [first]
    path = workspace_state_dir(tmp_path) / "standing-intents.sqlite"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM intent_terms").fetchone() == (1,)


@pytest.mark.parametrize("compat", [False, True])
def test_omitted_expiry_preserves_default(dispatcher, compat):
    dispatch = dispatcher(compat=compat)
    assert dispatch("intent", CREATE)["intent"]["expiresAt"] == NOW + 90 * 86_400_000


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="requires process timezone selection")
def test_local_time_and_utc_dates(dispatcher, monkeypatch):
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "America/New_York")
            time.tzset()
            compat = dispatcher(compat=True)
            sdk = dispatcher(compat=False)
            for stamp, expected in [
                ("2030-02-01", 1_896_134_400_000),
                ("2030-01-02T05:00:00", 1_893_578_400_000),
                ("2030-03-10T02:30", 1_899_358_200_000),
                ("2030-03-10T03:30", 1_899_358_200_000),
                ("2030-11-03T01:30", 1_919_914_200_000),
            ]:
                assert (
                    compat("intent", {**CREATE, "expiresAt": stamp})["intent"]["expiresAt"]
                    == expected
                )
            result = sdk("intent", {**CREATE, "expiresAt": "2030-01-02T05:00:00"})
            assert result["intent"]["expiresAt"] == 1_893_560_400_000
    finally:
        time.tzset()
