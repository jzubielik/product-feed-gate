import json
import zlib
from datetime import UTC, datetime, timedelta
from functools import partial

import pytest
from n8n_code import WORKFLOWS, run_node

run_node = partial(run_node, "partner-lists")

PARTNERS = [
    {"partner_id": "A", "name": "Partner A", "email": "a@example.com"},
    {"partner_id": "B", "name": "Partner B", "email": ""},
]


def finding(partner: str, product_id: str, type_: str, state: str = "confirmed") -> dict:
    return {
        "id": zlib.crc32(f"{partner}/{product_id}/{type_}".encode()) % 1000 + 1,
        "partner_id": partner,
        "product_id": product_id,
        "type": type_,
        "state": state,
        "content_hash": "h",
        "details": "",
    }


@pytest.mark.parametrize(
    ("trigger", "partner", "scheduled"),
    [
        ({}, "", False),
        ({"partner": "A"}, "A", False),
        ({"body": {"partner": "B"}}, "B", False),
        ({"scheduled": True}, "", True),
    ],
)
def test_scope_is_one_partner_or_all_and_says_whether_the_schedule_asked(
    trigger, partner, scheduled
):
    scope = {"partner": partner, "scheduled": scheduled}
    assert run_node("Scope", {}, [{"json": trigger}]) == [{"json": scope}]


def test_hourly_run_is_the_only_one_marked_as_scheduled():
    workflow = json.loads((WORKFLOWS / "partner-lists.json").read_text())
    after = {a: c["main"][0][0]["node"] for a, c in workflow["connections"].items()}
    assert (after["Every hour"], after["Scheduled"]) == ("Scheduled", "Scope")
    assert (after["Run via webhook"], after["When called by another workflow"]) == (
        "Scope",
        "Scope",
    )


def to_send(rows: list, partner: str = "", scheduled: bool = False) -> list:
    nodes = {
        "Scope": [{"json": {"partner": partner, "scheduled": scheduled}}],
        "Read findings": [{"json": r} for r in rows],
    }
    return [f["json"]["product_id"] for f in run_node("To send", nodes, [])]


ROWS = [
    finding("A", "1", "ean_invalid"),
    finding("A", "2", "image_mismatch", "needs_review"),
    finding("A", "3", "image_mismatch", "sent_to_partner"),
    finding("A", "4", "model_unavailable"),
    finding("B", "5", "category_suspicious"),
]


def test_only_confirmed_findings_about_the_product_are_sent():
    assert to_send(ROWS) == ["1", "5"]


def test_one_partner_can_be_sent_alone():
    assert to_send(ROWS, partner="B") == ["5"]


def decided(minutes_ago: int, product_id: str) -> dict:
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    confirmed = finding("A", product_id, "image_mismatch")
    return {**confirmed, "decided_by": "anna", "decided_at": at.isoformat()}


CONFIRMED = [
    # A rule confirmed it: nobody can cancel it.
    {**finding("A", "1", "ean_invalid"), "decided_by": "", "decided_at": ""},
    decided(5, "2"),
    decided(61, "3"),
]


def test_hourly_list_leaves_an_hour_to_cancel_a_confirmation():
    assert to_send(CONFIRMED, scheduled=True) == ["1", "3"]


def test_list_asked_for_now_does_not_wait():
    assert to_send(CONFIRMED) == ["1", "2", "3"]
    assert to_send(CONFIRMED, partner="A") == ["1", "2", "3"]


def described(f: dict, wrong: str = "Wrong.", todo: str = "Fix.") -> dict:
    return {"json": {**f, "what_is_wrong": wrong, "what_to_do": todo}}


def product(partner: str, product_id: str, name: str = "") -> dict:
    content = '{"name": "%s"}' % (name or product_id)
    return {"json": {"partner_id": partner, "product_id": product_id, "content": content}}


def build(findings: list, products: list, events: list | None = None) -> list:
    nodes = {
        "Read products": products,
        "Read partners": [{"json": p} for p in PARTNERS],
        "Read events": [{"json": e} for e in events or [{}]],
    }
    return run_node("Build lists", nodes, findings)


