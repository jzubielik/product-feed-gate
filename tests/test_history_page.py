import json
from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "history-page")

NOW = "2026-11-27T12:00:00.000Z"
DAY = "2026-11-26T"


def finding(row_id: int, state: str, product: str = "A", version: str = "v1", **fields) -> dict:
    return {
        "id": row_id,
        "partner_id": "P1",
        "product_id": product,
        "content_hash": version,
        "type": "image_mismatch",
        "source": "model",
        "state": state,
        "details": "{}",
        "superseded_by": "",
        **fields,
    }


def event(hour: str, name: str, actor: str = "anna", product: str = "A", **fields) -> dict:
    return {
        "at": f"{DAY}{hour}:00:00Z",
        "entity": "finding",
        "partner_id": "P1",
        "product_id": product,
        "content_hash": "v1",
        "finding": "image_mismatch",
        "event": name,
        "actor": actor,
        **fields,
    }


def product(status: str, product_id: str = "A", version: str = "v1") -> dict:
    content = {"name": f"Product {product_id}", "image_url": f"http://feed/{product_id}.jpg"}
    return {
        "partner_id": "P1",
        "product_id": product_id,
        "status": status,
        "content_hash": version,
        "content": json.dumps(content),
    }


def page(findings: list, events: list, products: list, **settings) -> list:
    def table(rows):
        return [{"json": {"id": n, **row}} for n, row in enumerate(rows, 1)] or [{"json": {}}]

    chosen = {
        "partner_id": "",
        "found_by": "",
        "partner_told": "",
        "correction": "",
        "product_now": "",
    }
    nodes = {
        "Settings": [{"json": {"now": NOW, "days": 7, "page": 1, **chosen, **settings}}],
        "Read findings": [{"json": f} for f in findings] or [{"json": {}}],
        "Read events": table(events),
        "Read products": table(products),
    }
    return [item["json"] for item in run_node("Rows", nodes, [])]


def rows(findings: list, events: list, products: list, **settings) -> list:
    return [row for row in page(findings, events, products, **settings) if "finding_id" in row]


def columns(row: dict) -> tuple:
    return (
        row["partner_told"],
        row["correction"],
        row["product_now"],
        row["finding_open"],
        row["action"],
    )


HELD = [event("10", "confirmed")]
SENT = [*HELD, event("11", "sent_to_partner", "partner-lists")]
WAIVED = [*SENT, event("12", "waived")]


@pytest.mark.parametrize(
    ("state", "events", "status", "expected"),
    [
        # Held by a reviewer and waiting for the morning list.
        ("confirmed", HELD, "held", ("no", "none", "held", False, "")),
        # With the partner: the reviewer may still publish the product.
        ("sent_to_partner", SENT, "held", ("yes", "waiting", "held", False, "waive")),
        # Published despite the finding the partner has.
        ("waived", WAIVED, "accepted", ("yes", "waiting", "published", True, "undo")),
        # That publishing undone: the holding stands again.
        (
            "sent_to_partner",
            [*WAIVED, event("13", "decision_undone")],
            "held",
            ("yes", "waiting", "held", False, "waive"),
        ),
        # A suspicion dropped from the queue: the partner never hears of it.
        (
            "dismissed",
            [event("10", "dismissed")],
            "accepted",
            ("no", "none", "published", True, "undo"),
        ),
        # The partner's new version no longer has the defect.
        ("resolved", SENT, "accepted", ("yes", "fixed", "published", False, "")),
        # Dropped, but another finding still holds the product.
        ("dismissed", [event("10", "dismissed")], "held", ("no", "none", "held", False, "")),
    ],
)
def test_columns_tell_where_the_finding_stands(state, events, status, expected):
    [row] = rows([finding(1, state)], events, [product(status)])
    assert columns(row) == expected


def test_row_names_the_product_the_finding_and_who_found_it():
    rule = finding(1, "dismissed", type="ean_invalid", source="rule", details="A1")
    events = [event("10", "dismissed", finding="ean_invalid")]
    [row] = rows([rule], events, [product("accepted")])
    assert (row["partner_id"], row["product_id"], row["finding_id"]) == ("P1", "A", "1")
    assert (row["type"], row["details"], row["found_by"]) == ("ean_invalid", "A1", "rule")
    assert row["decided_at"] == DAY + "10:00:00Z"
    assert (row["content"]["name"], row["image_url"]) == ("Product A", "http://feed/A.jpg")


