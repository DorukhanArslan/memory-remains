"""Rehearse release attachment against the actual bundle with no GitHub writes."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from scripts import release_assets as assets


def simulate_attachment(
    directory: Path, version: str, commit: str, digests: dict[str, str]
) -> None:
    """Use the production attachment logic with an in-memory tag and release."""
    tag = f"v{version}"
    repo = "local/rehearsal"
    release = {"id": 1, "tag_name": tag, "draft": False, "assets": []}
    responses = {
        f"commits/refs/tags/{tag}": {"sha": commit},
        f"releases/tags/{tag}": release,
        "releases/1": release,
    }
    uploaded = []

    def upload(command, cwd, check):
        prefix = ["gh", "release", "upload", tag, "--repo", repo]
        if command[:6] != prefix or cwd != directory or not check:
            raise ValueError("Unexpected upload command")
        for name in command[6:]:
            if name not in digests:
                raise ValueError(f"Unexpected file {name}")
            digest = sha256((cwd / name).read_bytes()).hexdigest()
            release["assets"].append(
                {"name": name, "state": "uploaded", "digest": f"sha256:{digest}"}
            )
            uploaded.append(name)

    def expect_uploads(expected):
        uploaded.clear()
        assets.attach(directory, version, commit, digests)
        if sorted(uploaded) != sorted(expected):
            raise ValueError(f"Unexpected simulated uploads {uploaded}")

    def expect_rejection(reason):
        try:
            expect_uploads([])
        except ValueError as exc:
            if uploaded or reason not in str(exc):
                raise
        else:
            raise ValueError(f"Expected rejection for {reason}")

    # PyPI was checked once before entering this simulation. No real gh process runs.
    event = {"GITHUB_REPOSITORY": repo, "GITHUB_REF": f"refs/tags/{tag}", "RELEASE_ID": "1"}
    with (
        patch.dict(os.environ, event),
        patch.object(assets, "check_pypi"),
        patch.object(assets, "github", lambda repo, path: responses[path]),
        patch.object(assets, "subprocess", SimpleNamespace(run=upload)),
    ):
        print("Simulating GitHub Release uploads in memory")
        expect_uploads(digests)
        os.environ["RELEASE_ID"] = ""  # Manual retry
        expect_uploads([])
        removed = release["assets"].pop()
        with patch.dict(os.environ, GITHUB_REF="refs/tags/wrong-tag"):
            expect_rejection("Expected release tag")
        with patch.dict(os.environ, RELEASE_ID="2"):
            expect_rejection("Expected the published release")
        expect_uploads([removed["name"]])
        # A conflict must stop a retry before the missing file is uploaded.
        release["assets"].pop()
        release["assets"][0]["digest"] = "sha256:" + "0" * 64
        expect_rejection("conflicting release asset")


def rehearse(directory: Path) -> str:
    version = assets.project_version()
    commit = os.environ["GITHUB_SHA"]
    digests = assets.check_files(directory, version, commit, prepare=False)
    try:
        assets.check_pypi(version, digests)
    except HTTPError as exc:
        if exc.code != 404:
            raise
        status = "Version unpublished on PyPI (HTTP 404). No remote hashes to compare."
    else:
        status = "Both distribution hashes match PyPI."
    simulate_attachment(directory, version, commit, digests)
    return "\n".join(
        [
            f"## Release dry run for {version}",
            f"Verified four files for `{commit}`. {status}",
            "",
            "Simulated first upload, repeat and partial retry passed.",
            "The simulation rejected a wrong tag, a wrong release ID and a conflicting file.",
            "No package, tag or GitHub Release was published or changed.",
            "",
            "| File | SHA-256 |",
            "| --- | --- |",
            *(f"| `{name}` | `{digest}` |" for name, digest in sorted(digests.items())),
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    summary = rehearse(parser.parse_args().directory)
    print(summary)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as out:
            print(summary, file=out)
