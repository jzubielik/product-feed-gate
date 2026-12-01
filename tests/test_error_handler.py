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


@pytest.mark.parametrize("field", ["what", "next"])
def test_alert_has_its_own_words_for_every_workflow_that_reports(field):
    handler = next(load(p) for p in WORKFLOWS if load(p)["id"] == HANDLER)
    failure = next(n for n in handler["nodes"] if n["name"] == "Failure")
    words = next(
        a for a in failure["parameters"]["assignments"]["assignments"] if a["name"] == field
    )
    reporting = [w["name"] for w in map(load, WORKFLOWS) if "errorWorkflow" in w["settings"]]
    assert [name for name in reporting if f'"{name}": ' not in words["value"]] == []


def test_alert_shows_the_words_a_workflow_reported_its_failure_with():
    # n8n replaces a message that holds a network error code (ENOTFOUND, ECONNREFUSED) with a
    # general one and keeps the text a Stop and Error node gave as the first of `messages`.
    handler = next(load(p) for p in WORKFLOWS if load(p)["id"] == HANDLER)
    failure = next(n for n in handler["nodes"] if n["name"] == "Failure")
    fields = {a["name"]: a["value"] for a in failure["parameters"]["assignments"]["assignments"]}
    assert "stopAndError" in fields["message"]
    assert "error.messages?.[0]" in fields["message"]


def test_alert_is_sent_before_the_failure_is_recorded():
    handler = next(load(p) for p in WORKFLOWS if load(p)["id"] == HANDLER)
    order = ["On error"]
    while order[-1] in handler["connections"]:
        order.append(handler["connections"][order[-1]]["main"][0][0]["node"])
    assert order == [
        "On error",
        "Failure",
        "Recent alerts",
        "First in a while",
        "Mail",
        "Send alert",
        "Save event",
    ]
    # A failure that repeats within minutes is recorded without another mail.
    assert handler["connections"]["First in a while"]["main"][1][0]["node"] == "Save event"
    # The table may be what failed: recording must not stop the run that has already alerted.
    save = next(n for n in handler["nodes"] if n["name"] == "Save event")
    assert save["onError"] == "continueRegularOutput"
    # And the mail server may be: the failure is still recorded.
    send = next(n for n in handler["nodes"] if n["name"] == "Send alert")
    assert send["onError"] == "continueRegularOutput"


def test_reviewer_gets_a_page_when_saving_a_decision_fails():
    decision = next(load(p) for p in WORKFLOWS if p.stem == "review-decision")
    nodes = {n["name"]: n for n in decision["nodes"]}
    after = {
        name: [[o["node"] for o in out] for out in c["main"]]
        for name, c in decision["connections"].items()
    }
    for name in ("Save events", "Save findings", "Save product"):
        assert nodes[name]["onError"] == "continueErrorOutput"
        assert after[name][1] == ["Failure"]
    # The node that sends a list always passes an item on, so its failure is told apart by the
    # item, not by the output it leaves through.
    assert nodes["Send list"]["onError"] == "continueRegularOutput"
    assert after["Send list"] == [["List sent"]]
    assert after["List sent"] == [["Respond sent"], ["Failure"]]
    # A read always passes an item on, so a failed one is told by the item too.
    for name in ("Read findings", "Read products", "Read categories"):
        assert nodes[name]["onError"] == "continueRegularOutput"
    assert after["Read categories"] == [["Tables read"]]
    assert after["Tables read"] == [["Decide"], ["Failure"]]
    assert nodes["Decide"]["onError"] == "continueErrorOutput"
    assert after["Decide"][1] == ["Failure"]
    order = ["Failure"]
    while order[-1] in after and after[order[-1]][0]:
        order.append(after[order[-1]][0][0])
    assert order == ["Failure", "Failure page", "Respond failure", "Sub-workflow reported it"]
    # The run still ends as failed, so the process owner is told; a failed sub-workflow has
    # told them itself.
    assert after["Sub-workflow reported it"] == [[], ["Report failure"]]


def test_every_page_is_built_behind_one_place_that_answers_when_it_fails():
    pages = next(load(p) for p in WORKFLOWS if p.stem == "pages")
    nodes = {n["name"]: n for n in pages["nodes"]}
    after = {
        a: [[o["node"] for o in out] for out in c["main"]] for a, c in pages["connections"].items()
    }
    builders = [n for n in pages["nodes"] if n["type"] == "n8n-nodes-base.executeWorkflow"]
    assert sorted(n["parameters"]["workflowId"]["value"] for n in builders) == [
        "historypage001",
        "kpipage001",
        "reviewpage001",
    ]
    for builder in builders:
        assert builder["onError"] == "continueRegularOutput"
        assert after[builder["name"]] == [["Page built"]]
    assert after["Page built"] == [["Respond"], ["Failure"]]
    order = ["Failure"]
    while order[-1] in after:
        order.append(after[order[-1]][0][0])
    assert order == ["Failure", "Failure page", "Respond failure", "Report failure"]
    assert nodes["Respond failure"]["parameters"]["options"]["responseCode"] == 500


@pytest.mark.parametrize("flag", ["fixed", "repeated"])
def test_digest_counts_no_failed_check_as_a_partners_correction(flag):
    digest = next(load(p) for p in WORKFLOWS if p.stem == "daily-digest")
    flags = next(n for n in digest["nodes"] if n["name"] == "Flags")
    value = next(a for a in flags["parameters"]["assignments"]["assignments"] if a["name"] == flag)
    assert "!$json.type.startsWith('model_')" in value["value"]
