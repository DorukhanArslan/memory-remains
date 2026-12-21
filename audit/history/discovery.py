"""Recheck discovery order, globbing, link handling, mutation and failed scans on Linux."""

from __future__ import annotations

import argparse
from collections import Counter
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile
from unittest.mock import patch

from equivalence.harness import _same_json, _validate_reference, check_sdk
from equivalence.targets.current.compare import PIN
from memory_remains.workspace import MemorySourceScanError, list_memory_files

from .archive import DEC, definitions


def prepare(base: Path, row: dict) -> dict:
    """Create a private fixture. Some extra roots intentionally sit beside the workspace."""
    base.mkdir()
    root = base / "workspace"
    data = row["input"]

    def target(name: str) -> Path:
        path = Path(os.path.abspath(root / name))
        if not path.is_relative_to(base) or path == base:
            raise ValueError("Discovery fixture leaves its private root")
        return path

    def destination(name: str) -> Path:
        path = target(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def extra(item):
        if isinstance(item, dict):
            return {**item, "path": extra(item["path"])}
        value = item.replace("$FIXTURE", str(base))
        target(value.strip())
        return value

    match data.get("workspaceKind"):
        case "missing":
            pass
        case "file":
            root.write_text("not a directory", encoding="ascii")
        case "symlink-loop":
            root.symlink_to(root)
        case None:
            root.mkdir()
            for name in data.get("dirs", []):
                destination(name).mkdir(exist_ok=True)
            for name, text in data.get("files", {}).items():
                destination(name).write_bytes(text.encode())
            for name in data.get("fifos", []):
                os.mkfifo(destination(name))
            for name, source in data.get("hardlinks", {}).items():
                destination(name).hardlink_to(target(source))
            for name, source in data.get("symlinks", {}).items():
                destination(name).symlink_to(target(source))
        case _:
            raise ValueError("Unsupported discovery root")
    if "removeOnScan" in data:
        target(data["removeOnScan"])
    if "failure" in data:
        target(data["failure"]["path"])
    moves = []
    for number, step in enumerate(data.get("steps", [])):
        items = [
            [str(target(name)), str(base / f"removed-{number}-{index}")]
            for index, name in enumerate(step.get("remove", []))
        ]
        items.extend(
            [str(target(old)), str(destination(new))] for old, new in step.get("rename", {}).items()
        )
        moves.append(items)
    return {
        "id": row["id"],
        "base": str(base),
        "extra": [extra(path) for path in data.get("extraPaths", [])],
        "input": data,
        "moves": moves,
    }


class InjectedError(OSError):
    name = "Error"

    def __init__(self, failure, path):
        super().__init__(failure["message"])
        self.code = failure["code"]
        self.path = str(path)


def detail(error: BaseException) -> dict:
    path = getattr(error, "path", getattr(error, "filename", None))
    cause = getattr(error, "cause", error.__cause__)
    return {
        "type": getattr(error, "name", type(error).__name__),
        "message": str(error),
        "code": getattr(error, "code", errno.errorcode.get(getattr(error, "errno", None))),
        "path": str(path) if path is not None else None,
        "cause": detail(cause) if cause is not None else None,
    }


def observe(row: dict) -> dict:
    base = Path(row["base"])
    root = base / "workspace"
    data = row["input"]
    actions = []
    stat = os.lstat
    scan = os.scandir

    def before(operation, path):
        if isinstance(path, int):
            return
        absolute = os.path.abspath(path)
        if (
            operation == "scan"
            and data.get("removeOnScan")
            and absolute == os.path.abspath(root / data["removeOnScan"])
        ):
            actions.append("disappear")
            os.rename(path, base / "moved")
        fault = data.get("failure")
        if (
            fault
            and operation == fault["operation"]
            and absolute == os.path.abspath(root / fault["path"])
        ):
            actions.append(operation)
            raise InjectedError(fault, absolute)

    def readdir(path):
        before("scan", path)
        return scan(path)

    def lstat(path, *args, **kwargs):
        before("stat", path)
        return stat(path, *args, **kwargs)

    def snapshot():
        skipped = []
        callback = skipped.append if data.get("captureSkippedSymlinkRoots") else None
        try:
            files = list_memory_files(root, row["extra"], data.get("multimodal"), callback)
            return {"files": list(map(str, files)), "skipped": list(map(str, skipped))}
        except MemorySourceScanError as exc:
            return {"error": detail(exc), "skipped": list(map(str, skipped))}

    with (
        patch.object(Path, "home", return_value=base / "home"),
        patch.object(os, "scandir", readdir),
        patch.object(os, "lstat", lstat),
    ):
        snapshots = [snapshot()]
        for step in row["moves"]:
            for old, new in step:
                os.rename(old, new)
            snapshots.append(snapshot())
    return {"actions": actions, "snapshots": snapshots}


def normalize(value, base: str):
    if isinstance(value, str):
        return value.replace(base, "$FIXTURE")
    if isinstance(value, dict):
        return {k: normalize(v, base) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize(v, base) for v in value]
    return value


def replay(reference: Path, node: Path) -> dict:
    if platform.system() != "Linux":
        raise RuntimeError("The discovery replay requires Linux filesystem semantics")
    target = _validate_reference(reference, node, PIN)
    if target["tree"] != PIN["tree"] or target["nodeVersion"] != "v" + PIN["releaseNode"]:
        raise ValueError("Unexpected source or runtime")
    identity = check_sdk()
    rows = [r for r in definitions() if r["operation"] == "storage-discovery"]
    script = Path(__file__).with_suffix(".mjs")
    observations = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        fixtures = [prepare(root / f"native-{i}", r) for i, r in enumerate(rows)]
        result = subprocess.run(
            [node, "--import=tsx", script],
            cwd=reference,
            env={"PATH": str(node.parent) + os.pathsep + os.defpath, "TZ": "UTC", "HOME": tmp},
            input=json.dumps(fixtures),
            text=True,
            stdout=subprocess.PIPE,
            check=True,
            timeout=180,
        )
        upstream = json.loads(result.stdout)
        if set(upstream) != {r["id"] for r in rows} or len(rows) != 76:
            raise ValueError("Incomplete discovery observations")
        for index, (row, native_fixture) in enumerate(zip(rows, fixtures, strict=True)):
            key = row["id"]
            sdk_fixture = prepare(root / f"sdk-{index}", row)
            native = normalize(upstream[key], native_fixture["base"])
            sdk = normalize(observe(sdk_fixture), sdk_fixture["base"])
            observations[key] = {
                "historicalPoints": row["covers"],
                "inputSha256": hashlib.sha256(
                    json.dumps(row["input"], sort_keys=True).encode()
                ).hexdigest(),
                "openclaw": native,
                "sdk": sdk,
                "status": "matched" if _same_json(native, sdk) else "mismatched",
            }
    if _validate_reference(reference, node, PIN) != target or check_sdk() != identity:
        raise ValueError("Source changed during discovery measurement")
    return {
        "target": target,
        "sdk": identity,
        "archive": DEC,
        "python": platform.python_version(),
        "platform": platform.system(),
        "driverSha256": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (Path(__file__), script, script.with_name("archive.py"))
        },
        "totals": dict(Counter(x["status"] for x in observations.values())),
        "observations": observations,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("reference", "node", "output"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    args = parser.parse_args()
    report = replay(args.reference.resolve(), args.node.resolve())
    args.output.write_text(
        json.dumps(report, ensure_ascii=True, separators=(",", ":")) + "\n", "ascii"
    )
    print(json.dumps(report["totals"]))
    return int(bool(report["totals"].get("mismatched")))


if __name__ == "__main__":
    raise SystemExit(main())
