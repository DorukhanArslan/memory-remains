"""Optional replay of the reviewed post-freeze tip against the frozen main observations."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from audit import model, probes
from audit.evolution.frozen import verify_product
from audit.sources import HERE, checkout, digest, read, verify, write
from audit.versions import compare_cases

TIP = {
    "tag": "main",
    "commit": "9615247510cc9ee5b643d60e2c35567cdabcbe6a",
    "tree": "3493441cb146791bcb17be3bb6286abd700514e3",
}


def replay(source: Path | None) -> dict:
    verify_product()
    path, ref = checkout(TIP, source)
    archived = read(HERE / "baseline/initial/evidence.json.gz")
    prior = archived["candidates"]["main"]
    observed = probes.run(path)
    model.validate_observations(archived["inputRegister"], observed, False)
    comparison = compare_cases(prior, observed)
    verdicts = model.classify(observed, archived["report"]["contracts"], archived["open"])
    if verify(path, ref) != ref:
        raise ValueError("The main checkout changed during replay")
    verify_product()
    return dict(
        reference=ref,
        previous=archived["report"]["refs"]["main"],
        python=archived["report"]["refs"]["python"],
        hash=digest(observed),
        previousHash=digest(prior),
        comparison=comparison,
        verdicts=verdicts,
        observations=observed,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.source)
    write(args.out, result)
    counts = result["comparison"]["counts"]
    print(json.dumps({"transitions": counts, "cases": result["verdicts"]["counts"]}))
    if set(counts) & {"NO_VERDICT", "MISSING_CASE", "CHANGED_INPUT", "PYTHON_DRIFT"}:
        raise SystemExit(5)
    raise SystemExit(int(set(counts) != {"UNCHANGED"}))
