"""Exercise real guarded filesystem reads with local faults and synthetic files."""

import argparse
import errno
import os
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest.mock import patch

from memory_remains.bootstrap.files import (
    load_workspace_bootstrap_files,
    read_workspace_bootstrap_file,
)
from audit.sources import CACHE, HERE, PIN, git, read, write


def replay(source: Path) -> dict:
    if git(source, "rev-parse", "HEAD") != PIN["commit"] or git(
        source, "diff", "--name-only", "HEAD"
    ):
        raise ValueError("Expected the pinned unmodified source")
    CACHE.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=CACHE) as scratch:
        root = Path(scratch)
        target = root / "AGENTS.md"
        target.write_bytes(b"Preserve this instruction.\n")
        (root / "USER.md").symlink_to(target)
        (root / "SOUL.md").write_bytes(b"Stable")
        (root / "memory.md").write_bytes(b"Legacy")
        raw = root / "output.json"
        with NamedTemporaryFile(
            dir=source / "src/agents", suffix=".test.ts", prefix="memory-audit-"
        ) as spec:
            spec.write((HERE / "reviews/workspace.probe.ts").read_bytes())
            spec.flush()
            subprocess.run(
                [
                    "node",
                    "node_modules/vitest/vitest.mjs",
                    "run",
                    "--config",
                    "test/vitest/vitest.agents-core.config.ts",
                    "--no-passWithNoTests",
                    "--maxWorkers=1",
                    str(Path(spec.name).relative_to(source)),
                ],
                cwd=source,
                env={
                    "PATH": os.environ["PATH"],
                    "HOME": str(root),
                    "CI": "true",
                    "AUDIT_WORKSPACE": str(root),
                    "AUDIT_OUT": str(raw),
                },
                check=True,
                timeout=360,
            )
        upstream = read(raw)
        attempts = []
        original = os.read
        for failures in range(4):
            injected = 0

            def failing_read(fd, count):
                nonlocal injected
                if injected < failures:
                    injected += 1
                    raise BlockingIOError(errno.EAGAIN, "Transient read")
                return original(fd, count)

            with patch("os.read", failing_read):
                observed = read_workspace_bootstrap_file(target, root)
            attempts.append(
                {"failures": failures, "injected": injected, "content": observed.content}
            )
        files = load_workspace_bootstrap_files(root, names=["USER.md", "SOUL.md", "MEMORY.md"])
        python = {
            "attempts": attempts,
            "files": [{"name": f.name, "missing": f.missing, "content": f.content} for f in files],
        }
        return {
            "upstream": upstream,
            "python": python,
            "pin": PIN["commit"],
            "pythonCommit": git(HERE, "rev-parse", "HEAD"),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=CACHE / "workspace.json")
    opts = parser.parse_args()
    write(opts.out, replay(opts.source.resolve()))
