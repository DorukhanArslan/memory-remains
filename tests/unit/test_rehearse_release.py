"""Run the release rehearsal without network access or external processes."""

from io import BytesIO
import json
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from scripts import release_assets as assets
from scripts.rehearse_release import rehearse


COMMIT = "a" * 40
VERSION = assets.project_version()
WHEEL = f"memory_remains-{VERSION}-py3-none-any.whl"
SOURCE = f"memory_remains-{VERSION}.tar.gz"
URL = f"https://pypi.org/pypi/memory-remains/{VERSION}/json"


@pytest.fixture
def staged(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.setattr(assets.subprocess, "Popen", lambda *a, **kw: pytest.fail("Unexpected CLI"))
    (tmp_path / WHEEL).write_bytes(b"wheel")
    (tmp_path / SOURCE).write_bytes(b"source")
    report = {"sdk": {"commit": COMMIT}, "mode": "full", "fullScopePassed": True}
    (tmp_path / "comparison.json").write_text(json.dumps(report))
    digests = assets.check_files(tmp_path, VERSION, COMMIT, prepare=True)
    rows = [
        {"filename": name, "digests": {"sha256": digests[name]}, "yanked": False}
        for name in (WHEEL, SOURCE)
    ]
    lookup = Mock(side_effect=lambda *a, **kw: BytesIO(json.dumps({"urls": rows}).encode()))
    monkeypatch.setattr(assets, "urlopen", lookup)
    return digests, rows, lookup


def test_published_rehearsal_verifies_and_summarizes_staged_files(tmp_path, staged, monkeypatch):
    digests, _, lookup = staged
    attach = Mock(wraps=assets.attach)
    monkeypatch.setattr(assets, "attach", attach)
    summary = rehearse(tmp_path)
    lookup.assert_called_once_with(URL, timeout=30)
    assert attach.call_count == 6
    assert "match PyPI" in summary
    for name, digest in digests.items():
        assert name in summary and digest in summary
    assert assets.check_files(tmp_path, VERSION, COMMIT, prepare=False) == digests


@pytest.mark.parametrize("status", [404, 503])
def test_only_rehearsal_accepts_an_unpublished_version(tmp_path, staged, status):
    digests, _, lookup = staged
    lookup.side_effect = HTTPError(URL, status, "PyPI response", {}, None)
    if status == 404:
        summary = rehearse(tmp_path).lower()
        assert "unpublished" in summary
    else:
        with pytest.raises(HTTPError, match="503"):
            rehearse(tmp_path)
    with pytest.raises(HTTPError, match=str(status)):
        assets.check_pypi(VERSION, digests)


def test_rehearsal_rejects_different_archives_on_pypi(tmp_path, staged):
    _, rows, _ = staged
    rows[0]["digests"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="no matching distribution"):
        rehearse(tmp_path)


def test_rehearsal_checks_the_commit_before_contacting_pypi(tmp_path, staged, monkeypatch):
    _, _, lookup = staged
    monkeypatch.setenv("GITHUB_SHA", "b" * 40)
    with pytest.raises(ValueError, match="full comparison"):
        rehearse(tmp_path)
    lookup.assert_not_called()
