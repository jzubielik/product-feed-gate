import json
from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "history-page")

NOW = "2026-11-27T12:00:00.000Z"
DAY = "2026-11-26T"
OLD = "2026-11-10T10:00:00Z"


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
        "created_at": DAY + "08:00:00Z",
        "decided_by": "anna" if state in ("confirmed", "dismissed", "sent_to_partner") else "",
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


def product(product_id: str = "A", version: str = "v1") -> dict:
    content = {"name": f"Product {product_id}", "image_url": f"http://feed/{product_id}.jpg"}
    return {
        "partner_id": "P1",
        "product_id": product_id,
        "content_hash": version,
        "content": json.dumps(content),
    }


CHOSEN = {"partner_id": "", "found_by": "", "status": ""}


def page(findings: list, events: list, products: list, **settings) -> list:
    def table(rows):
        return [{"json": {"id": n, **row}} for n, row in enumerate(rows, 1)] or [{"json": {}}]

    nodes = {
        "Settings": [{"json": {"now": NOW, "days": 7, "page": 1, **CHOSEN, **settings}}],
        "Read findings": [{"json": f} for f in findings] or [{"json": {}}],
        "Read events": table(events),
        "Read products": table(products),
    }
    return [item["json"] for item in run_node("Rows", nodes, [])]


def rows(findings: list, events: list, products: list | None = None, **settings) -> list:
    listed = page(findings, events, [product()] if products is None else products, **settings)
    return [row for row in listed if "finding_id" in row]


CONFIRMED = [event("10", "confirmed")]
SENT = [*CONFIRMED, event("11", "sent_to_partner", "partner-lists")]
RULE = {"type": "ean_invalid", "source": "rule", "details": "A1", "decided_by": ""}
RULE_SENT = [event("11", "sent_to_partner", "partner-lists", finding="ean_invalid")]


@pytest.mark.parametrize(
    ("state", "events", "status", "action"),
    [
        # A reviewer's confirmation waits for the list: it can still be taken back.
        ("confirmed", CONFIRMED, "confirmed", "cancel"),
        # The partner has it: nothing is left to do here.
        ("sent_to_partner", SENT, "sent", ""),
        ("resolved", SENT, "fixed", ""),
        # A dismissal can be taken back while the product is the version it was about.
        ("dismissed", [event("10", "dismissed")], "dismissed", "cancel"),
    ],
)
def test_status_is_the_state_of_the_finding(state, events, status, action):
    [row] = rows([finding(1, state)], events)
    assert (row["status"], row["action"], row["found_by"]) == (status, action, "model")


@pytest.mark.parametrize(
    ("state", "events", "status"),
    [
        ("confirmed", [], "confirmed"),
        ("sent_to_partner", RULE_SENT, "sent"),
        ("resolved", RULE_SENT, "fixed"),
    ],
)
def test_rule_finding_is_listed_without_a_reviewer_and_cannot_be_cancelled(state, events, status):
    [row] = rows([finding(1, state, **RULE)], events)
    assert (row["found_by"], row["status"], row["action"]) == ("rule", status, "")


@pytest.mark.parametrize("type_", ["model_unavailable", "model_invalid_response"])
def test_check_that_did_not_run_has_no_finder(type_):
    events = [event("10", "dismissed", finding=type_)]
    [row] = rows([finding(1, "dismissed", type=type_)], events)
    assert (row["found_by"], row["status"], row["action"]) == (
        "check_failed",
        "dismissed",
        "cancel",
    )


def test_row_names_the_product_the_finding_and_when_it_was_last_touched():
    [row] = rows([finding(1, "sent_to_partner", **RULE)], RULE_SENT)
    assert (row["partner_id"], row["product_id"], row["finding_id"]) == ("P1", "A", "1")
    assert (row["type"], row["details"], row["source"]) == ("ean_invalid", "A1", "rule")
    # No reviewer decided it, so the sending is the last thing done about it.
    assert row["decided_at"] == DAY + "11:00:00Z"
    assert (row["content"]["name"], row["image_url"]) == ("Product A", "http://feed/A.jpg")
    [queued] = rows([finding(1, "confirmed", **RULE)], [])
    assert queued["decided_at"] == DAY + "08:00:00Z"
    [decided] = rows([finding(1, "sent_to_partner")], SENT)
    assert decided["decided_at"] == DAY + "10:00:00Z"


@pytest.mark.parametrize(
    ("state", "events"),
    [
        # Nobody has decided the suspicion yet.
        ("needs_review", []),
        # The verdict was cancelled: the suspicion is back in the queue.
        ("needs_review", [*CONFIRMED, event("11", "returned_to_review")]),
        # The partner's new version closed it before anyone decided or sent it.
        ("resolved", []),
        ("superseded", []),
    ],
)
def test_finding_nothing_was_done_about_is_not_listed(state, events):
    assert rows([finding(1, state)], events) == []


def chain(second_state: str, later: list) -> list:
    first = finding(1, "superseded", superseded_by="2")
    second = finding(2, second_state, version="v2")
    events = [*SENT, *(event(hour, name, actor, content_hash="v2") for hour, name, actor in later)]
    return rows([first, second], events, [product(version="v2")])