def logged(name: str, at: str, product_id: str = "1") -> dict:
    """An event about sending the finding of product 1 that the lists below are built from."""
    return {
        "at": at,
        "entity": "finding",
        "partner_id": "A",
        "product_id": product_id,
        "content_hash": "h",
        "finding": "ean_invalid",
        "event": name,
    }


NOTE = "This list may repeat one we sent on 27 Nov: a technical error kept us from recording it."


@pytest.mark.parametrize(
    ("events", "repeats"),
    [
        # The e-mail may have left: the attempt is the last thing known.
        ([logged("sending", "2026-11-27T07:00:00Z")], True),
        ([], False),
        # The e-mail did not leave.
        (
            [
                logged("sending", "2026-11-27T07:00:00Z"),
                logged("send_failed", "2026-11-27T07:00:01Z"),
            ],
            False,
        ),
        # An attempt about another product.
        ([logged("sending", "2026-11-27T07:00:00Z", product_id="2")], False),
    ],
)
def test_list_says_when_it_may_repeat_one_that_was_not_recorded(events, repeats):
    findings = [described(finding("A", "1", "ean_invalid"))]
    [item] = build(findings, [product("A", "1")], events)
    assert (NOTE in item["json"]["message"], NOTE in item["json"]["html"]) == (repeats, repeats)


def test_one_list_per_partner_with_address_and_attachment():
    findings = [
        described(finding("B", "9", "ean_invalid")),
        described(finding("A", "1", "ean_invalid")),
    ]
    a, b = build(findings, [product("A", "1"), product("B", "9")])
    assert (a["json"]["partner_id"], a["json"]["email"]) == ("A", "a@example.com")
    assert (b["json"]["partner_id"], b["json"]["email"]) == ("B", "")
    assert a["json"]["subject"] == "1 product needs corrections"
    assert a["json"]["file_name"].startswith("corrections-A-")
    assert a["json"]["file_name"].endswith(".csv")
    assert a["json"]["rows"] == [
        {"product_id": "1", "product_name": "1", "what_is_wrong": "Wrong.", "what_to_do": "Fix."}
    ]
    assert a["json"]["findings"] == [finding("A", "1", "ean_invalid")]


def test_message_lists_every_point_and_counts_products():
    findings = [
        described(finding("A", "1", "field_missing:description"), "No description.", "Add one."),
        described(finding("A", "1", "ean_invalid"), "Bad EAN.", "Correct it."),
        described(finding("A", "2", "image_mismatch"), "Wrong image.", "Replace it."),
    ]
    [item] = build(findings, [product("A", "1", "Shorts"), product("A", "2", "Hat")])
    message = item["json"]["message"]
    assert message.startswith("Hello Partner A,\n\n2 of your products are held back")
    assert "- 1 Shorts: No description. Add one." in message
    assert "- 2 Hat: Wrong image. Replace it." in message
    assert item["json"]["subject"] == "2 products need corrections"


def test_mail_also_comes_laid_out_with_one_row_for_each_point():
    findings = [
        described(finding("A", "1", "ean_invalid"), "Bad <b>EAN</b>.", "Correct it."),
        described(finding("A", "2", "image_mismatch"), "Wrong image.", "Replace it."),
    ]
    [item] = build(findings, [product("A", "1", "Shorts"), product("A", "2", "Hat")])
    html = item["json"]["html"]
    assert ">2 of your products are held back from the shop until the points" in html
    assert ">Hello Partner A,</p>" in html
    assert ">The attached list has the same points as a table.</p>" in html
    assert html.count("<br><span") == 2
    assert "<b>Shorts</b>" in html
    assert "Bad &lt;b&gt;EAN&lt;/b&gt;." in html
    assert "Corrected products are checked again with your next catalogue update." in html


LIST = {"json": {"partner_id": "A", "findings": [finding("A", "1", "ean_invalid")]}}


def send_list(name: str, nodes: dict, items: list) -> list:
    from n8n_code import run_node as run

    return run("send-list", name, nodes, items)


@pytest.mark.parametrize(
    ("mail", "states"),
    [
        ({"accepted": ["a@example.com"]}, [("1", "sent_to_partner")]),
        ({"error": "connection refused"}, []),
    ],
)
def test_findings_are_marked_sent_only_when_the_mail_left(mail, states):
    nodes = {"When called by another workflow": [LIST]}
    sent = send_list("Sent findings", nodes, [{"json": mail}])
    assert [(f["json"]["product_id"], f["json"]["state"]) for f in sent] == states
    assert all(f["json"]["updated_at"] for f in sent)


