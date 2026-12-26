"""Exercise the release jobs without publishing to GitHub or PyPI."""

from hashlib import sha256
from io import BytesIO
import json

import pytest

from scripts import release_assets as assets


COMMIT = "a" * 40
VERSION = "1.2.3"
TAG = f"v{VERSION}"
WHEEL = "memory_remains-1.2.3-py3-none-any.whl"
SOURCE = "memory_remains-1.2.3.tar.gz"
REPORT = {"sdk": {"commit": COMMIT}, "mode": "full", "fullScopePassed": True}


@pytest.fixture
def files(tmp_path):
    (tmp_path / WHEEL).write_bytes(b"tested wheel")
    (tmp_path / SOURCE).write_bytes(b"tested sdist")
    (tmp_path / "comparison.json").write_text(json.dumps(REPORT))
    return tmp_path


def test_checksum_file_contains_only_the_two_archives_in_order(files):
    original = {p.name: p.read_bytes() for p in files.iterdir()}
    prepared = assets.check_files(files, VERSION, COMMIT, prepare=True)
    assert set(prepared) == {WHEEL, SOURCE, "comparison.json", "SHA256SUMS"}
    assert all((files / name).read_bytes() == data for name, data in original.items())
    assert (files / "SHA256SUMS").read_bytes() == "".join(
        f"{sha256(original[name]).hexdigest()}  {name}\n" for name in (WHEEL, SOURCE)
    ).encode()
    assert assets.check_files(files, VERSION, COMMIT, prepare=False) == prepared
    (files / SOURCE).write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA256SUMS"):
        assets.check_files(files, VERSION, COMMIT, prepare=False)


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "smoke"},
        {"sdk": {"commit": "other"}},
        {"fullScopePassed": False},
        {"fullScopePassed": "true"},
    ],
)
def test_reject_incomplete_or_unrelated_comparison(files, change):
    (files / "comparison.json").write_text(json.dumps(REPORT | change))
    with pytest.raises(ValueError, match="full comparison"):
        assets.check_files(files, VERSION, COMMIT, prepare=True)


@pytest.mark.parametrize("change", ["extra", "missing", "wrong_version"])
def test_require_exact_distributions(files, change):
    if change == "extra":
        (files / "other.whl").write_bytes(b"extra")
    elif change == "missing":
        (files / WHEEL).unlink()
    else:
        (files / SOURCE).rename(files / "memory_remains-1.2.4.tar.gz")
    with pytest.raises(ValueError, match="release files"):
        assets.check_files(files, VERSION, COMMIT, prepare=True)


@pytest.fixture
def publication(files, monkeypatch):
    digests = assets.check_files(files, VERSION, COMMIT, prepare=True)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_REF", f"refs/tags/{TAG}")
    monkeypatch.setenv("RELEASE_ID", "42")
    pypi = {name: digest for name, digest in digests.items() if name in (WHEEL, SOURCE)}

    def metadata(url, timeout):
        assert url == f"https://pypi.org/pypi/memory-remains/{VERSION}/json"
        rows = [
            {"filename": name, "digests": {"sha256": digest}, "yanked": False}
            for name, digest in pypi.items()
        ]
        return BytesIO(json.dumps({"urls": rows}).encode())

    release = {"id": 42, "tag_name": TAG, "draft": False, "assets": []}
    responses = {
        f"commits/refs/tags/{TAG}": {"sha": COMMIT},
        f"releases/tags/{TAG}": release,
        "releases/42": release,
    }
    uploads = []

    def upload(command, cwd, check):
        assert command[:6] == ["gh", "release", "upload", TAG, "--repo", "owner/repo"]
        assert cwd == files and check
        for name in command[6:]:
            uploads.append(name)
            digest = sha256((cwd / name).read_bytes()).hexdigest()
            release["assets"].append(
                {"name": name, "state": "uploaded", "digest": f"sha256:{digest}"}
            )

    monkeypatch.setattr(assets, "urlopen", metadata)
    monkeypatch.setattr(assets, "github", lambda repo, path: responses[path])
    monkeypatch.setattr(assets.subprocess, "run", upload)
    return digests, pypi, responses, uploads


def test_retry_fills_only_missing_files_and_leaves_other_assets_alone(
    files, publication, monkeypatch
):
    digests, _, responses, uploads = publication
    existing = responses["releases/42"]["assets"]
    existing.append({"name": "notes.pdf"})
    assets.attach(files, VERSION, COMMIT, digests)
    assert sorted(uploads) == sorted(digests)
    uploads.clear()
    monkeypatch.setenv("RELEASE_ID", "")  # workflow_dispatch has no release event.
    assets.attach(files, VERSION, COMMIT, digests)
    assert not uploads
    removed = existing.pop()
    assets.attach(files, VERSION, COMMIT, digests)
    assert uploads == [removed["name"]]


def test_incomplete_upload_fails_verification(files, publication):
    digests, _, responses, uploads = publication
    responses["releases/42"] = {"assets": []}
    with pytest.raises(ValueError, match="Missing assets after upload"):
        assets.attach(files, VERSION, COMMIT, digests)
    assert sorted(uploads) == sorted(digests)


@pytest.mark.parametrize(
    "problem", ["pypi", "tag", "moved", "draft", "replaced", "immutable", "conflict"]
)
def test_no_writes_for_mismatched_or_conflicting_release(files, publication, monkeypatch, problem):
    digests, pypi, responses, uploads = publication
    release = responses["releases/42"]
    if problem == "pypi":
        pypi[WHEEL] = "different"
    elif problem == "tag":
        monkeypatch.setenv("GITHUB_REF", "refs/tags/v1.2.4")
    elif problem == "moved":
        responses[f"commits/refs/tags/{TAG}"]["sha"] = "other"
    elif problem == "draft":
        release["draft"] = True
    elif problem == "replaced":
        release["id"] = 43
    elif problem == "immutable":
        release["immutable"] = True
    else:
        release["assets"].append({"name": SOURCE, "state": "uploaded", "digest": "different"})
    with pytest.raises(ValueError):
        assets.attach(files, VERSION, COMMIT, digests)
    assert not uploads
