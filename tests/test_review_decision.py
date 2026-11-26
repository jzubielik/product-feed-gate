import base64
import json
from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "review-decision")

AUTH = "Basic " + base64.b64encode(b"anna:secret").decode()
TREE = ["Apparel > Shorts", "Apparel > Shorts > Cargo Shorts"]
MODEL = {"reason": "Shorts are not snow pants.", "suggested_category": "Apparel > Shorts"}


def finding(row_id: int, product_id: str, type_: str, state: str, details: dict | None = None):
    return {
        "id": row_id,
        "partner_id": "P1",
        "product_id": product_id,
        "type": type_,
        "state": state,
        "details": json.dumps(details) if details else "",
        "content_hash": "h",
        "decided_by": "",
        "decided_at": "",
    }


FINDINGS = [
    finding(1, "A", "image_mismatch", "needs_review"),
    finding(2, "B", "category_suspicious", "needs_review", MODEL),
    finding(3, "B", "image_mismatch", "needs_review"),
    finding(4, "C", "field_missing:description", "confirmed"),
    finding(5, "C", "image_mismatch", "needs_review"),
    finding(6, "D", "image_mismatch", "dismissed"),
]


def decide(body: dict, headers=None) -> dict:
    request = {"body": body, "headers": {"authorization": AUTH} if headers is None else headers}
    nodes = {
        "Review decision": [{"json": request}],
        "Read findings": [{"json": f} for f in FINDINGS],
        "Read categories": [{"json": {"path": p}} for p in TREE],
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
        "decided_by": "anna",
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
        (None, "/webhook/review"),
    ],
)
def test_redirect_goes_back_to_the_review_page_only(back, expected):
    body = {"finding": "1", "decision": "hold"}
    if back is not None:
        body["back"] = back
    assert decide(body)["back"] == expected
