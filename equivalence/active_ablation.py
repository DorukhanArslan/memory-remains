"""Replay SDK behavior with one responsibility disabled per fresh interpreter.

Run python -m equivalence.active_ablation --gedik /path/to/checkout > results.json
from the SDK root. Omit --gedik to run the SDK experiments alone.
Requires the test environment with pgserver, pgvector and psycopg. The checkout
is read-only. Tests and runtime come from a pinned local Git archive.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import re
import io
import json
import os
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BEFORE = "11f348dd871ab02fff52fdbcb90772ef719a3534"
AFTER = "3741b44ff6d69c9d564212d4ffe279f5a4c6aba1"
EXTRA = "tests/integration/test_archive_ablation_contract.py"
TESTS = [
    "authorized_archive",
    "application_preferences_and_stats",
    "subject_staging",
    "record_forget::test_batch_forget_overlapping_roots_and_missing_source",
    "record_forget::test_batch_validation_is_all_or_nothing",
    "record_forget::test_staged_retirement_uses_the_selected_backend_and_rolls_back_on_failure",
    "native_postgres::test_authorized_snapshot_preserves_vectors_and_retired_ancestors",
]


@dataclass(frozen=True)
class Probe:
    name: str
    module: str
    before: str
    after: str
    change: str


probes = (
    Probe(
        "batch_retirement",
        "provenance",
        "batch(roots, False)",
        "pass",
        "Plan all deletions and clean projections but omit the multi-root storage commit.",
    ),
    Probe(
        "staged_retirement",
        "staging",
        "with _retirement(current, storage, retire, refs) as denied:",
        "with _retirement(current, storage, [], refs) as denied:",
        "Replace files without retiring newly removed records.",
    ),
    Probe(
        "staged_rollback",
        "staging",
        "undo.callback(saved.replace, path)",
        "pass",
        "Omit restoration of the prior projection after a host error.",
    ),
    Probe(
        "staged_history",
        "staging",
        "preferences.purge_sources(denied)",
        "pass",
        "Publish a fresh profile without purging links to pre-existing tombstones.",
    ),
    Probe(
        "preference_access",
        "preferences",
        "if allowed is not None and not allowed.issuperset(refs):",
        "if False:",
        "Read settings without checking all linked grants.",
    ),
    Probe(
        "preference_legacy",
        "preferences",
        "if legacy_source_prefix and (old := active.get(legacy_source_prefix + name)):",
        "if False:",
        "Ignore legacy source markers when inferring ownership.",
    ),
    Probe(
        "field_update",
        "preferences",
        'content = _retire(content, active, purge=mode == "current")',
        "pass",
        "Treat a field removal as a no-op.",
    ),
    Probe(
        "manual_override",
        "preferences",
        "{k: refs for k, refs in self.sources.items() if values.get(k) == self.values[k]}",
        "self.sources",
        "Keep stale source links after manual replacement.",
    ),
    Probe(
        "event_counters",
        "stats",
        'kind = event.get("type")',
        "kind = None",
        "Keep projection behavior but ignore recall, promotion and Dreaming events.",
    ),
    Probe(
        "match_projection",
        "stats",
        'matches.append({key: row[key] for key in ("path", "snippet", "score") if key in row})',
        "matches.append(dict(row))",
        "Pass through the live result's unapproved extra fields.",
    ),
    Probe(
        "private_request",
        "archive",
        "not is_private(self.subject, session_id) and (",
        "True and (",
        "Skip the private-session veto before loading records.",
    ),
    Probe(
        "complete_ancestry",
        "archive",
        "return [r for r in rows if r.reference_id in present]",
        "return rows",
        "Allow rows whose ancestors are absent from this authorized snapshot.",
    ),
    Probe(
        "encoder_grant",
        "retrieval",
        "if isinstance(access.resolver, SnapshotResolver) and not access.resolver.may_encode():",
        "if False:",
        "Rely on the initial grant instead of rechecking each encoder submission.",
    ),
    Probe(
        "ancestor_recheck",
        "archive",
        "contributors = {key for ref in selected for key in (ref, *approved[ref].source_ids)}",
        "contributors = set(selected)",
        "Recheck selected rows without their ancestors.",
    ),
    Probe(
        "final_veto",
        "archive",
        "not current()\n        or len(store._visible(check)) != len(check)\n        or store.forgotten(list(contributors))",
        "False",
        "Release selected rows without the last revision, visibility and retirement check.",
    ),
    Probe(
        "encoder_identity",
        "archive",
        'return {"revision": self.revision, "preprocessing": self.preprocessing}',
        "return {}",
        "Reuse cached vectors across encoder or preprocessing changes.",
    ),
    Probe(
        "keyword_floor",
        "retrieval",
        "minimum = keyword_min_score",
        "pass",
        "Apply the semantic threshold even on the keyword fallback path.",
    ),
    Probe(
        "chronology",
        "archive",
        "if chronological:",
        "if False:",
        "Keep relevance order for presentation, even when the host asks for time order.",
    ),
)


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def run_tests(folder: Path, dsn: str) -> tuple[set[str], list[str]]:
    report = folder / "checks.xml"
    args = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-q",
        "--tb=short",
        "-p",
        "no:cacheprovider",
        f"--junitxml={report}",
        EXTRA,
    ]
    for spec in TESTS:
        filename, separator, case = spec.partition("::")
        args.append(f"tests/integration/test_{filename}.py{separator}{case}")
    result = subprocess.run(
        args,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(folder),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "MEMORY_REMAINS_TEST_POSTGRES_DSN": dsn,
        },
        timeout=120,
    )
    if result.returncode not in (0, 1) or not report.exists():
        raise RuntimeError(result.stdout)
    suite = ET.parse(report)
    report.unlink()
    cases = list(suite.iterfind(".//testcase"))
    if not cases or any(
        row.find("error") is not None or row.find("skipped") is not None for row in cases
    ):
        raise RuntimeError(result.stdout)
    names = {row.attrib["name"] for row in cases}
    failed = sorted(row.attrib["name"] for row in cases if row.find("failure") is not None)
    if len(names) != len(cases) or bool(failed) != bool(result.returncode):
        raise RuntimeError(result.stdout)
    return names, failed


def measure(folder: Path, dsn: str) -> dict:
    counts = [
        (int(a), int(b))
        for a, b, _ in (
            s.split("\t")
            for s in git("diff", "--numstat", BEFORE, AFTER, "--", "memory_remains/application")
            .decode()
            .splitlines()
        )
    ]
    added, removed = map(sum, zip(*counts))
    names, failures = run_tests(folder, dsn)
    if failures:
        raise RuntimeError(f"Baseline must pass: {failures}")
    rows = []
    for probe in probes:
        file = folder / f"memory_remains/application/{probe.module}.py"
        original = file.read_text()
        if original.count(probe.before) != 1:
            raise RuntimeError(f"Expected a unique substitution for {probe.name}")
        try:
            file.write_text(original.replace(probe.before, probe.after))
            selected, failed = run_tests(folder, dsn)
        finally:
            file.write_text(original)
        if selected != names:
            raise RuntimeError(f"Test collection changed for {probe.name}")
        print(probe.name, len(failed), "failed", file=sys.stderr, flush=True)
        rows.append(
            {
                "kind": "ablation",
                "name": probe.name,
                "module": probe.module,
                "change": probe.change,
                "passed": len(names) - len(failed),
                "failed_tests": failed,
            }
        )
    return {
        "before": BEFORE,
        "sdk": AFTER,
        "runtime_diff": {"insertions": added, "deletions": removed, "net": added - removed},
        "scope": "One behavior disabled at a time. Failures show a lost contract, not a minimum number of required source lines.",
        "baseline": {
            "passed": len(names),
            "failed": 0,
            "skipped": 0,
            "test_names_sha256": hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest(),
        },
        "probes": rows,
    }


def trace_calls(folder: Path) -> None:
    """Run inside the Gedik environment. Only function-body line numbers leave the process."""
    import pytest

    def guard(event, args):
        if event == "socket.connect" and isinstance(args[1], tuple):
            if args[1][0] not in {"127.0.0.1", "::1", "localhost"}:
                raise OSError("External network disabled")

    sys.addaudithook(guard)
    sys.path[:0] = [str(folder), os.getcwd()]
    prefix = str(folder / "memory_remains/application") + "/"
    monitor = sys.monitoring
    tool = monitor.COVERAGE_ID
    monitor.use_tool_id(tool, "sdk-application-reach")
    seen: dict[str, set[int]] = {}

    def begin(code, offset):
        if code.co_filename.startswith(prefix) and code.co_flags & inspect.CO_OPTIMIZED:
            monitor.set_local_events(tool, code, monitor.events.LINE)
        return monitor.DISABLE

    def line(code, number):
        seen.setdefault(Path(code.co_filename).name, set()).add(number)
        return monitor.DISABLE

    monitor.register_callback(tool, monitor.events.PY_START, begin)
    monitor.register_callback(tool, monitor.events.LINE, line)
    monitor.set_events(tool, monitor.events.PY_START)
    names = (
        "archive_retirement",
        "memory_ingress",
        "private_chat",
        "memory_controls",
        "customer_memory",
        "weekly_memory",
    )
    status = pytest.main(
        [
            "-q",
            "--tb=short",
            "-p",
            "no:cacheprovider",
            f"--junitxml={folder / 'gedik.xml'}",
            *[f"tests/test_{name}.py" for name in names],
        ]
    )
    monitor.set_events(tool, 0)
    if status:
        raise SystemExit(status)
    (folder / "lines.json").write_text(json.dumps({k: sorted(v) for k, v in seen.items()}))


def gedik_reach(gedik: Path, folder: Path) -> dict:
    """Use the original integration with the pinned SDK, independent of local SDK edits."""
    head = subprocess.check_output(
        ["git", "-C", str(gedik), "rev-parse", "HEAD"], text=True
    ).strip()
    if head != "4701dfde99c5f7083e52f753a6b20bf58a7e6cce":
        raise ValueError("Expected the original Gedik archive integration checkout")
    subprocess.run(
        ["git", "-C", str(gedik), "diff", "--exit-code", head, "--", "app", "tests"], check=True
    )
    subprocess.run(
        [
            str(gedik / ".venv/bin/python"),
            "-B",
            str(Path(__file__).resolve()),
            "--trace",
            str(folder),
        ],
        cwd=gedik,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(folder),
            "TMPDIR": "/tmp",
            "LANG": "en_US.UTF-8",
            "TZ": "Europe/Istanbul",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        stdout=sys.stderr,
        check=True,
        timeout=240,
    )
    cases = list(ET.parse(folder / "gedik.xml").iterfind(".//testcase"))
    if len(cases) != 79 or any(row.find("skipped") is not None for row in cases):
        raise RuntimeError("Expected 79 successful Gedik cases")
    seen = json.loads((folder / "lines.json").read_text())
    paths = (
        git("diff", "--name-only", BEFORE, AFTER, "--", "memory_remains/application")
        .decode()
        .splitlines()
    )
    modules = {}
    for path in paths:
        added = set()
        patch = git("diff", "-U0", BEFORE, AFTER, "--", path).decode()
        for line, length in re.findall(r"^@@ -[\d,]+ \+(\d+)(?:,(\d+))? @@", patch, re.M):
            added.update(range(int(line), int(line) + int(length or 1)))
        module = Path(path).name
        observed = added.intersection(seen.get(module, []))
        modules[module] = {"insertions": len(added), "observed_function_lines": len(observed)}
    return {
        "gedik": head,
        "passed": len(cases),
        "scope": "Distinct function-body line events intersecting the 895 physical insertions. Excludes import and class execution. Unobserved lines include declarations, whitespace and paths outside this suite. This is not a removal estimate.",
        "observed_function_lines": sum(v["observed_function_lines"] for v in modules.values()),
        "modules": modules,
    }


def main() -> None:
    import pgserver
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--gedik", type=Path, help="Clean offline 4701dfd worktree with its venv and E5 model"
    )
    args = parser.parse_args()
    with TemporaryDirectory(dir="/tmp") as tmp:
        root = Path(tmp)
        folder = root / "sdk"
        archive = git("archive", AFTER, "memory_remains", "equivalence", "tests", "pyproject.toml")
        with tarfile.open(fileobj=io.BytesIO(archive)) as contents:
            contents.extractall(folder, filter="data")
        (folder / EXTRA).write_bytes((ROOT / EXTRA).read_bytes())
        with pgserver.get_server(root / "pg", cleanup_mode="delete") as server:
            dsn = server.get_uri()
            with psycopg.connect(dsn, autocommit=True) as db:
                if not Path(db.info.host).resolve().is_relative_to(root.resolve()):
                    raise RuntimeError("Expected the disposable server's private Unix socket")
                db.execute("CREATE EXTENSION vector")
            report = measure(folder, dsn)
        if args.gedik:
            report["gedik_reach"] = gedik_reach(args.gedik.resolve(), folder)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--trace":
        trace_calls(Path(sys.argv[2]))
    else:
        main()
