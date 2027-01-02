"""Track the optional plugin separately while following the core release pin."""

import json
import re
from pathlib import Path


def test_active_memory_reference_covers_the_scoped_plugin_modules_at_the_release_pin():
    directory = Path(__file__).resolve().parents[2] / "equivalence"
    reference = json.loads((directory / "reference.json").read_bytes())
    plugin = json.loads((directory / "active_memory.json").read_bytes())
    for key in ("repository", "tag", "commit"):
        assert plugin[key] == reference[key]

    modules = {
        "config",
        "session-policy",
        "escalation",
        "query",
        "prompt",
        "transcript-result",
        "recall-state",
        "trigger-recall",
        "index",
        "recall",
        "types",
    }
    hashes = plugin["sourceSha256"]
    assert set(hashes) == {f"extensions/active-memory/{name}.ts" for name in modules}
    assert all(re.fullmatch("[0-9a-f]{64}", digest) for digest in hashes.values())


def test_drift_report_reads_commits_and_leaves_checkout_unchanged(tmp_path, monkeypatch):
    import hashlib
    import subprocess

    from equivalence import active_memory

    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-q")
    path = "extensions/active-memory/query.ts"
    file = tmp_path / path
    file.parent.mkdir(parents=True)
    file.write_text("// query rules\n")
    git("add", path)
    git(
        "-c",
        "user.name=fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "Fixture",
    )
    rev = git("rev-parse", "HEAD")
    reference = tmp_path / "reference.json"
    monkeypatch.setattr(active_memory, "REFERENCE", reference)
    changed = "extensions/active-memory/types.ts"
    for expected, status in (
        (hashlib.sha256(file.read_bytes()).hexdigest(), "unchanged"),
        ("0" * 64, "changed"),
    ):
        reference.write_text(
            json.dumps({"commit": rev, "sourceSha256": {path: expected, changed: "0" * 64}})
        )
        file.write_text("// local edits\n")
        assert active_memory.compare_sources(tmp_path, "HEAD") == {
            "reference": rev,
            "candidate": rev,
            "files": {path: status, changed: "missing"},
        }
        assert file.read_text() == "// local edits\n"


def test_active_memory_tracks_plugin_integration_and_core_tool_contracts():
    from equivalence.active_memory import REFERENCE

    manifest = json.loads(REFERENCE.read_bytes())
    extra = manifest["integrationSha256"]
    assert extra.keys().isdisjoint(manifest["sourceSha256"])
    assert set(extra) == {
        "extensions/active-memory/doctor-contract-api.ts",
        "extensions/active-memory/openclaw.plugin.json",
        "extensions/active-memory/recall-run.ts",
        "extensions/active-memory/session.ts",
        "extensions/active-memory/transcript-watch.ts",
        "extensions/active-memory/transcript.ts",
        "extensions/memory-core/index.ts",
        "extensions/memory-core/src/memory-tool-contract.ts",
        "extensions/memory-core/src/tools.ts",
    }
    assert all(re.fullmatch("[0-9a-f]{64}", digest) for digest in extra.values())


def test_drift_command_reports_new_modules_missing_files_and_core_changes(
    tmp_path, monkeypatch, capsys
):
    import hashlib
    import subprocess
    import sys

    from equivalence import active_memory

    checkout = tmp_path / "oracle"

    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

    def commit():
        git("add", ".")
        git(
            "-c",
            "user.name=fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "Fixture",
        )

    def add(name):
        file = checkout / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("// source\n")
        return hashlib.sha256(file.read_bytes()).hexdigest()

    checkout.mkdir()
    git("init", "-q")
    plugin = "extensions/active-memory/query.ts"
    core = "extensions/memory-core/src/tools.ts"
    first = {plugin: add(plugin)}
    integration = {core: add(core)}
    for name in ("query.test.ts", "query.test-support.ts", "README.md"):
        add("extensions/active-memory/" + name)
    add("extensions/memory-core/ignored.ts")
    commit()
    pin = git("rev-parse", "HEAD")
    reference = tmp_path / "reference.json"
    monkeypatch.setattr(active_memory, "REFERENCE", reference)
    reference.write_text(
        json.dumps({"commit": pin, "sourceSha256": first, "integrationSha256": integration})
    )
    monkeypatch.setattr(sys, "argv", ["active_memory", str(checkout)])
    assert active_memory.main() == 0
    assert json.loads(capsys.readouterr().out)["files"] == {plugin: "unchanged", core: "unchanged"}

    new = "extensions/active-memory/sub/new.ts"
    add(new)
    commit()
    assert active_memory.main() == 1
    assert json.loads(capsys.readouterr().out)["files"][new] == "added"

    (checkout / plugin).unlink()
    (checkout / core).write_text("// updated tool policy\n")
    commit()
    assert active_memory.main() == 1
    assert json.loads(capsys.readouterr().out)["files"] == {
        plugin: "missing",
        core: "changed",
        new: "added",
    }
    assert active_memory.compare_sources(checkout, pin)["files"] == {
        plugin: "unchanged",
        core: "unchanged",
    }


def test_verify_requires_the_exact_release_even_if_sources_match(monkeypatch, tmp_path):
    from equivalence import active_memory

    monkeypatch.setattr("sys.argv", ["active_memory", str(tmp_path), "--verify"])
    monkeypatch.setattr(
        active_memory,
        "compare_sources",
        lambda *_: {"candidate": "later", "reference": "pin", "files": {"query.ts": "unchanged"}},
    )
    assert active_memory.main() == 1
