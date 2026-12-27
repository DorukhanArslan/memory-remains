"""Stage the tested archives and attach the same files to a published GitHub Release."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
DIST = PROJECT["project"]["name"]


def project_version() -> str:
    # The release jobs run without installing the SDK or importing its dependencies.
    source = ROOT / PROJECT["tool"]["hatch"]["version"]["path"]
    match = re.search(
        r"""^__version__\s*=\s*["']([0-9][0-9a-zA-Z.!+_]*)["']""",
        source.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    if not match:
        raise ValueError(f"Cannot determine the release version from {source}")
    return match[1]


def passing_comparison(report: object, commit: str) -> bool:
    return (
        isinstance(report, dict)
        and report.get("mode") == "full"
        and isinstance(report.get("sdk"), dict)
        and report["sdk"].get("commit") == commit
        and report.get("fullScopePassed") is True
    )


def check_files(directory: Path, version: str, commit: str, *, prepare: bool) -> dict[str, str]:
    stem = f"{DIST.replace('-', '_')}-{version}"
    archives = (f"{stem}-py3-none-any.whl", f"{stem}.tar.gz")
    expected = {*archives, "comparison.json"}
    if not prepare:
        expected.add("SHA256SUMS")
    paths = list(directory.iterdir())
    if {p.name for p in paths} != expected or any(
        p.is_symlink() or not p.is_file() or not p.stat().st_size for p in paths
    ):
        raise ValueError(f"Expected only these release files: {sorted(expected)}")

    report = json.loads((directory / "comparison.json").read_bytes())
    if not passing_comparison(report, commit):
        raise ValueError(f"Expected a passing full comparison for {commit}")

    digests = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    sums = directory / "SHA256SUMS"
    content = "".join(f"{digests[name]}  {name}\n" for name in archives).encode()
    if prepare:
        sums.write_bytes(content)
        digests[sums.name] = hashlib.sha256(content).hexdigest()
    elif sums.read_bytes() != content:
        raise ValueError("SHA256SUMS does not match the tested distributions")
    return digests


def github(repo: str, path: str) -> dict:
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{path}"]))


def check_pypi(version: str, digests: dict[str, str]) -> None:
    with urlopen(f"https://pypi.org/pypi/{DIST}/{version}/json", timeout=30) as response:
        files = json.load(response)["urls"]
    published = {f["filename"]: f["digests"]["sha256"] for f in files if not f["yanked"]}
    for name, digest in digests.items():
        if name.endswith((".whl", ".tar.gz")) and published.get(name) != digest:
            raise ValueError(f"PyPI has no matching distribution for {name}")


def missing_assets(release: dict, digests: dict[str, str]) -> list[str]:
    existing = {asset["name"]: asset for asset in release["assets"]}
    for name in existing.keys() & digests.keys():
        asset = existing[name]
        if asset["state"] != "uploaded" or asset.get("digest") != f"sha256:{digests[name]}":
            raise ValueError(f"Refusing to replace conflicting release asset {name}")
    return sorted(digests.keys() - existing.keys())


def attach(directory: Path, version: str, commit: str, digests: dict[str, str]) -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    tag = f"v{version}"
    if os.environ["GITHUB_REF"] != f"refs/tags/{tag}":
        raise ValueError(f"Expected release tag {tag}")
    check_pypi(version, digests)
    if github(repo, f"commits/refs/tags/{tag}")["sha"] != commit:
        raise ValueError(f"{tag} no longer points to {commit}")
    release = github(repo, f"releases/tags/{tag}")
    event_id = os.environ.get("RELEASE_ID")
    if (
        release["draft"]
        or release["tag_name"] != tag
        or (event_id and str(release["id"]) != event_id)
    ):
        raise ValueError(f"Expected the published release for {tag}")

    # Check every collision before the first write. A partial upload is safe to retry.
    missing = missing_assets(release, digests)
    if missing:
        if release.get("immutable"):
            raise ValueError(f"Cannot add files to immutable release {tag}")
        subprocess.run(
            ["gh", "release", "upload", tag, "--repo", repo, *missing], cwd=directory, check=True
        )
        uploaded = github(repo, f"releases/{release['id']}")
        if missing_assets(uploaded, digests):
            raise ValueError(f"Missing assets after upload to {tag}")
    print(f"Verified {len(digests)} assets for {tag} ({len(missing)} uploaded)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "attach"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    version = project_version()
    commit = os.environ["GITHUB_SHA"]
    digests = check_files(args.directory, version, commit, prepare=args.action == "prepare")
    if args.action == "attach":
        attach(args.directory, version, commit, digests)


if __name__ == "__main__":
    main()