def test_failed_correction_waits_on_the_review_page_until_it_is_decided():
    assert chain("needs_review", []) == []


def test_defect_through_the_products_versions_is_one_row_of_the_last_finding():
    [confirmed] = chain("confirmed", [("14", "confirmed", "ben")])
    assert (confirmed["finding_id"], confirmed["decided_at"]) == ("2", DAY + "14:00:00Z")
    assert (confirmed["status"], confirmed["action"]) == ("confirmed", "cancel")
    later = [("14", "confirmed", "ben"), ("15", "sent_to_partner", "partner-lists")]
    [sent] = chain("sent_to_partner", later)
    assert (sent["status"], sent["action"]) == ("sent", "")
    [dismissed] = chain("dismissed", [("14", "dismissed", "ben")])
    assert (dismissed["status"], dismissed["action"]) == ("dismissed", "cancel")


def test_dismissal_of_a_version_the_partner_replaced_cannot_be_cancelled():
    events = [event("10", "dismissed")]
    [row] = rows([finding(1, "dismissed")], events, [product(version="v2")])
    assert (row["status"], row["action"]) == ("dismissed", "")


@pytest.mark.parametrize(
    ("state", "events"),
    [("resolved", SENT), ("dismissed", [event("10", "dismissed")])],
)
def test_what_is_settled_leaves_the_list_with_the_days_shown(state, events):
    old = [{**e, "at": OLD} for e in events]
    assert rows([finding(1, state)], old) == []
    assert len(rows([finding(1, state)], old, days=30)) == 1


@pytest.mark.parametrize(("state", "events"), [("confirmed", CONFIRMED), ("sent_to_partner", SENT)])
def test_what_still_waits_for_the_partner_stays_listed_however_old(state, events):
    old = [{**e, "at": OLD} for e in events]
    assert len(rows([finding(1, state, created_at=OLD)], old)) == 1


def many(count: int) -> tuple[list, list, list]:
    ids = [f"A{n:02d}" for n in range(count)]
    findings = [finding(n, "dismissed", product=p) for n, p in enumerate(ids, 1)]
    events = [
        {**event("10", "dismissed", product=p), "at": f"{DAY}10:{n:02d}:00Z"}
        for n, p in enumerate(ids)
    ]
    return findings, events, [product(p) for p in ids]


def test_newest_comes_first_twenty_to_a_page():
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
        ({"found_by": "model"}, ["A"]),
        ({"status": "sent"}, ["A"]),
        ({"status": "confirmed"}, ["B"]),
        ({"partner_id": "P1"}, ["A", "B"]),
        ({"partner_id": "P2"}, []),
        ({"found_by": "rule", "status": "sent"}, []),
    ],
)
def test_each_column_can_be_chosen(chosen, left):
    findings = [finding(1, "sent_to_partner"), finding(2, "confirmed", product="B", **RULE)]
    products = [product(), product("B")]
    assert [row["product_id"] for row in rows(findings, SENT, products, **chosen)] == left


def test_nothing_to_list_still_gives_the_page_its_counts():
    assert page([], [], []) == [{"list": {"total": 0, "page": 1, "pages": 1, "first": 1}}]


def html(
    findings: list, events: list, products: list | None = None, images=True, **settings
) -> str:
    listed = page(findings, events, [product()] if products is None else products, **settings)
    described = [
        {"json": {**row, "what_is_wrong": f"Wrong: {row['type']}"} if "type" in row else row}
        for row in listed
    ]
    nodes = {
        "Settings": [{"json": {"now": NOW, "days": 7, "page": 1, **CHOSEN, **settings}}],
        "Describe findings": described,
        "Read partners": [{"json": {"id": 1, "partner_id": "P1", "name": "Partner <One>"}}],
    }
    picture = {"image": {"mimeType": "image/jpeg", "data": "AA=="}}
    fetched = [{"json": {}, "binary": picture} if images else {"json": {}} for _ in described]
    return run_node("Build page", nodes, fetched)[0]["json"]["html"]


SHOWN = ([finding(1, "sent_to_partner")], SENT)


def with_language(code: str) -> dict:
    row = product()
    row["content"] = json.dumps({**json.loads(row["content"]), "language": code})
    return row


def test_row_shows_the_language_the_feed_gives():
    page_html = html(*SHOWN, products=[with_language("en")])
    badge = '<span class="lang" title="Language of the description, as the feed says">EN</span>'
    assert f"<small>A · P1 · {badge}</small>" in page_html


def test_row_of_a_description_in_another_language_says_both():
    wrong = finding(
        1, "sent_to_partner", type="language_mismatch", details='{"declared":"it","detected":"de"}'
    )
    sent = [{**e, "finding": "language_mismatch"} for e in SENT]
    page_html = html([wrong], sent, products=[with_language("it")])
    wrong_badge = '<span class="lang wrong" title="The feed and the description are in different'
    assert wrong_badge in page_html
    assert ">Feed says IT, text is DE</span></small>" in page_html


