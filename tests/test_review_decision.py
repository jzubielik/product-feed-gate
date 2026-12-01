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
    {**finding(13, "I", "image_mismatch", "dismissed", decided_by="anna"), "content_hash": "old"},
    finding(14, "J", "image_mismatch", "sent_to_partner", decided_by="anna"),
    finding(15, "K", "image_mismatch", "sent_to_partner"),
    finding(16, "K", "category_suspicious", "needs_review"),
    finding(17, "L", "model_unavailable", "needs_review"),
]


# The checks of G and L failed, so they were saved without a version.
PRODUCTS = [
    {"partner_id": "P1", "product_id": p, "content_hash": "" if p in "GL" else "h"}
    for p in "ABCDEFGHIJKL"
]


def decide(body: dict, headers=None) -> dict:
    request = {"body": body, "headers": {"authorization": AUTH} if headers is None else headers}
    nodes = {
        "Review decision": [{"json": request}],
        "Read findings": [{"json": f} for f in FINDINGS],
        "Read categories": [{"json": {"path": p}} for p in TREE],
        "Read products": [{"json": p} for p in PRODUCTS],
    }
    return run_node("Decide", nodes, [])[0]["json"]


def logged(result: dict) -> list:
    return [(e["entity"], e["event"], e["finding"], e["actor"]) for e in result["events"]]


