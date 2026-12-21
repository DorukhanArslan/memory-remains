"""Historical sources for the December review, independent of future baseline upgrades."""

import subprocess
from pathlib import Path

REVISIONS = {
    "pinned": "ba32dcf00fb71074f3e8bac94d14c1cb009430a0",
    "stable": "012a4574c4f1eb233ebdcdf75fc0b4fcd9786c76",
    "head": "e3f342a97f426d678c3dc1cb656003ae71567b37",
}
PYTHON = "d51d9a60553250748dfba890224b619aa3a6eadd"


def verify_product() -> None:
    repo = Path(__file__).resolve().parents[2]
    subprocess.run(
        ["git", "-C", repo, "diff", "--exit-code", PYTHON, "--", "memory_remains"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    unknown = subprocess.check_output(
        ["git", "-C", repo, "ls-files", "--others", "--exclude-standard", "--", "memory_remains"]
    )
    if unknown:
        raise ValueError("Unexpected files in the SDK source")
