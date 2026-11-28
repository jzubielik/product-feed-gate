from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "partner-lists")

PARTNERS = [
    {"partner_id": "A", "name": "Partner A", "email": "a@example.com"},
    {"partner_id": "B", "name": "Partner B", "email": ""},
]


def finding(partner: str, product_id: str, type_: str, state: str = "confirmed") -> dict:
    return {
        "id": hash((partner, product_id, type_)) % 1000,
        "partner_id": partner,
        "product_id": product_id,
        "type": type_,
        "state": state,
        "content_hash": "h",
        "details": "",
    }


@pytest.mark.parametrize(
    ("trigger", "partner"),
    [({}, ""), ({"partner": "A"}, "A"), ({"body": {"partner": "B"}}, "B")],
)
def test_scope_is_one_partner_or_all(trigger, partner):
    assert run_node("Scope", {}, [{"json": trigger}]) == [{"json": {"partner": partner}}]


def to_send(rows: list, partner: str = "") -> list:
    nodes = {
        "Scope": [{"json": {"partner": partner}}],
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


def described(f: dict, wrong: str = "Wrong.", todo: str = "Fix.") -> dict:
    return {"json": {**f, "what_is_wrong": wrong, "what_to_do": todo}}


def product(partner: str, product_id: str, name: str = "") -> dict:
    content = '{"name": "%s"}' % (name or product_id)
    return {"json": {"partner_id": partner, "product_id": product_id, "content": content}}


def build(findings: list, products: list) -> list:
    nodes = {"Read products": products, "Read partners": [{"json": p} for p in PARTNERS]}
    return run_node("Build lists", nodes, findings)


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


def test_findings_are_marked_sent_only_when_the_mail_left():
    lists = [
        {"json": {"partner_id": "A", "findings": [finding("A", "1", "ean_invalid")]}},
        {"json": {"partner_id": "C", "findings": [finding("C", "7", "ean_invalid")]}},
    ]
    results = [
        {"json": {"partner_id": "A", "sent": True}},
        {"json": {"partner_id": "C", "sent": False}},
    ]
    sent = run_node("Sent findings", {"With address": lists}, results)
    assert [(f["json"]["product_id"], f["json"]["state"]) for f in sent] == [
        ("1", "sent_to_partner")
    ]
    assert sent[0]["json"]["updated_at"]


def test_sent_findings_are_logged():
    sent = [{"json": {**finding("A", "1", "ean_invalid"), "updated_at": "t1"}}]
    [event] = run_node("Events", {"Sent findings": sent}, [])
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


@pytest.mark.parametrize(
    ("mail", "sent", "error"),
    [
        ({"accepted": ["a@example.com"]}, True, ""),
        ({"error": "connection refused"}, False, "connection refused"),
    ],
)
def test_sending_reports_whether_the_mail_left(mail, sent, error):
    from n8n_code import run_node as run

    nodes = {"When called by another workflow": [{"json": {"partner_id": "A"}}]}
    [result] = run("send-list", "Result", nodes, [{"json": mail}])
    assert result["json"] == {"partner_id": "A", "sent": sent, "error": error}