def test_row_of_a_product_saved_without_a_language_has_no_badge():
    assert "<small>A · P1</small>" in html(*SHOWN)


TO_CANCEL = ([finding(1, "dismissed")], [event("10", "dismissed")])


def test_row_shows_who_found_it_and_one_status():
    page_html = html(*SHOWN)
    assert '<td class="date">26 Nov<small>10:00</small></td>' in page_html
    assert "<b>Product A</b><small>A · P1</small>" in page_html
    assert '<p class="finding">Wrong: image_mismatch</p>' in page_html
    assert '<td class="c"><span class="chip violet">Model</span></td>' in page_html
    assert '<td class="c"><span class="chip sky">Sent</span></td>' in page_html
    assert '<td class="c act-cell"></td>' in page_html
    assert '<img src="data:image/jpeg;base64,AA==" alt="">' in page_html
    headers = "<th>Date</th><th>Product</th>" + "".join(
        f'<th class="c">{name}</th>' for name in ("Found by", "Status", "Action")
    )
    assert headers in page_html


@pytest.mark.parametrize(
    ("state", "events", "chip"),
    [
        ("confirmed", CONFIRMED, 'amber">Confirmed'),
        ("sent_to_partner", SENT, 'sky">Sent'),
        ("resolved", SENT, 'green">Fixed'),
        ("dismissed", [event("10", "dismissed")], 'rose">Dismissed'),
    ],
)
def test_every_status_has_its_own_colour(state, events, chip):
    assert f'<span class="chip {chip}</span>' in html([finding(1, state)], events)


def test_rule_has_its_own_colour_too():
    assert '<span class="chip slate">Rule</span>' in html([finding(1, "confirmed", **RULE)], [])


def test_failed_check_is_marked_as_such():
    failed = finding(1, "dismissed", type="model_unavailable")
    events = [event("10", "dismissed", finding="model_unavailable")]
    assert '<span class="chip alert">Check failed</span>' in html([failed], events)


def test_verdict_of_a_reviewer_can_be_cancelled_from_the_row():
    page_html = html(*TO_CANCEL)
    assert 'name="finding" value="1"' in page_html
    assert 'name="decision" value="cancel"' in page_html
    assert '<button class="small">Cancel</button>' in page_html
    assert "Cancel</button>" in html([finding(1, "confirmed")], CONFIRMED)


def test_page_offers_no_way_to_publish_or_hold_a_product():
    page_html = html(*TO_CANCEL) + html(*SHOWN)
    for gone in ("Publish", "Hold", "Partner told", "Correction", "Product now", "Not asked"):
        assert gone not in page_html


def test_decision_comes_back_to_the_list_as_it_was_shown():
    chosen = html(*TO_CANCEL, days=30, status="dismissed", partner_id="P1")
    assert (
        'name="back" value="/webhook/history?days=30&amp;partner=P1&amp;status=dismissed"' in chosen
    )
    assert 'name="back" value="/webhook/history"' in html(*TO_CANCEL)


def test_filters_show_what_was_chosen_and_any_otherwise():
    chosen = html(*SHOWN, found_by="model", partner_id="P1", days=30)
    assert '<option value="" selected>Any</option>' in chosen
    assert '<option value="model" selected>Model</option>' in chosen
    assert 'name="partner" list="partners" value="P1"' in chosen
    assert '<input type="hidden" name="days" value="30">' in chosen
    assert '<option value="P1">Partner &lt;One&gt;</option>' in chosen
    for status in ("Confirmed", "Sent", "Fixed", "Dismissed"):
        assert f'<option value="{status.lower()}">{status}</option>' in chosen
    assert (
        '<a class="on" href="/webhook/history?days=30&amp;partner=P1&amp;found=model">30 days</a>'
        in chosen
    )
    assert '<a href="/webhook/history?partner=P1&amp;found=model">7 days</a>' in chosen


def test_pages_turn_within_what_was_chosen():
    first = html(*many(25), status="dismissed")
    assert "Findings 1–20 of 25" in first
    assert '<a href="/webhook/history?page=2&amp;status=dismissed">Older →</a>' in first
    second = html(*many(25), status="dismissed", page=2)
    assert "Findings 21–25 of 25" in second
    assert '<a href="/webhook/history?status=dismissed">← Newer</a>' in second
    assert 'name="back" value="/webhook/history?page=2&amp;status=dismissed"' in second


def test_page_escapes_what_the_tables_hold_and_shows_a_missing_image():
    risky = product()
    risky["content"] = json.dumps({"name": "<b>Hat</b>"})
    page_html = html(*SHOWN, [risky], images=False)
    assert "<b>&lt;b&gt;Hat&lt;/b&gt;</b>" in page_html
    assert '<div class="img"></div>' in page_html


def test_page_with_nothing_to_list_says_so():
    empty = html([], [], [])
    assert "Nothing was decided or sent in these days, and nothing waits." in empty
    assert "<table>" not in empty


def test_page_links_to_the_other_pages():
    page_html = html(*SHOWN)
    assert '<a href="/webhook/review">Product review</a>' in page_html
    assert '<a href="/webhook/kpi">The checks in numbers</a>' in page_html
