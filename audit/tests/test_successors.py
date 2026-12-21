"""A moved endpoint preserves the old finding and requires a fresh review."""

import pytest

from audit import model
from audit.sources import HERE, read


@pytest.mark.parametrize("key,original", model.SUCCESSORS)
def test_replacement_requires_stale_review_and_complete_exact_endpoints(key, original):
    archive = read(HERE / "baseline/initial/evidence.json.gz")
    record = archive["report"]["findings"][key]
    targets = model.SUCCESSORS[key, original]
    history = {**record, "python": [original], "upstream": []}

    def locate(names, stale):
        py = {
            "symbols": {
                name: {
                    "file": name.split("#")[0],
                    "name": name.split("#")[1],
                    "unit": True,
                    "line": 1,
                    "end": 50,
                    "qualified": name.split("#")[1],
                }
                for name in names
            }
        }
        py["files"] = {t["file"]: {"domain": record["domain"]} for t in py["symbols"].values()}
        return model.mappings({"symbols": {}}, py, {key: history}, {}, stale, links=[])

    rows, invalid = locate(targets, {key})
    assert not invalid
    assert rows[0]["status"] == "UNVERIFIED" and rows[0]["stale"]
    assert rows[0]["successors"] == {original: list(targets)}
    assert rows[0]["python"] == sorted(targets)
    assert locate(targets, set())[1] == {key: [original]}
    assert locate(targets[:-1], {key})[1] == {key: [original]}
    assert locate([t.replace(".py#", "_other.py#") for t in targets], {key})[1] == {key: [original]}
    old = original.rsplit(":", 1)[0]
    first = locate([old, *targets], {key})[0][0]
    assert first["python"] == [old] and "successors" not in first
    assert original in record["python"]
