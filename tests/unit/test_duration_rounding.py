"""Single-round duration parsing and its persisted task, scheduler and TTL callers."""

import pytest

from memory_remains import HostKit, SessionState
from memory_remains.automation import FileAutomationStore
from memory_remains.heartbeat import parse_duration_ms, resolve_heartbeat_interval_ms
from memory_remains.heartbeat_migration import migrate_heartbeat_tasks
from memory_remains.tool_result_projection import resolve_cache_ttl_pruning_settings


SAFE = 2**53 - 1
DIGITS = "0" * 97 + "1"
BELOW_HALF = "0.000499999999999999999s"
OVERLONG = "0" + DIGITS + "ms"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.5s", 500),
        ("0.5005s", 501),
        ("2.0235s", 2024),
        ("2023.5ms", 2024),
        ("2s23.49999999999999999ms", 2023),
        ("1h0.00049999999999999s", 3_600_000),
        ("0.4ms0.4ms", 1),
        ("0.1ms" * 5, 1),
        ("0.1111s0.3894s", 501),
        ("  1H30M  ", 5_400_000),
        ("1ms" * 40, 40),
        ("1.25d", 108_000_000),
        (BELOW_HALF, 0),
        ("0.5" + "0" * 95 + "ms", 1),
        ("0.4" + "9" * 95 + "ms", 0),
        (DIGITS + "ms", 1),
        (DIGITS, 1),
        ("9007199254740990ms0.25ms0.25ms", SAFE),
        ("9007199254740990ms1ms", SAFE),
        ("9007199254740991.499999ms", SAFE),
    ],
)
def test_round_total_once_with_bounded_decimal_segments(raw, expected):
    assert parse_duration_ms(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        OVERLONG,
        "0" + DIGITS,
        "1s" + OVERLONG,
        OVERLONG + "1s",
        "0.5" + "0" * 96 + "ms",
        "9007199254740991.5ms",
        "9007199254740991ms0.25ms0.25ms",
        "9007199254740990ms10ms",
    ],
)
def test_reject_overlong_segment_or_unsafe_rounded_total(raw):
    with pytest.raises(ValueError, match="^Invalid duration"):
        parse_duration_ms(raw)


def test_bare_number_counts_the_selected_unit():
    assert parse_duration_ms("0" + DIGITS, default_unit="s") == 1000
    assert parse_duration_ms("0" + DIGITS + "s", default_unit="ms") == 1000
    assert resolve_heartbeat_interval_ms("0" + DIGITS) == 60_000
    assert resolve_heartbeat_interval_ms("00" + DIGITS) is None


@pytest.mark.parametrize("bad", [BELOW_HALF, OVERLONG, "1s" + OVERLONG])
def test_invalid_interval_leaves_all_source_tasks_and_existing_revision_intact(tmp_path, bad):
    store = FileAutomationStore(tmp_path)
    source = (
        "tasks:\n  - name: regular\n    interval: 1h\n    prompt: Watch queue\n"
        f"  - name: fractional\n    interval: {bad}\n    prompt: Inspect queue\n"
    )
    store.write_scratch("main", source, now_ms=1000)
    before = store.path.read_bytes()
    result = migrate_heartbeat_tasks(store, now_ms=2000)
    assert result.warnings and not result.changes
    assert store.path.read_bytes() == before
    assert FileAutomationStore(tmp_path).list_jobs() == []


@pytest.mark.parametrize(
    ("raw", "expected"), [("0.5005s", 501), ("2s23.49999999999999999ms", 2023)]
)
def test_migration_persists_the_rounded_interval_once(tmp_path, raw, expected):
    store = FileAutomationStore(tmp_path)
    source = f"tasks:\n  - name: check\n    interval: {raw}\n    prompt: Check once\n"
    store.write_scratch("main", source, now_ms=1000)
    assert not migrate_heartbeat_tasks(store, now_ms=2000).warnings
    reopened = FileAutomationStore(tmp_path)
    (job,) = reopened.list_jobs()
    assert job.every_ms == expected
    assert not migrate_heartbeat_tasks(reopened, now_ms=3000).changes
    assert reopened.list_jobs() == [job]


def test_worker_keeps_the_slot_for_an_equivalent_interval(tmp_path):
    session = SessionState.new(session_key="agent:main:main", session_id="local")
    now = 1000
    with HostKit.open(tmp_path, now_ms=lambda: now) as kit:
        worker = kit.heartbeat_scheduler(session, reply=lambda run: None)
        try:
            first = worker.schedule("check", "Watch queue", every="0.5005s")
            now = 1100
            same = worker.schedule("check", "Watch queue", every="501ms")
            assert first.id == same.id and first.next_run_at_ms == same.next_run_at_ms == 1501
            with pytest.raises(ValueError, match="positive interval"):
                worker.schedule("check", "Watch queue", every=BELOW_HALF)
            assert FileAutomationStore(tmp_path).list_jobs() == [same]
        finally:
            worker.close()


@pytest.mark.parametrize(
    ("ttl", "expected"), [("0.5005s", 501), (OVERLONG, 300_000), ("2", 120_000)]
)
def test_cache_ttl_rounding_and_invalid_duration_fallback(ttl, expected):
    settings = resolve_cache_ttl_pruning_settings({"mode": "cache-ttl", "ttl": ttl})
    assert settings.ttl_ms == expected
