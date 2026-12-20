"""Frozen comparison inputs, Git acquisition and content-addressed snapshots."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
import sys
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".audit"
PIN = json.loads((ROOT / "equivalence/reference.json").read_bytes())
REFS = {"pinned": PIN, **json.loads((HERE / "references.json").read_bytes())}
REMOTE = "https://github.com/openclaw/openclaw.git"
URL = {
    "python": "https://github.com/DorukhanArslan/memory-remains",
    "upstream": REMOTE.removesuffix(".git"),
}


class IdentityError(ValueError):
    """A source does not match its declared identity."""


def encode(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data: Any) -> str:
    return hashlib.sha256(encode(data)).hexdigest()


def write(path: Path, data: Any) -> None:
    """Use a sibling temporary file so interrupted reports never truncate a baseline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data.encode() if isinstance(data, str) else encode(data) + b"\n"
    if path.suffix == ".gz":
        raw = gzip.compress(raw, compresslevel=5, mtime=0)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(raw)
    os.replace(stream.name, path)


def read(path: Path) -> Any:
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def cmd(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True, timeout=600).strip()


def git(root: Path, *args: str) -> str:
    return cmd("git", *args, cwd=root)


def resolve(target: str) -> dict:
    """Look up remote refs only on explicit discovery. Never edit a lock."""
    if target in ("pinned", "stable", "main"):
        return REFS[target].copy()
    if target == "latest":
        with urllib.request.urlopen(
            "https://api.github.com/repos/openclaw/openclaw/releases/latest", timeout=30
        ) as source:
            release = json.load(source)
        if release["draft"] or release["prerelease"]:
            raise IdentityError("Expected a published stable release")
        target = release["tag_name"]
    if target == "live-main":
        return {
            "tag": "main",
            "commit": cmd("git", "ls-remote", "--exit-code", REMOTE, "refs/heads/main").split()[0],
        }
    if not re.fullmatch(r"v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.-]+)?", target):
        raise IdentityError("Expected a version tag, pinned, stable, main, latest or live-main")
    key = "refs/tags/" + target
    result = cmd("git", "ls-remote", "--exit-code", REMOTE, key, key + "^{}")
    refs = {k: v for v, k in (line.split() for line in result.splitlines())}
    ref = {"tag": target, "commit": refs.get(key + "^{}", refs[key]), "tagObject": refs[key]}
    for name in ("pinned", "stable"):
        known = REFS[name]
        if known["tag"] == target:
            if any(known[k] != v for k, v in ref.items()):
                raise IdentityError("Published tag differs from frozen tag")
            return known.copy()
    return ref


def verify(root: Path, ref: dict) -> dict:
    commit = git(root, "rev-parse", "HEAD")
    tree = git(root, "rev-parse", "HEAD^{tree}")
    if commit != ref["commit"] or tree != ref.get("tree", tree):
        raise IdentityError(f"Wrong checkout for {ref['tag']}: {commit} {tree}")
    if ref.get("tagObject"):
        try:
            peeled = git(root, "rev-parse", "--verify", ref["tagObject"] + "^{}")
        except subprocess.CalledProcessError as exc:
            raise IdentityError("Required tag object missing. Fetch the published tag.") from exc
        if peeled != commit:
            raise IdentityError("Tag object does not peel to the requested commit")
    if git(root, "diff", "--name-only", "HEAD", "--"):
        raise IdentityError("Upstream checkout has tracked modifications")
    if git(root, "ls-files", "--others", "--exclude-standard"):
        raise IdentityError("Upstream checkout has extra files")
    return {**ref, "tree": tree, "date": git(root, "show", "-s", "--format=%cI")}


def checkout(ref: dict, supplied: Path | None = None) -> tuple[Path, dict]:
    root = supplied.resolve() if supplied else CACHE / "sources" / ref["commit"]
    if not root.exists() and not supplied:
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as name:
            temp = Path(name)
            git(temp, "init", "-q")
            git(temp, "remote", "add", "origin", REMOTE)
            fetch = "refs/tags/" + ref["tag"] if ref.get("tagObject") else ref["commit"]
            git(temp, "fetch", "--quiet", "--depth=1", "origin", fetch)
            git(temp, "checkout", "-q", "--detach", "FETCH_HEAD")
            verify(temp, ref)
            temp.rename(root)
    return root, verify(root, ref)


def package(ref: dict, archive: Path | None = None) -> dict:
    """Check the official release tarball independently of source-only probes."""
    if ref["tag"] == "main":
        raise IdentityError("No official package identity for main")
    version = ref["tag"][1:]
    expected = ref.get("npmIntegrity") or cmd(
        "npm", "view", "openclaw@" + version, "dist.integrity"
    )
    if not archive:
        folder = CACHE / "packages"
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder / f"openclaw-{version}.tgz"
        if not archive.exists():
            cmd("npm", "pack", "--ignore-scripts", "--silent", "openclaw@" + version, cwd=folder)
    with archive.open("rb") as f:
        actual = "sha512-" + base64.b64encode(hashlib.file_digest(f, "sha512").digest()).decode()
    if expected != actual:
        raise IdentityError("Wrong release tarball integrity")
    return {
        "tag": ref["tag"],
        "integrity": actual,
        "source": "lock" if ref.get("npmIntegrity") else "registry",
    }


def python_identity() -> dict:
    if git(
        ROOT,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        "memory_remains",
        "memory_core",
        "tests",
        "examples",
        "scripts",
        "equivalence",
        "pyproject.toml",
        "uv.lock",
        "demo",
        "*.py",
        ".github/workflows",
        ":(exclude)audit/**",
        ":(exclude).github/workflows/audit-*.yml",
    ):
        raise IdentityError("Commit or isolate changes to measured Python inputs before running")
    return {
        "commit": git(ROOT, "rev-parse", "HEAD"),
        "tree": git(ROOT, "rev-parse", "HEAD^{tree}"),
        "date": git(ROOT, "show", "-s", "--format=%cI"),
    }


def snapshot(path: Path, ref: dict, language: str) -> dict:
    from .inventory import inventory

    tools = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (HERE / "inventory.py", HERE / "typescript.cjs", HERE / "package-lock.json")
    }
    cache = (
        CACHE
        / "inventory"
        / (
            digest([language, ref["tree"], tools, cmd("node", "-v"), cmd(sys.executable, "-V")])
            + ".json.gz"
        )
    )
    checksum = cache.with_suffix(".sha256")
    if cache.exists() and checksum.exists():
        with cache.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == checksum.read_text().strip():
                return read(cache)
    result = inventory(path, language)
    if not result["symbols"] or not result["files"]:
        raise ValueError("Empty inventory")
    write(cache, result)
    with cache.open("rb") as stream:
        write(checksum, hashlib.file_digest(stream, "sha256").hexdigest() + "\n")
    return result
