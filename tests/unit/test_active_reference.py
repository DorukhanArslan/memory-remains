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
