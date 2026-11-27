from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "close-findings")


def finding(row_id: int, product_id: str, type_: str, state: str, version: str) -> dict:
    return {
        "id": row_id,
        "partner_id": "P1",
        "product_id": product_id,
        "type": type_,
        "state": state,
        "content_hash": version,
        "superseded_by": "",
    }


def product(product_id: str, version: str, partner: str = "P1", checked_at: str = "") -> dict:
    row = {"partner_id": partner, "product_id": product_id, "content_hash": version}
    return {"json": {**row, "checked_at": checked_at}}


def close(findings: list, products: list) -> dict:
    nodes = {"Read findings": [{"json": f} for f in findings], "Read products": products}
    return {c["json"]["id"]: c["json"] for c in run_node("Close earlier versions", nodes, [])}


@pytest.mark.parametrize("state", ["needs_review", "confirmed", "sent_to_partner", "waived"])
def test_open_finding_of_an_earlier_version_without_a_repeat_is_resolved(state):
    closed = close([finding(1, "A", "category_suspicious", state, "v1")], [product("A", "v2")])
    assert (closed[1]["state"], closed[1]["superseded_by"]) == ("resolved", "")
    assert closed[1]["updated_at"]


def test_repeated_finding_supersedes_the_earlier_one():
    findings = [
        finding(1, "A", "image_mismatch", "sent_to_partner", "v1"),
        finding(2, "A", "image_mismatch", "needs_review", "v2"),
    ]
    closed = close(findings, [product("A", "v2")])
    assert list(closed) == [1]
    assert (closed[1]["state"], closed[1]["superseded_by"]) == ("superseded", "2")


def test_only_the_same_type_counts_as_a_repeat():
    findings = [
        finding(1, "A", "category_suspicious", "confirmed", "v1"),
        finding(2, "A", "image_mismatch", "needs_review", "v2"),
    ]
    assert close(findings, [product("A", "v2")])[1]["state"] == "resolved"


@pytest.mark.parametrize("state", ["dismissed", "resolved", "superseded"])
def test_closed_findings_are_left_alone(state):
    assert close([finding(1, "A", "image_mismatch", state, "v1")], [product("A", "v2")]) == {}


def test_findings_of_the_current_version_stay_open():
    assert (
        close([finding(1, "A", "image_mismatch", "needs_review", "v2")], [product("A", "v2")]) == {}
    )


def test_products_are_told_apart_by_partner():
    findings = [finding(1, "A", "image_mismatch", "confirmed", "v1")]
    assert close(findings, [product("A", "v2", partner="P2"), product("A", "v1")]) == {}


def test_running_again_changes_nothing():
    findings = [
        finding(1, "A", "image_mismatch", "superseded", "v1"),
        finding(2, "A", "image_mismatch", "needs_review", "v2"),
    ]
    assert close(findings, [product("A", "v2")]) == {}


def test_empty_tables_close_nothing():
    assert close([], [{"json": {}}]) == {}


def test_closed_findings_are_logged_with_the_run():
    closed = [
        {"json": {**finding(1, "A", "image_mismatch", "resolved", "v1"), "updated_at": "t1"}},
        {"json": {**finding(2, "B", "ean_invalid", "superseded", "v1"), "updated_at": "t1"}},
    ]
    nodes = {
        "When called by another workflow": [{"json": {"run_id": "r7"}}],
        "Close earlier versions": closed,
    }
    events = [e["json"] for e in run_node("Events", nodes, [])]
    assert [(e["product_id"], e["finding"], e["event"]) for e in events] == [
        ("A", "image_mismatch", "resolved"),
        ("B", "ean_invalid", "superseded"),
    ]
    assert {(e["run_id"], e["actor"], e["entity"], e["at"]) for e in events} == {
        ("r7", "intake", "finding", "t1")
    }


def failed_check(created_at: str) -> dict:
    return {**finding(1, "A", "model_unavailable", "needs_review", "v1"), "created_at": created_at}


def test_failed_check_is_resolved_once_the_check_ran():
    closed = close([failed_check("t1")], [product("A", "v1", checked_at="t2")])
    assert (closed[1]["state"], closed[1]["superseded_by"]) == ("resolved", "")


def test_failed_check_stays_open_until_the_product_is_checked():
    assert close([failed_check("t1")], [product("A", "", checked_at="t1")]) == {}
    assert close([failed_check("t1")], [product("A", "v1", checked_at="t1")]) == {}


def test_product_without_a_version_closes_nothing():
    assert close([finding(1, "A", "image_mismatch", "confirmed", "v1")], [product("A", "")]) == {}
