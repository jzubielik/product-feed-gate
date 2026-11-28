import json
from pathlib import Path

import pytest

WORKFLOWS = sorted((Path(__file__).parents[1] / "workflows").glob("*.json"))
HANDLER = "errorhandler001"
STARTED_FROM_OUTSIDE = {"n8n-nodes-base.webhook", "n8n-nodes-base.scheduleTrigger"}


def load(path: Path) -> dict:
    return json.loads(path.read_text())


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.stem)
def test_only_workflows_started_from_outside_report_their_failures(path):
    workflow = load(path)
    # A failure in a sub-workflow also fails its caller, which reports it: one alert, not two.
    started_from_outside = any(n["type"] in STARTED_FROM_OUTSIDE for n in workflow["nodes"])
    reports = workflow["settings"].get("errorWorkflow") == HANDLER
    assert reports == started_from_outside


def test_alert_is_sent_before_the_failure_is_recorded():
    handler = next(load(p) for p in WORKFLOWS if load(p)["id"] == HANDLER)
    order = ["On error"]
    while order[-1] in handler["connections"]:
        order.append(handler["connections"][order[-1]]["main"][0][0]["node"])
    assert order == ["On error", "Failure", "Send alert", "Save event"]
    # The table may be what failed: recording must not stop the run that has already alerted.
    save = next(n for n in handler["nodes"] if n["name"] == "Save event")
    assert save["onError"] == "continueRegularOutput"
