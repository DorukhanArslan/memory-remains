"""Check which real SDK Dreaming files the frozen main migration recognizes, without removing any."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_remains import Memory

from .frozen import PYTHON, REVISIONS, verify_product

FACT = "The support team meets on Monday afternoons in the east wing."


def replay(main: Path, dependency: Path) -> dict:
    verify_product()
    events: list[dict] = []
    with TemporaryDirectory() as work:
        root = Path(work)
        with Memory.from_workspace(root, dreaming=True, on_event=events.append) as memory:
            memory.curator().append_daily_note(FACT)
            memory.search("east wing")
        stores = {
            path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted((root / "memory" / ".dreams").glob("*.json"))
        }
    if not stores:
        raise RuntimeError("No SDK stores produced")
    annotated = {
        name: json.dumps({**json.loads(raw), "externalOwner": "sample"})
        for name, raw in stores.items()
    }
    output = subprocess.check_output(
        ["node", Path(__file__).with_suffix(".cjs"), main, REVISIONS["head"], "head", dependency],
        input=json.dumps({"sdk": stores, "unknown_field_control": annotated}),
        text=True,
        timeout=45,
    )
    return {
        "python": PYTHON,
        "head": REVISIONS["head"],
        "fact": FACT,
        "phases": [
            [event["phase"], event["outcome"]]
            for event in events
            if event["type"] == "memory.dream.completed"
        ],
        "stores": stores,
        "recognized_for_retirement": json.loads(output),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main", type=Path)
    parser.add_argument("dependency", type=Path, help="npm prefix containing the locked TypeBox")
    args = parser.parse_args()
    print(json.dumps(replay(args.main, args.dependency), indent=2))
