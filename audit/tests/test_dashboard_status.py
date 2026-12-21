"""Source judgments and their links stay attached to the inspected revisions."""

from audit import model, reports
from audit.evolution.frozen import PYTHON, REVISIONS
from audit.sources import PIN


def test_all_upgrade_anchors_use_the_observed_endpoint():
    rows = reports.upgrade_reviews()
    assert {row["observed_at"] for row in rows} == {"stable", "head"}
    assert any(row["changes"][0]["sha"] != row["reference"] for row in rows if row["changes"])
    for row in rows:
        assert row["historical"]
        assert row["pythonCommit"] == PYTHON
        assert row["reference"] == REVISIONS[row["observed_at"]]
        links = reports.review_test_links({}, row)
        assert [name for name, _ in links] == row["related_upstream_tests"]
        for name, url in links:
            assert url.endswith(f"/blob/{row['reference']}/{name}")


def test_mixed_review_status_and_source_pairs():
    rows = model.review_metadata(model.reviews())
    stale = {**rows["RISK-001"], "pythonCommit": PYTHON}
    current = rows["LIFE-001"]
    report = dict(
        id="example",
        timestamp="time",
        version="1",
        result="INCOMPLETE",
        findings={stale["id"]: stale, current["id"]: current},
        stale=[stale["id"]],
        refs={"upstream": PIN, "python": {"commit": current["pythonCommit"]}},
        classification={"counts": {}},
        contracts={},
        evolution=reports.upgrade_reviews()[:1],
        safety={},
        traits={},
        reused=False,
        unresolved={},
        metrics={},
        changes={},
        candidateResults={},
    )
    summary = reports.markdown(report)
    assert f"{stale['title']} · STALE at {PYTHON[:12]}" in summary
    assert f"{current['title']}**" in summary
    queue = reports.backlog(reports.action_items(report, []))
    assert queue.count("STALE source review") == 1
    assert "Historical upgrade review" in queue
    details = reports.details(report)
    assert current["verification"] in details
    assert f"{stale['severity']} / {stale['domain']}" in details
    assert f"complexity {stale['complexity']} / STALE" in details
    assert f"/blob/{PYTHON}/tests/" in details
    assert f"/blob/{current['pythonCommit']}/tests/" in details
    assert f"/blob/{PIN['commit']}/extensions/" in details
    assert f"/blob/{current['pythonCommit']}/audit/reviews/replay_lifecycle.py" in details


def test_original_sdk_does_not_link_to_unpublished_audit_tools():
    report = {
        "refs": {"python": {"commit": PYTHON}},
        "recordedEvidence": {
            "flush": {"source": "audit/flush/observations.json", "file": "recorded-flush.json"},
        },
    }
    rows = model.review_metadata(model.reviews())
    replay = dict(reports.review_test_links(report, rows["LIFE-001"]))
    assert replay["audit/reviews/replay_lifecycle.py"] == ""
    flush = dict(reports.review_test_links(report, rows["FLUSH-001"]))
    assert flush["audit/flush/observations.json"] == "recorded-flush.json"