def test_sent_findings_are_logged():
    sent = [{"json": {**finding("A", "1", "ean_invalid"), "updated_at": "t1"}}]
    [event] = send_list("Events", {"Sent findings": sent}, [])
    assert event["json"] == {
        "at": "t1",
        "run_id": "",
        "entity": "finding",
        "partner_id": "A",
        "product_id": "1",
        "content_hash": "h",
        "finding": "ean_invalid",
        "event": "sent_to_partner",
        "actor": "partner-lists",
    }


def test_each_list_is_marked_sent_in_the_run_that_sends_it():
    workflow = json.loads((WORKFLOWS / "send-list.json").read_text())
    order = ["Send e-mail"]
    while order[-1] in workflow["connections"]:
        order.append(workflow["connections"][order[-1]]["main"][0][0]["node"])
    assert order == [
        "Send e-mail",
        "Sent findings",
        "Mark sent",
        "Events",
        "Save events",
    ]


def test_attempt_is_logged_before_the_mail_leaves():
    workflow = json.loads((WORKFLOWS / "send-list.json").read_text())
    order = ["When called by another workflow"]
    while order[-1] != "Send e-mail":
        order.append(workflow["connections"][order[-1]]["main"][0][0]["node"])
    assert order.index("Save attempt") < order.index("Send e-mail")
    [event] = send_list("Attempt", {"When called by another workflow": [LIST]}, [LIST])
    assert (event["json"]["event"], event["json"]["product_id"]) == ("sending", "1")
    assert event["json"]["actor"] == "partner-lists"


@pytest.mark.parametrize(
    ("mail", "events"),
    [({"error": "connection refused"}, ["send_failed"]), ({"accepted": ["a@example.com"]}, [])],
)
def test_mail_that_did_not_leave_is_logged(mail, events):
    nodes = {"When called by another workflow": [LIST]}
    logged_events = send_list("Not sent", nodes, [{"json": mail}])
    assert [e["json"]["event"] for e in logged_events] == events


def test_list_says_how_its_sending_ended_after_it_is_logged():
    workflow = json.loads((WORKFLOWS / "send-list.json").read_text())
    after = {a: c["main"][0][0]["node"] for a, c in workflow["connections"].items()}
    assert (after["Not sent"], after["Save not sent"]) == ("Save not sent", "Unsent list")
    # The workflow gives back what its last node gave: a list that was sent ends without
    # anything, a list that was not ends with its partner and the error.
    assert "Save events" not in after
    # A list that was not sent must not stop the run: the lists of the other partners still go
    # out, and the caller reports every one that did not.
    assert not [n for n in workflow["nodes"] if n["type"].endswith("stopAndError")]


def test_recording_is_retried_and_its_failure_stops_the_run():
    workflow = json.loads((WORKFLOWS / "send-list.json").read_text())
    nodes = {n["name"]: n for n in workflow["nodes"]}
    for name in ("Save attempt", "Mark sent", "Save events", "Save not sent"):
        assert (nodes[name]["retryOnFail"], nodes[name]["maxTries"]) == (True, 3)
    # A data table upsert that goes on after an error passes several items on as if they were
    # saved, so the node has to stop the run.
    assert "onError" not in nodes["Mark sent"]


def test_one_list_that_fails_does_not_stop_the_others_and_every_failure_is_reported():
    workflow = json.loads((WORKFLOWS / "partner-lists.json").read_text())
    nodes = {n["name"]: n for n in workflow["nodes"]}
    after = workflow["connections"]
    assert nodes["Send list"]["onError"] == "continueErrorOutput"
    # Lists that say they were not sent and lists whose sending stopped with an error.
    assert [out[0]["node"] for out in after["Send list"]["main"]] == ["Outcomes", "Outcomes"]
    assert after["Outcomes"]["main"][0][0]["node"] == "Not sent"
    assert after["Not sent"]["main"][0][0]["node"] == "Report failure"
    report = nodes["Report failure"]
    assert report["executeOnce"] is True
    assert "$input.all()" in report["parameters"]["errorMessage"]
    assert "partner_id" in report["parameters"]["errorMessage"]