def test_confirming_tells_nothing_yet_and_keeps_the_product_out_of_the_shop():
    result = decide({"finding": "1", "decision": "confirm"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"]) == ("confirmed", "anna")
    assert update["decided_at"] == update["updated_at"] != ""
    assert logged(result) == [("finding", "confirmed", "image_mismatch", "anna")]
    assert result["product"] == {"partner_id": "P1", "product_id": "A", "content_hash": "h"}
    assert (result["error"], result["send"]) == (False, False)


def test_dismissing_the_only_suspicion_lets_the_product_into_the_shop():
    result = decide({"finding": "1", "decision": "dismiss"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"]) == ("dismissed", "anna")
    assert logged(result) == [
        ("finding", "dismissed", "image_mismatch", "anna"),
        ("product", "accepted", "", "anna"),
    ]
    assert result["events"][0]["content_hash"] == "h"


@pytest.mark.parametrize("finding_id", ["2", "5", "16"])
def test_dismissing_keeps_a_product_with_another_holding_finding_out(finding_id):
    result = decide({"finding": finding_id, "decision": "dismiss"})
    assert [e["entity"] for e in result["events"]] == ["finding"]


def test_product_is_not_given_a_status():
    assert "status" not in decide({"finding": "1", "decision": "dismiss"})["product"]


def details_after(body: dict) -> dict:
    return json.loads(decide(body)["updates"][0]["details"])


def test_confirming_a_category_keeps_the_models_suggestion():
    details = details_after({"finding": "2", "decision": "confirm", "category": "Apparel > Shorts"})
    assert (details["suggested_category"], details["suggested_by"]) == ("Apparel > Shorts", "model")
    assert details["reason"] == MODEL["reason"]


def test_reviewer_can_correct_the_suggested_category():
    path = "Apparel > Shorts > Cargo Shorts"
    details = details_after({"finding": "2", "decision": "confirm", "category": f"  {path} "})
    assert (details["suggested_category"], details["suggested_by"]) == (path, "reviewer")


def test_category_outside_the_tree_is_refused():
    result = decide({"finding": "2", "decision": "confirm", "category": "Toys"})
    assert (result["error"], result["status"]) == (True, 400)
    assert "Toys" in result["message"]


def test_category_is_ignored_when_dismissing_or_for_other_findings():
    dismissed = decide({"finding": "2", "decision": "dismiss", "category": "Toys"})
    assert dismissed["updates"][0]["details"] == json.dumps(MODEL)
    image = decide({"finding": "1", "decision": "confirm", "category": "Toys"})
    assert image["updates"][0]["details"] == ""


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({}, 400),
        ({"finding": "1"}, 400),
        ({"decision": "confirm"}, 400),
        ({"finding": "99", "decision": "confirm"}, 404),
        # Decisions that existed before the verdict and the publishing were told apart.
        ({"finding": "1", "decision": "hold"}, 400),
        ({"finding": "1", "decision": "publish"}, 400),
        ({"finding": "7", "decision": "drop"}, 400),
        ({"finding": "14", "decision": "waive"}, 400),
        ({"finding": "11", "decision": "undo"}, 400),
        # A verdict is given once.
        ({"finding": "8", "decision": "confirm"}, 409),
        ({"finding": "8", "decision": "dismiss"}, 409),
        ({"finding": "11", "decision": "confirm"}, 409),
        # A rule's finding and a finding the partner already has cannot be dismissed.
        ({"finding": "7", "decision": "dismiss"}, 409),
        ({"finding": "14", "decision": "dismiss"}, 409),
        ({"decision": "send"}, 400),
    ],
)
def test_bad_requests_are_refused(body, status):
    result = decide(body)
    assert (result["error"], result["status"]) == (True, status)


def test_reviewer_is_empty_without_a_login_header():
    result = decide({"finding": "1", "decision": "confirm"}, headers={})
    assert result["updates"][0]["decided_by"] == ""


@pytest.mark.parametrize(
    ("back", "expected"),
    [
        ("/webhook/review?partner=P1", "/webhook/review?partner=P1"),
        ("https://example.com/", "/webhook/review"),
        ("/webhook/reviewer", "/webhook/review"),
        ("/webhook/history?days=30&status=dismissed", "/webhook/history?days=30&status=dismissed"),
        ("/webhook/history", "/webhook/history"),
        ("/webhook/historyx", "/webhook/review"),
        ("/webhook/kpi", "/webhook/review"),
        (None, "/webhook/review"),
    ],
)
def test_redirect_goes_back_to_a_page_of_the_review_only(back, expected):
    body = {"finding": "1", "decision": "confirm"}
    if back is not None:
        body["back"] = back
    assert decide(body)["back"] == expected


def test_cancelling_a_confirmation_puts_the_suspicion_back_in_the_queue():
    result = decide({"finding": "8", "decision": "cancel"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"], update["decided_at"]) == ("needs_review", "", "")
    assert logged(result) == [("finding", "returned_to_review", "image_mismatch", "anna")]


def test_cancelling_a_dismissal_takes_the_product_out_of_the_shop_again():
    result = decide({"finding": "11", "decision": "cancel"})
    [update] = result["updates"]
    assert (update["state"], update["decided_by"]) == ("needs_review", "")
    assert logged(result) == [
        ("finding", "returned_to_review", "image_mismatch", "anna"),
        ("product", "held", "", "anna"),
    ]
    assert result["product"]["content_hash"] == "h"


NO_LONGER = "This finding is now “{}”, so this decision no longer applies. Reload the page."


@pytest.mark.parametrize(
    ("finding_id", "status", "reason"),
    [
        # Nothing was decided yet.
        (
            "1",
            409,
            NO_LONGER.format("needs review"),
        ),
        # The partner already has it.
        (
            "14",
            409,
            NO_LONGER.format("sent to partner"),
        ),
        # A rule confirmed it.
        ("7", 409, "Only a decision made by a reviewer can be cancelled."),
        # Nobody is recorded as having dismissed it.
        ("6", 409, "Only a decision made by a reviewer can be cancelled."),
        # The partner has sent a new version since the dismissal.
        (
            "13",
            409,
            "The partner has sent a new version of this product since this decision, "
            "so it can no longer be cancelled.",
        ),
    ],
)
def test_verdict_that_cannot_be_cancelled(finding_id, status, reason):
    result = decide({"finding": finding_id, "decision": "cancel"})
    assert (result["status"], result["message"]) == (status, reason)


def test_send_now_names_the_partner_and_changes_no_finding():
    result = decide({"decision": "send", "partner": "P1", "back": "/webhook/review?partner=P1"})
    assert (result["send"], result["partner"]) == (True, "P1")
    assert result["back"] == "/webhook/review?partner=P1"
    assert "updates" not in result


def test_decisions_on_findings_are_not_a_send():
    assert decide({"finding": "1", "decision": "confirm"})["send"] is False


def test_product_with_a_failed_check_stays_unchecked_while_another_finding_holds_it():
    assert decide({"finding": "9", "decision": "dismiss"})["product"]["content_hash"] == ""


def test_product_let_through_after_a_failed_check_counts_as_checked_in_this_version():
    result = decide({"finding": "17", "decision": "dismiss"})
    assert result["product"]["content_hash"] == "h"
    assert logged(result)[1] == ("product", "accepted", "", "anna")


def test_confirmed_product_keeps_its_version():
    assert decide({"finding": "1", "decision": "confirm"})["product"]["content_hash"] == "h"


def test_workflow_reads_no_history_and_saves_no_product_status():
    from n8n_code import WORKFLOWS

    workflow = json.loads((WORKFLOWS / "review-decision.json").read_text())
    nodes = {n["name"]: n for n in workflow["nodes"]}
    assert "Read events" not in nodes
    assert set(nodes["Save product"]["parameters"]["columns"]["value"]) == {
        "partner_id",
        "product_id",
        "content_hash",
    }
