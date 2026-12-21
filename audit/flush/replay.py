"""Read-only replay of preflight and file flush admission at the pinned source."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains import memory_flush as flush
from memory_remains.current_time import resolve_cron_style_now, resolve_user_timezone

HOST = "Pacific/Honolulu"
OWNER = "agent:main:main"
NOW = 1735693200000
DRIVER = Path(__file__).with_suffix(".mjs")
SOURCE_LOCK = "ceef19b4c79ffdb03c1aade90e0f7d6ff6a43a31010f6c141d77ec94eb719d81"


def fresh(tokens):
    return {"totalTokens": tokens, "totalTokensFresh": True, "totalTokensVersion": 2}


def cases():
    rows = []

    def add(operation, label, data, scope="ordinary"):
        rows.append(
            {"id": f"{operation}/{label}", "operation": operation, "scope": scope, "input": data}
        )

    def runtime(
        label,
        window,
        tokens,
        *,
        zone="UTC",
        now=NOW,
        prompt="",
        settings=None,
        entry=None,
        scope="ordinary",
        **extra,
    ):
        add(
            "runtime",
            label,
            dict(
                window=window,
                entry=fresh(tokens) if entry is None else entry,
                now=now,
                zone=zone,
                settings=settings or {},
                prompt=prompt,
                **extra,
            ),
            scope,
        )

    # These fixture points straddle the reserve, soft-margin and 85 percent transitions.
    # No expected value from either implementation is injected into the comparison.
    boundaries = [
        (1, 0),
        (2, 0),
        (3, 1),
        (4, 2),
        (5, 2),
        (7, 2),
        (10, 4),
        (64, 24),
        (257, 97),
        (2048, 768),
        (8000, 3000),
        (10667, 4001),
        (79999, 56000),
        (80000, 56000),
        (80001, 56001),
        (133334, 109333),
        (200000, 166000),
    ]
    for window, early in boundaries:
        add("reserve", str(window), dict(contextTokenBudget=window, reserveTokens=20000))
        for total in sorted({max(early - 1, 0), early, early + 1}):
            runtime(f"w{window}-t{total}", window, total)
    for name, window, reserve, minimum in [
        ("small", 64, 16, None),
        ("fraction", 127.9, 17.9, 0.1),
        ("zero", 0, 0, None),
        ("clamp", -1, -1, None),
        ("over", 16, 32, None),
        ("server", 128, 32, 110),
        ("above-window", 128, 32, 2048),
        ("wide", 200000, 20000, 0),
        ("no-reserve", 128000, 0, 0),
    ]:
        add(
            "threshold",
            name,
            dict(
                contextWindowTokens=window,
                reserveTokensFloor=reserve,
                minimumThresholdTokens=minimum,
            ),
        )
    for label, value in [
        ("null", None),
        ("boolean", True),
        ("text", "20"),
        ("invalid", "unknown"),
        ("nan", {"number": "NaN"}),
        ("positive-inf", {"number": "Infinity"}),
        ("negative-inf", {"number": "-Infinity"}),
    ]:
        add("threshold", label, dict(contextWindowTokens=value, reserveTokensFloor=20), "invalid")
        add("reserve", label, dict(contextTokenBudget=64, reserveTokens=value), "invalid")
        add("gate", label, dict(entry=fresh(24), threshold=value), "invalid")
        add("snapshot", label, dict(entry=fresh(value), sessionKey=OWNER), "invalid")
        add(
            "gate",
            "projection-" + label,
            dict(entry=fresh(24), tokenCount=value, threshold=24),
            "invalid",
        )
    for label, entry, projection, threshold in [
        ("below", fresh(23), None, 24),
        ("at", fresh(24), None, 24),
        ("above", fresh(25), None, 24),
        ("positive-wins", fresh(23), 24, 24),
        ("decrease", fresh(100), 23, 24),
        ("zero-falls-back", fresh(24), 0, 24),
        ("negative-falls-back", fresh(24), -1, 24),
        ("fraction", fresh(24), 23.99, 24),
        ("fraction-floor", fresh(24), 0.9, 1),
        ("zero-threshold", fresh(100), 25, 0),
        ("no-entry", None, 40, 24),
        ("stale", {**fresh(24), "totalTokensFresh": False}, None, 24),
        ("old-version", {**fresh(24), "totalTokensVersion": 1}, None, 24),
        ("empty", {}, 25, 24),
        ("stale-override", {}, 24, 24),
    ]:
        add("gate", label, dict(entry=entry, tokenCount=projection, threshold=threshold))

    for label, entry in [
        ("absent", {}),
        ("zero", fresh(0)),
        ("negative", fresh(-1)),
        ("fraction", fresh(2.5)),
        ("old", {**fresh(24), "totalTokensVersion": 1}),
        ("not-fresh", {**fresh(24), "totalTokensFresh": False}),
        ("operator", {"createdVia": "operator", "forkSource": {}}),
        ("channel", {"createdVia": "channel", "forkSource": {}}),
        ("explicit", {"createdVia": "channel", "forkSource": {"entryId": "e1"}}),
        ("spawned", {"createdVia": "channel", "forkSource": {}, "spawnDepth": 1}),
    ]:
        add("snapshot", label, dict(entry=entry, sessionKey="agent:main:fork:example"))

    for label, text in [
        ("empty", ""),
        ("blank", " \r\n"),
        ("ascii", "four"),
        ("long", "a" * 97),
        ("trim", "\ufeffhello \u00a0"),
        ("ideographs", "\u6f22\u5b57" * 3),
        ("emoji", "\U0001f680" * 3),
        ("combining", "a\u0301" * 3),
    ]:
        add("prompt", label, dict(prompt=text))
        runtime("prompt-" + label, 64, 23, prompt=text)

    for label, supplied, output, trailing in [
        ("at", 22, 1, []),
        ("below", 21, 1, []),
        ("zero-output", 23, 0, []),
        ("trailing", 20, 2, [{"role": "user", "content": "test"}]),
        (
            "image",
            1,
            2,
            [
                {
                    "role": "user",
                    "content": [{"type": "image", "data": "AA==", "mimeType": "image/png"}],
                }
            ],
        ),
        ("fractional-usage", 20.25, 1.25, []),
    ]:
        add(
            "usage",
            label,
            dict(input=supplied, output=output, trailing=trailing, window=64, prompt="next"),
            "invalid" if "fractional" in label else "ordinary",
        )
    for label, zone, instant in [
        ("west", "America/Los_Angeles", "2025-01-01T01:00:00Z"),
        ("east", "Pacific/Kiritimati", "2024-12-31T11:00:00Z"),
        ("fall-first", "America/New_York", "2025-11-02T05:30:00Z"),
        ("fall-second", "America/New_York", "2025-11-02T06:30:00Z"),
        ("spring-before", "America/New_York", "2025-03-09T06:59:59Z"),
        ("spring-after", "America/New_York", "2025-03-09T07:00:00Z"),
        ("fractional", "Asia/Kathmandu", "2024-12-31T18:15:00Z"),
        ("offset", "+05:45", "2024-12-31T18:15:00Z"),
        ("malformed", "Invalid/Zone", "2025-01-01T01:00:00Z"),
        ("blank", " ", "2025-01-01T01:00:00Z"),
        ("missing", None, "2025-01-01T01:00:00Z"),
    ]:
        now = int(datetime.fromisoformat(instant).timestamp() * 1000)
        add("clock", label, dict(now=now, zone=zone))
        runtime(
            "date-" + label,
            64,
            24,
            zone=zone,
            now=now,
            scope="host-default" if label in ("malformed", "blank", "missing") else "ordinary",
        )
        if label in ("malformed", "blank", "missing"):
            runtime(
                "host-" + label, 64, 24, zone=zone, now=now, adaptHost=True, scope="host-adapted"
            )
    for label, value in [
        ("soft-zero", 0),
        ("too-high", 300),
        ("fraction", 2.5),
        ("malformed", "2"),
        ("negative", -5),
    ]:
        runtime(
            label,
            64,
            24,
            settings={"softThresholdTokens": value},
            scope="invalid" if label in ("malformed", "negative") else "ordinary",
        )
    runtime("fresh-zero", 64, 0, prompt="a" * 100)
    for label, count in (("below", 23), ("at", 24), ("above", 25)):
        add("no-store", label, dict(prompt="a" * (4 * count), window=64), "no-store")
        runtime(
            "missing-total-" + label, 64, None, entry={}, prompt="a" * (4 * count), scope="no-store"
        )
    runtime(
        "old-total",
        64,
        None,
        entry={**fresh(1), "totalTokensVersion": 1},
        prompt="a" * 100,
        scope="no-store",
    )
    runtime(
        "unconfirmed",
        64,
        None,
        entry={**fresh(1), "totalTokensFresh": False},
        prompt="a" * 100,
        scope="no-store",
    )
    runtime("invalid-total", 64, "24", prompt="a" * 100, scope="invalid")
    runtime("recovery-small", 128, 1, recovery=64, scope="recovery")
    runtime("recovery-at", 128, 24, recovery=64, scope="recovery")
    if len({item["id"] for item in rows}) != len(rows):
        raise ValueError("Duplicate replay ID")
    return rows


def observe(operation, x):
    if operation == "reserve":
        return flush.resolve_effective_compaction_reserve_tokens(
            context_token_budget=x["contextTokenBudget"], reserve_tokens=x["reserveTokens"]
        )
    if operation == "threshold":
        return flush.resolve_compaction_threshold(
            context_window_tokens=x["contextWindowTokens"],
            reserve_tokens_floor=x["reserveTokensFloor"],
            minimum_threshold_tokens=x.get("minimumThresholdTokens"),
        )
    if operation == "gate":
        return flush.should_run_memory_flush(
            entry=x["entry"], token_count=x.get("tokenCount"), threshold=x["threshold"]
        )
    if operation == "clock":
        return resolve_cron_style_now(x["now"], x["zone"], "24", host_timezone=HOST)

    window = x.get("recovery", x.get("window", 64))
    zone = x.get("zone", "UTC")
    if x.get("adaptHost"):
        zone, _ = resolve_user_timezone(zone, host_timezone=HOST)
    plan = flush.build_memory_flush_plan_from_config(
        workspace_dir=None,
        now_ms=x.get("now", NOW),
        context_window_tokens=window,
        cfg={
            "agents": {
                "defaults": {
                    "userTimezone": zone,
                    "compaction": {"memoryFlush": x.get("settings", {})},
                }
            }
        },
    )
    events = []
    if operation == "usage":
        events.append(
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": [],
                    "usage": {"input": x["input"], "output": x["output"]},
                },
            }
        )
        events.extend({"type": "message", "message": message} for message in x["trailing"])
    entry = {"sessionId": "flush-audit", **x.get("entry", {})}
    result = flush.resolve_memory_flush_runtime_accounting(
        entry=entry,
        plan=plan,
        context_window_tokens=window,
        session_key=x.get("sessionKey", OWNER),
        transcript_events=events,
        prompt_for_estimate=x.get("prompt", ""),
    )
    if operation == "no-store":
        return {
            "context": result.transcript_prompt_tokens,
            "estimate": result.prompt_token_estimate,
            "projected": result.decision.total_tokens,
        }
    if operation == "runtime":
        return {"started": result.decision.should_flush, "path": plan.relative_path}
    if operation == "snapshot":
        return {
            "fresh": flush.resolve_fresh_session_total_tokens(entry),
            "read": result.read_transcript_usage,
        }
    if operation == "prompt":
        return result.prompt_token_estimate
    if operation == "usage":
        return result.decision.total_tokens
    raise ValueError("Unknown operation " + operation)


def sdk(row):
    def decode(obj):
        return float(obj["number"]) if set(obj) == {"number"} else obj

    x = json.loads(json.dumps(row["input"]), object_hook=decode)
    try:
        value = observe(row["operation"], x)
    except (TypeError, ValueError, OverflowError) as error:
        if row["scope"] != "invalid":
            raise
        return {"error": type(error).__name__, "message": str(error)}
    if isinstance(value, float) and not math.isfinite(value):
        value = {"number": {math.inf: "Infinity", -math.inf: "-Infinity"}.get(value, "NaN")}
    return {"value": value}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(reference, node):
    target = _validate_reference(reference, node, PIN)
    if (
        target["tree"] != PIN["tree"]
        or target["nodeVersion"] != "v" + PIN["releaseNode"]
        or digest(reference / "pnpm-lock.yaml") != SOURCE_LOCK
    ):
        raise ValueError("Unexpected upstream tree, dependency lock or Node version")
    identity = check_sdk()
    inputs = cases()
    with tempfile.TemporaryDirectory() as home:
        result = subprocess.run(
            [node, "--import=tsx", DRIVER],
            cwd=reference,
            check=False,
            input=json.dumps(inputs),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=240,
            env={
                "HOME": home,
                "TMPDIR": home,
                "TZ": HOST,
                "LANG": "en_GB.UTF-8",
                "PATH": str(node.parent) + os.pathsep + os.defpath,
            },
        )
    if result.returncode:
        raise RuntimeError(result.stderr or f"Native process exited {result.returncode}")
    native = json.loads(result.stdout)
    if set(native) != {item["id"] for item in inputs}:
        raise ValueError("Incomplete native replay")
    for row in inputs:
        row["upstream"] = native[row["id"]]
        row["python"] = sdk(row)
        row["result"] = "match" if _same_json(row["upstream"], row["python"]) else "difference"
    if identity != check_sdk() or target != _validate_reference(reference, node, PIN):
        raise ValueError("Source identity changed during the replay")
    return {
        "reference": target,
        "sdk": identity,
        "pythonVersion": platform.python_version(),
        "hostTimezone": HOST,
        "locale": "en_GB.UTF-8",
        "pnpmLockSha256": SOURCE_LOCK,
        "drivers": {path.name: digest(path) for path in (Path(__file__), DRIVER)},
        "totals": dict(Counter(row["result"] for row in inputs)),
        "noStoreDiagnostic": next(
            line for line in result.stderr.splitlines() if line.startswith("No-store ")
        ),
        "observations": inputs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.reference.resolve(), args.node.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=True, allow_nan=False) + "\n")
    print(result["totals"])
    return int(bool(result["totals"].get("difference")))


if __name__ == "__main__":
    raise SystemExit(main())
