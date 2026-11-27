import base64
import json
from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "review-decision")

AUTH = "Basic " + base64.b64encode(b"anna:secret").decode()
TREE = ["Apparel > Shorts", "Apparel > Shorts > Cargo Shorts"]
MODEL = {"reason": "Shorts are not snow pants.", "suggested_category": "Apparel > Shorts"}


def finding(row_id, product_id, type_, state, details=None, source="model", decided_by=""):
    return {
        "id": row_id,
        "partner_id": "P1",
        "product_id": product_id,
        "type": type_,
        "state": state,
        "details": json.dumps(details) if details else "",
        "content_hash": "h",
        "source": source,
        "decided_by": decided_by,
        "decided_at": "t0" if decided_by else "",
    }


FINDINGS = [
    finding(1, "A", "image_mismatch", "needs_review"),
    finding(2, "B", "category_suspicious", "needs_review", MODEL),
    finding(3, "B", "image_mismatch", "needs_review"),
    finding(4, "C", "field_missing:description", "confirmed", source="rule"),
    finding(5, "C", "image_mismatch", "needs_review"),
    finding(6, "D", "image_mismatch", "dismissed"),
    finding(7, "E", "ean_invalid", "confirmed", source="rule"),
    finding(8, "F", "image_mismatch", "confirmed", decided_by="anna"),
    finding(9, "G", "model_unavailable", "needs_review"),
    finding(10, "G", "ean_invalid", "confirmed", source="rule"),
    finding(11, "H", "image_mismatch", "dismissed", decided_by="anna"),
    finding(12, "H", "ean_invalid", "dismissed", source="rule", decided_by="anna"),
    {**finding(13, "I", "image_mismatch", "dismissed", decided_by="anna"), "content_hash": "old"},
    {**finding(14, "J", "image_mismatch", "sent_to_partner", decided_by="anna"), "updated_at": "s"},
    finding(15, "K", "image_mismatch", "sent_to_partner"),
    finding(16, "K", "category_suspicious", "needs_review"),
    {**finding(17, "L", "image_mismatch", "waived", decided_by="anna"), "updated_at": "s"},
]


# G was saved without a version: its check failed.
PRODUCTS = [
    {"partner_id": "P1", "product_id": p, "content_hash": "" if p == "G" else "h"}
    for p in "ABCDEFGHIJKL"
]


def event(product_id: str, name: str, at: str, actor: str = "anna", **changes) -> dict:
    return {
        "id": at,
        "entity": "finding",
        "partner_id": "P1",
        "product_id": product_id,
        "content_hash": "h",
        "finding": "image_mismatch",
        "event": name,
        "actor": actor,
        "at": at,
        **changes,
    }


def decide(body: dict, headers=None, events=()) -> dict:
    request = {"body": body, "headers": {"authorization": AUTH} if headers is None else headers}
    nodes = {
        "Review decision": [{"json": request}],
        "Read findings": [{"json": f} for f in FINDINGS],
        "Read categories": [{"json": {"path": p}} for p in TREE],
        "Read products": [{"json": p} for p in PRODUCTS],
        # A read that found nothing still passes one empty item on.
        "Read events": [{"json": e} for e in events] or [{"json": {}}],
    }
    return run_node("Decide", nodes, [])[0]["json"]


def logged(result: dict) -> list:
    return [(e["entity"], e["event"], e["finding"], e["actor"]) for e in result["events"]]


