"""Use each OpenClaw Vitest project's own config for the existing probes.

This module is also a pytest plugin, loaded only by the optional focused runner.
The repository's default release gate remains unchanged.
"""

from __future__ import annotations

from pathlib import Path

from equivalence.targets.current import compare

PROJECT = {
    "extensions/active-memory": "extension-active-memory",
    "extensions/memory-core/src": "extension-database-workers",
    "extensions/memory-core/src/memory": "extension-database-workers",
    "src/agents": "agents-core",
    "src/agents/embedded-agent-runner": "agents-embedded-agent",
    "src/agents/sessions": "agents-support",
    "src/auto-reply/reply": "auto-reply",
    "src/commands": "commands",
    "src/config/sessions": "runtime-config",
    "src/cron": "cron",
    "src/cron/isolated-agent": "cron",
    "src/gateway": "gateway-core",
    "src/hooks/bundled/session-memory": "hooks",
}

_original = compare._run_probe


def run(command: list, cwd: Path, env: dict):
    if Path(command[1]).name == "vitest.mjs":
        suite_dir = Path(command[-1]).parent.relative_to(cwd).as_posix()
        config = cwd / "test/vitest" / f"vitest.{PROJECT[suite_dir]}.config.ts"
        if not config.is_file():
            raise FileNotFoundError(config)
        command = [
            *command[:-1],
            "--config",
            str(config),
            "--no-passWithNoTests",
            str(Path(command[-1]).relative_to(cwd)),
        ]
    return _original(command, cwd, env)


def pytest_configure():
    compare._run_probe = run


if __name__ == "__main__":
    import os
    import sys

    from scripts.check_equivalence import main

    # Propagate the same explicit project selection to the release subprocess.
    os.environ["PYTEST_PLUGINS"] = "audit.history.focused"
    compare._run_probe = run
    sys.exit(main())