@pytest.mark.parametrize(
    ("state", "events"),
    [
        # Nobody has decided the suspicion yet.
        ("needs_review", []),
        # Sent back to review: no decision stands.
        ("needs_review", [*HELD, event("11", "returned_to_review")]),
        # A rule's finding went to the partner without any reviewer.
        ("sent_to_partner", [event("11", "sent_to_partner", "partner-lists")]),
        # What a workflow did is not a reviewer's decision.
        ("confirmed", [event("10", "confirmed", "rules")]),
    ],
)
def test_finding_without_a_standing_decision_is_not_listed(state, events):
    assert rows([finding(1, state)], events, [product("held")]) == []


def chain(second_state: str, later: list) -> list:
    first = finding(1, "superseded", superseded_by="2")
    second = finding(2, second_state, version="v2")
    events = [*SENT, *(event(hour, name, actor, content_hash="v2") for hour, name, actor in later)]
    return rows([first, second], events, [product("held", version="v2")])


def test_failed_correction_waits_on_the_review_page_until_it_is_decided():
    assert chain("needs_review", []) == []


def test_defect_held_again_is_one_row_that_knows_the_partner_was_told():
    [row] = chain("confirmed", [("14", "confirmed", "ben")])
    assert (row["finding_id"], row["decided_at"]) == ("2", DAY + "14:00:00Z")
    assert columns(row) == ("yes", "waiting", "held", False, "")


def test_defect_sent_again_waits_for_the_partner_again():
    later = [("14", "confirmed", "ben"), ("15", "sent_to_partner", "partner-lists")]
    [row] = chain("sent_to_partner", later)
    assert columns(row) == ("yes", "waiting", "held", False, "waive")


def test_holding_again_is_not_offered_once_the_partner_sent_a_new_version():
    events = [event("10", "dismissed")]
    [row] = rows([finding(1, "dismissed")], events, [product("accepted", version="v2")])
    assert (row["product_now"], row["finding_open"], row["action"]) == ("published", False, "")


def test_only_decisions_of_the_days_shown_are_listed():
    old = [{**event("10", "dismissed"), "at": "2026-11-10T10:00:00Z"}]
    findings, products = [finding(1, "dismissed")], [product("accepted")]
    assert rows(findings, old, products) == []
    assert len(rows(findings, old, products, days=30)) == 1


def many(count: int) -> tuple[list, list, list]:
    ids = [f"A{n:02d}" for n in range(count)]
    findings = [finding(n, "dismissed", product=p) for n, p in enumerate(ids, 1)]
    events = [
        {**event("10", "dismissed", product=p), "at": f"{DAY}10:{n:02d}:00Z"}
        for n, p in enumerate(ids)
    ]
    return findings, events, [product("accepted", p) for p in ids]


def test_newest_decision_comes_first_twenty_to_a_page():
    first = rows(*many(25))
    assert [row["product_id"] for row in first[:2]] == ["A24", "A23"]
    assert (len(first), first[0]["list"]) == (20, {"total": 25, "page": 1, "pages": 2, "first": 1})
    second = rows(*many(25), page=2)
    assert (len(second), second[0]["list"]["first"]) == (5, 21)
    assert rows(*many(25), page=9)[0]["list"]["page"] == 2


@pytest.mark.parametrize(
    ("chosen", "left"),
    [
        ({"found_by": "rule"}, ["B"]),
        ({"partner_told": "yes"}, ["A"]),
        ({"correction": "waiting"}, ["A"]),
        ({"product_now": "published"}, ["B"]),
        ({"partner_id": "P1"}, ["B", "A"]),
        ({"partner_id": "P2"}, []),
        ({"found_by": "rule", "product_now": "held"}, []),
    ],
)
def test_each_column_can_be_chosen(chosen, left):
    findings = [
        finding(1, "sent_to_partner"),
        finding(2, "dismissed", product="B", source="rule"),
    ]
    events = [*SENT, event("12", "dismissed", product="B")]
    products = [product("held"), product("accepted", "B")]
    assert [row["product_id"] for row in rows(findings, events, products, **chosen)] == left


def test_nothing_to_list_still_gives_the_page_its_counts():
    assert page([], [], []) == [{"list": {"total": 0, "page": 1, "pages": 1, "first": 1}}]