def test_publishing_the_only_suspicion_accepts_the_product():
    result = decide({"finding": "1", "decision": "publish"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"]) == ("dismissed", "anna")
    assert update["decided_at"]
    assert result["product"] == {
        "partner_id": "P1",
        "product_id": "A",
        "status": "accepted",
        "content_hash": "h",
    }
    assert logged(result) == [
        ("finding", "dismissed", "image_mismatch", "anna"),
        ("product", "accepted", "", "anna"),
    ]


@pytest.mark.parametrize("finding_id", ["3", "5"])
def test_publishing_keeps_a_product_with_other_open_findings_held(finding_id):
    result = decide({"finding": finding_id, "decision": "publish"})
    assert result["product"]["status"] == "held"
    assert [e[0] for e in logged(result)] == ["finding"]


def test_holding_confirms_the_finding_and_keeps_the_product_held():
    result = decide({"finding": "1", "decision": "hold"})
    assert [u["state"] for u in result["updates"]] == ["confirmed"]
    assert result["product"]["status"] == "held"
    assert logged(result) == [("finding", "confirmed", "image_mismatch", "anna")]


def details_after(body: dict) -> dict:
    return json.loads(decide(body)["updates"][0]["details"])


def test_holding_a_category_keeps_the_models_suggestion():
    details = details_after({"finding": "2", "decision": "hold", "category": "Apparel > Shorts"})
    assert (details["suggested_category"], details["suggested_by"]) == ("Apparel > Shorts", "model")
    assert details["reason"] == MODEL["reason"]


def test_reviewer_can_correct_the_suggested_category():
    body = {"finding": "2", "decision": "hold", "category": " Apparel > Shorts > Cargo Shorts "}
    details = details_after(body)
    assert details["suggested_category"] == "Apparel > Shorts > Cargo Shorts"
    assert details["suggested_by"] == "reviewer"


def test_category_outside_the_tree_is_refused():
    result = decide({"finding": "2", "decision": "hold", "category": "Apparel > Jeans"})
    assert (result["error"], result["status"]) == (True, 400)
    assert "Apparel > Jeans" in result["message"]


def test_category_is_ignored_when_publishing_or_for_other_findings():
    published = decide({"finding": "2", "decision": "publish", "category": "Apparel > Jeans"})
    assert json.loads(published["updates"][0]["details"]) == MODEL
    held = decide({"finding": "1", "decision": "hold", "category": "Apparel > Jeans"})
    assert held["updates"][0]["details"] == ""


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"decision": "hold"}, 400),
        ({"finding": "1", "decision": "reject_product"}, 400),
        ({"finding": "1", "decision": "confirm"}, 400),
        ({"decision": "send"}, 400),
        ({"finding": "1", "decision": "drop"}, 409),
        ({"finding": "1", "decision": "review"}, 409),
        ({"finding": "7", "decision": "review"}, 409),
        ({"finding": "1", "decision": "undo"}, 409),
        ({"finding": "6", "decision": "undo"}, 409),
        ({"finding": "13", "decision": "undo"}, 409),
        ({"finding": "99", "decision": "hold"}, 404),
        ({"finding": "6", "decision": "publish"}, 409),
        ({"finding": "4", "decision": "hold"}, 409),
    ],
)
def test_bad_requests_are_refused(body, status):
    result = decide(body)
    assert (result["error"], result["status"]) == (True, status)
    assert result["message"]


def test_reviewer_is_empty_without_a_login_header():
    result = decide({"finding": "1", "decision": "hold"}, headers={})
    assert result["updates"][0]["decided_by"] == ""


@pytest.mark.parametrize(
    ("back", "expected"),
    [
        ("/webhook/review?partner=P1", "/webhook/review?partner=P1"),
        ("https://example.com/", "/webhook/review"),
        ("/webhook/reviewer", "/webhook/review"),
        ("/webhook/history?days=30&now=published", "/webhook/history?days=30&now=published"),
        ("/webhook/history", "/webhook/history"),
        ("/webhook/historyx", "/webhook/review"),
        ("/webhook/kpi", "/webhook/review"),
        (None, "/webhook/review"),
    ],
)
def test_redirect_goes_back_to_a_page_of_the_review_only(back, expected):
    body = {"finding": "1", "decision": "hold"}
    if back is not None:
        body["back"] = back
    assert decide(body)["back"] == expected


def test_dropping_the_only_finding_to_send_publishes_the_product():
    result = decide({"finding": "7", "decision": "drop"})
    assert result["updates"][0]["state"] == "dismissed"
    assert result["updates"][0]["decided_by"] == "anna"
    assert result["product"]["status"] == "accepted"
    assert logged(result) == [
        ("finding", "dismissed", "ean_invalid", "anna"),
        ("product", "accepted", "", "anna"),
    ]


def test_dropping_one_of_two_findings_keeps_the_product_held():
    assert decide({"finding": "4", "decision": "drop"})["product"]["status"] == "held"