def html(findings: list, events: list, products: list, images: bool = True, **settings) -> str:
    chosen = {
        "partner_id": "",
        "found_by": "",
        "partner_told": "",
        "correction": "",
        "product_now": "",
    }
    described = [
        {"json": {**row, "what_is_wrong": f"Wrong: {row['type']}"} if "type" in row else row}
        for row in page(findings, events, products, **settings)
    ]
    nodes = {
        "Settings": [{"json": {"now": NOW, "days": 7, "page": 1, **chosen, **settings}}],
        "Describe findings": described,
        "Read partners": [{"json": {"id": 1, "partner_id": "P1", "name": "Partner <One>"}}],
    }
    picture = {"image": {"mimeType": "image/jpeg", "data": "AA=="}}
    fetched = [{"json": {}, "binary": picture} if images else {"json": {}} for _ in described]
    return run_node("Build page", nodes, fetched)[0]["json"]["html"]


SHOWN = ([finding(1, "sent_to_partner")], SENT, [product("held")])


def test_row_shows_one_state_in_each_column():
    page_html = html(*SHOWN)
    assert '<td class="date">26 Nov<small>10:00</small></td>' in page_html
    assert "<b>Product A</b><small>A · P1</small>" in page_html
    assert '<p class="finding">Wrong: image_mismatch</p>' in page_html
    for chip in ('violet">Model', 'teal">Yes', 'sky">Waiting', 'indigo">Held'):
        assert f'<td class="c"><span class="chip {chip}</span></td>' in page_html
    assert '<img src="data:image/jpeg;base64,AA==" alt="">' in page_html


def test_held_product_can_be_published_and_published_one_held():
    waiting = html(*SHOWN)
    assert 'name="decision" value="waive"' in waiting
    assert '<button class="small pass">Publish as it is</button>' in waiting
    dropped = html([finding(1, "dismissed")], [event("10", "dismissed")], [product("accepted")])
    assert 'name="finding" value="1"' in dropped and 'name="decision" value="undo"' in dropped
    assert '<button class="small hold">Hold</button>' in dropped
    assert '<span class="chip amber">Published</span>' in dropped
    assert (
        '<span class="chip rose">No</span>' in dropped and '<span class="nil">–</span>' in dropped
    )


def test_fixed_finding_has_no_action_and_a_calm_published():
    fixed = html([finding(1, "resolved")], SENT, [product("accepted")])
    assert '<span class="chip green">Fixed</span>' in fixed
    assert '<span class="chip green">Published</span>' in fixed
    assert '<td class="c act-cell"></td>' in fixed


def test_decision_comes_back_to_the_list_as_it_was_shown():
    chosen = html(*SHOWN, days=30, product_now="held", partner_id="P1")
    assert 'name="back" value="/webhook/history?days=30&amp;partner=P1&amp;now=held"' in chosen
    assert 'name="back" value="/webhook/history"' in html(*SHOWN)


def test_filters_show_what_was_chosen_and_any_otherwise():
    chosen = html(*SHOWN, found_by="model", partner_id="P1", days=30)
    assert '<option value="" selected>Any</option>' in chosen
    assert '<option value="model" selected>Model</option>' in chosen
    assert 'name="partner" list="partners" value="P1"' in chosen
    assert '<input type="hidden" name="days" value="30">' in chosen
    assert '<option value="P1">Partner &lt;One&gt;</option>' in chosen
    assert (
        '<a class="on" href="/webhook/history?days=30&amp;partner=P1&amp;found=model">30 days</a>'
        in chosen
    )
    assert '<a href="/webhook/history?partner=P1&amp;found=model">7 days</a>' in chosen


def test_pages_turn_within_what_was_chosen():
    first = html(*many(25), product_now="published")
    assert "Findings 1–20 of 25" in first
    assert '<a href="/webhook/history?page=2&amp;now=published">Older →</a>' in first
    second = html(*many(25), product_now="published", page=2)
    assert "Findings 21–25 of 25" in second
    assert '<a href="/webhook/history?now=published">← Newer</a>' in second
    assert 'name="back" value="/webhook/history?page=2&amp;now=published"' in second


def test_page_escapes_what_the_tables_hold_and_shows_a_missing_image():
    risky = product("held")
    risky["content"] = json.dumps({"name": "<b>Hat</b>"})
    page_html = html([finding(1, "sent_to_partner")], SENT, [risky], images=False)
    assert "<b>&lt;b&gt;Hat&lt;/b&gt;</b>" in page_html
    assert '<div class="img"></div>' in page_html


def test_page_with_nothing_decided_says_so():
    empty = html([], [], [])
    assert "No finding was decided by a reviewer in these days." in empty
    assert "<table>" not in empty


def test_page_links_to_the_other_pages():
    page_html = html(*SHOWN)
    assert '<a href="/webhook/review">Product review</a>' in page_html
    assert '<a href="/webhook/kpi">The checks in numbers</a>' in page_html