def test_held_suspicion_goes_back_to_review_without_a_decision():
    result = decide({"finding": "8", "decision": "review"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"], update["decided_at"]) == ("needs_review", "", "")
    assert result["product"]["status"] == "held"
    assert logged(result) == [("finding", "returned_to_review", "image_mismatch", "anna")]


def test_send_now_names_the_partner_and_changes_no_finding():
    result = decide({"decision": "send", "partner": "P1", "back": "/webhook/review?partner=P1"})
    assert (result["error"], result["send"], result["partner"]) == (False, True, "P1")
    assert result["back"] == "/webhook/review?partner=P1"
    assert "updates" not in result


def test_decisions_on_findings_are_not_a_send():
    assert decide({"finding": "1", "decision": "hold"})["send"] is False


def test_product_with_a_failed_check_stays_unchecked_while_held():
    still_held = decide({"finding": "9", "decision": "publish"})["product"]
    assert (still_held["status"], still_held["content_hash"]) == ("held", "")


def test_held_product_keeps_its_version():
    assert decide({"finding": "1", "decision": "hold"})["product"]["content_hash"] == "h"


def test_undoing_a_dropped_suspicion_puts_it_back_in_the_queue():
    result = decide({"finding": "11", "decision": "undo"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"], update["decided_at"]) == ("needs_review", "", "")
    assert (result["product"]["status"], result["product"]["content_hash"]) == ("held", "h")
    assert logged(result) == [
        ("finding", "decision_undone", "image_mismatch", "anna"),
        ("product", "held", "", "anna"),
    ]


def test_undoing_a_dropped_rule_finding_puts_it_back_to_send():
    [update] = decide({"finding": "12", "decision": "undo"})["updates"]
    assert (update["state"], update["decided_by"]) == ("confirmed", "")


def test_waiving_a_sent_finding_publishes_the_product_and_keeps_the_sending_time():
    result = decide({"finding": "14", "decision": "waive"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"], update["updated_at"]) == ("waived", "anna", "s")
    assert update["decided_at"]
    assert result["product"]["status"] == "accepted"
    assert logged(result) == [
        ("finding", "waived", "image_mismatch", "anna"),
        ("product", "accepted", "", "anna"),
    ]


def test_only_a_sent_finding_can_be_waived():
    assert decide({"finding": "1", "decision": "waive"})["status"] == 409


def test_undoing_a_waiver_gives_the_finding_back_to_the_partner():
    result = decide({"finding": "17", "decision": "undo"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"], update["updated_at"]) == (
        "sent_to_partner",
        "",
        "s",
    )
    assert result["product"]["status"] == "held"


def undone(finding_id: str, events: list) -> tuple:
    [update] = decide({"finding": finding_id, "decision": "undo"}, events=events)["updates"]
    return update["state"], update["decided_by"], update["decided_at"]


def test_undoing_a_waiver_keeps_the_holding_before_it():
    history = [
        event("L", "created", "t1", "model"),
        event("L", "confirmed", "t2", "ben"),
        event("L", "sent_to_partner", "t3", "partner-lists"),
        event("L", "waived", "t4"),
    ]
    assert undone("17", history) == ("sent_to_partner", "ben", "t2")


def test_undoing_a_drop_goes_back_to_the_holding_not_to_the_queue():
    history = [event("H", "confirmed", "t2", "ben"), event("H", "dismissed", "t3")]
    assert undone("11", history) == ("confirmed", "ben", "t2")


def test_undoing_a_suspicion_published_from_the_queue_puts_it_back_there():
    assert undone("11", [event("H", "dismissed", "t3")]) == ("needs_review", "", "")


@pytest.mark.parametrize(
    "history",
    [
        # Held, sent back to review, then published: the holding no longer stood.
        [
            event("H", "confirmed", "t1"),
            event("H", "returned_to_review", "t2"),
            event("H", "dismissed", "t3"),
        ],
        # Published, undone, then published again.
        [
            event("H", "dismissed", "t1"),
            event("H", "decision_undone", "t2"),
            event("H", "dismissed", "t3"),
        ],
        # Holdings of another version, another finding, another product and another partner.
        [
            event("H", "confirmed", "t1", content_hash="old"),
            event("H", "confirmed", "t1", finding="ean_invalid"),
            event("A", "confirmed", "t1"),
            event("H", "confirmed", "t1", partner_id="P2"),
            event("H", "dismissed", "t3"),
        ],
        # What a workflow did to the finding is not a reviewer's decision.
        [event("H", "confirmed", "t1", "rules"), event("H", "dismissed", "t3")],
    ],
)
def test_only_a_holding_that_still_stands_comes_back(history):
    assert undone("11", history) == ("needs_review", "", "")


def test_events_are_read_in_the_order_they_happened():
    history = [event("H", "dismissed", "t3"), event("H", "confirmed", "t2", "ben")]
    assert undone("11", history) == ("confirmed", "ben", "t2")


def test_a_finding_with_the_partner_keeps_the_product_held():
    assert decide({"finding": "16", "decision": "publish"})["product"]["status"] == "held"
