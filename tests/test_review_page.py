import base64
import json
import re
from datetime import UTC, datetime
from functools import partial

import pytest
from n8n_code import run_node

review = partial(run_node, "review-page")
describe = partial(run_node, "describe-findings")

JPEG = {"image": {"mimeType": "image/jpeg", "data": base64.b64encode(b"\xff\xd8jpeg").decode()}}
CONTENT = {
    "name": "Sun hat",
    "description": "Wide brim <b>hat</b>",
    "brand": "Brand",
    "category": "Apparel > Hats",
    "image_url": "http://feed-mock:8080/media/X-1.jpg",
}


def finding(product_id: str, type_: str, state: str, source: str = "model", **fields) -> dict:
    return {
        "id": fields.pop("id", abs(hash((product_id, type_))) % 1000),
        "partner_id": fields.pop("partner_id", "P1"),
        "product_id": product_id,
        "type": type_,
        "state": state,
        "source": source,
        "details": fields.pop("details", ""),
        "confidence": fields.pop("confidence", ""),
        **fields,
    }


def described(type_: str, details, source: str = "model") -> dict:
    text = details if source == "rule" else json.dumps(details)
    item = {"json": finding("X", type_, "confirmed", source, details=text)}
    return describe("Describe", {}, [item])[0]["json"]


@pytest.mark.parametrize(
    ("type_", "details", "source", "wrong", "todo"),
    [
        ("field_missing:description", "", "rule", "description is missing", "Add the description"),
        ("field_missing:image", "", "rule", "product image is missing", "Add the product image"),
        ("category_unknown", "A > Jeans", "rule", '"A > Jeans" is not in', "from the shop's tree"),
        ("ean_invalid", "A1,A2", "rule", "articles A1,A2", "13 digits"),
        ("price_invalid", "A1", "rule", "articles A1", "above 0"),
        ("image_unavailable", "text/html", "rule", "(text/html)", "JPEG or PNG"),
        (
            "category_suspicious",
            {
                "reason": "Shorts, and no sibling names them.",
                "product_kind": "shorts",
                "assigned_category": "Apparel > Snow Pants",
                "suggested_category": "Apparel > Shorts",
            },
            "model",
            'The category "Apparel > Snow Pants" is not a category for shorts.',
            "Move the product to Apparel > Shorts.",
        ),
        (
            "category_suspicious",
            {"reason": "Wrong.", "suggestion_status": "failed"},
            "model",
            "The assigned category does not fit the product.",
            "Choose a category",
        ),
        (
            "insufficient_data",
            {"reason": "Too short."},
            "model",
            "The text does not say clearly what the product is.",
            "more detail",
        ),
        (
            "image_mismatch",
            {"mismatch_type": "different_color", "reason": "Red, not blue."},
            "model",
            "The image shows the product in a different colour than the text describes.",
            "colour described",
        ),
        (
            "image_mismatch",
            {"mismatch_type": "different_product", "reason": "Bottles."},
            "model",
            "The image shows a different product than the text describes.",
            "Replace the image",
        ),
        (
            "model_unavailable",
            [{"task": "image_text_match"}],
            "model",
            "could not be run",
            "by hand",
        ),
    ],
)
def test_every_finding_type_is_described(type_, details, source, wrong, todo):
    item = described(type_, details, source)
    assert wrong in item["what_is_wrong"]
    # The model's own sentence is not part of what the partner reads.
    if isinstance(details, dict) and "reason" in details:
        assert details["reason"] not in item["what_is_wrong"] + item["what_to_do"]
    assert todo in item["what_to_do"]


def test_items_without_a_finding_pass_through():
    assert describe("Describe", {}, [{"json": {}}]) == [{"json": {}}]


def webhook(partner: str | None = None, **pages) -> list:
    return [{"json": {"query": {**({"partner": partner} if partner else {}), **pages}}}]


def test_open_findings_keep_states_to_show_and_the_partner():
    rows = [
        finding("A", "image_mismatch", "needs_review"),
        finding("B", "field_missing:description", "confirmed", "rule"),
        finding("C", "category_suspicious", "dismissed"),
        finding("D", "ean_invalid", "confirmed", "rule", partner_id="P2"),
        finding("E", "image_mismatch", "sent_to_partner"),
    ]
    nodes = {"Review page": webhook("P1"), "Read findings": [{"json": r} for r in rows]}
    assert [f["json"]["product_id"] for f in review("Open findings", nodes, [])] == ["A", "B", "E"]


def product(product_id: str, status: str = "held", partner_id: str = "P1") -> dict:
    content = {**CONTENT, "name": product_id}
    return {
        "json": {
            "partner_id": partner_id,
            "product_id": product_id,
            "status": status,
            "content": json.dumps(content),
        }
    }


def test_cards_group_findings_and_put_the_longest_waiting_first():
    items = [
        finding("A", "field_missing:description", "confirmed", "rule", created_at="2026-01-01"),
        finding("B", "image_mismatch", "needs_review", created_at="2026-01-03"),
        finding("B", "category_suspicious", "needs_review", created_at="2026-01-03"),
        finding("C", "image_mismatch", "needs_review", created_at="2026-01-02"),
    ]
    nodes = {"Review page": webhook(), "Read products": [product("A"), product("B"), product("C")]}
    cards = review("Cards", nodes, [{"json": f} for f in items])
    assert [c["json"]["product_id"] for c in cards] == ["C", "B", "A"]
    assert len(cards[1]["json"]["findings"]) == 2
    assert cards[0]["json"]["image_url"] == CONTENT["image_url"]
    assert cards[0]["json"]["content"]["name"] == "C"


def test_cards_keep_products_of_two_partners_apart():
    items = [
        finding("A", "image_mismatch", "needs_review"),
        finding("A", "image_mismatch", "needs_review", partner_id="P2"),
    ]
    nodes = {
        "Review page": webhook(),
        "Read products": [product("A"), product("A", partner_id="P2")],
    }
    cards = review("Cards", nodes, [{"json": f} for f in items])
    assert [(c["json"]["partner_id"], len(c["json"]["findings"])) for c in cards] == [
        ("P1", 1),
        ("P2", 1),
    ]


def test_cards_leave_out_products_no_longer_held():
    items = [
        finding("A", "image_mismatch", "confirmed"),
        finding("B", "image_mismatch", "confirmed"),
    ]
    nodes = {"Review page": webhook(), "Read products": [product("A", "accepted"), product("B")]}
    cards = review("Cards", nodes, [{"json": f} for f in items])
    assert [c["json"]["product_id"] for c in cards] == ["B"]


def test_cards_skip_the_empty_item():
    assert review("Cards", {"Review page": webhook(), "Read products": []}, [{"json": {}}]) == []


TREE = ["Apparel > Shorts", "Apparel > Shorts > Cargo Shorts", "Apparel > Outerwear > Snow Pants"]
PARTNERS = [{"partner_id": "P1", "email": "p1@example.com"}, {"partner_id": "P2", "email": ""}]


def page(cards, images=None, partner: str | None = None, rows=None, products=None, **pages) -> str:
    """The page for these products and their findings, laid out by the Cards node."""
    held = [c["json"] for c in cards if c["json"]]
    on_cards = [f for c in held for f in c["findings"]]
    findings = rows if rows is not None else on_cards
    rows_of_held = [
        {"json": {**c, "status": "held", "content": json.dumps(c["content"])}} for c in held
    ]
    laid_out = {"Review page": webhook(partner, **pages), "Read products": rows_of_held}
    cards = review("Cards", laid_out, [{"json": f} for f in on_cards])
    nodes = {
        "Review page": webhook(partner, **pages),
        "Read findings": [{"json": f} for f in findings],
        "Read categories": [{"json": {"path": p}} for p in TREE],
        "Read partners": [{"json": p} for p in PARTNERS],
        "Read published products": products or [],
        "Cards": cards,
    }
    return review("Build page", nodes, images or [{} for _ in cards])[0]["json"]["html"]


def card(
    product_id: str, *findings, partner_id: str = "P1", category: str = "Apparel > Hats"
) -> dict:
    content = {**CONTENT, "name": product_id, "category": category}
    return {
        "json": {
            "partner_id": partner_id,
            "product_id": product_id,
            "content": content,
            "findings": list(findings),
        }
    }


def with_text(f: dict) -> dict:
    return {**f, "what_is_wrong": "Wrong <script>alert(1)</script>", "what_to_do": "Fix it."}


def suspicion(product_id: str = "A", **fields) -> dict:
    return with_text(finding(product_id, "image_mismatch", "needs_review", **fields))


def test_page_escapes_partner_text():
    html = page([card("A", suspicion())])
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>hat</b>" not in html


def test_each_suspicion_has_one_form_with_both_decisions():
    to_send = with_text(finding("A", "field_missing:description", "confirmed", "rule"))
    html = page([card("A", suspicion(id=7), to_send)])
    assert html.count('<form class="decision"') == 1
    assert 'name="finding" value="7"' in html
    assert (
        '<button class="hold" name="decision" value="hold">Hold and tell partner</button>' in html
    )
    assert '<button class="pass" name="decision" value="publish">Publish as it is</button>' in html
    assert "reject" not in html.lower()


def test_decision_says_what_happens_to_the_product():
    alone = page([card("A", suspicion())])
    assert "Stays out of the shop until the partner fixes it." in alone
    assert "Nothing is sent to the partner." in alone
    second = with_text(finding("A", "field_missing:description", "confirmed", "rule"))
    assert "Still held by 1 other finding." in page([card("A", suspicion(), second)])
    assert "<b>Partner will be asked to</b> fix it." in alone


def category_finding(suggested: str | None = "Apparel > Shorts") -> dict:
    details = {"reason": "Shorts are not snow pants."}
    if suggested:
        details["suggested_category"] = suggested
    f = finding("A", "category_suspicious", "needs_review", id=9, details=json.dumps(details))
    return {**f, "what_is_wrong": "The category does not fit.", "what_to_do": "Move it."}


def test_category_suspicion_compares_paths_and_can_be_changed():
    html = page([card("A", category_finding(), category="Apparel > Outerwear > Snow Pants")])
    assert 'Apparel<i>›</i><span class="cut">Outerwear › Snow Pants</span>' in html
    assert 'Apparel<i>›</i><span class="add">Shorts</span>' in html
    assert '<input id="category-9" form="decide-9" name="category"' in html
    assert 'value="Apparel &gt; Shorts"' in html
    assert '<datalist id="tree"><option value="Apparel &gt; Shorts">' in html
    assert "move the product to the category above." in html
    assert "<b>Model's note</b> Shorts are not snow pants." in html


def test_category_suspicion_without_a_suggestion_has_an_empty_field():
    html = page([card("A", category_finding(suggested=None))])
    assert '<dl class="paths">' not in html
    assert 'name="category" class="path" list="tree" value=""' in html


def test_failed_check_can_only_be_published_or_left():
    failed = with_text(finding("A", "model_unavailable", "needs_review"))
    html = page([card("A", failed)])
    assert 'value="hold"' not in html
    assert 'value="publish">Publish as it is</button>' in html
    assert "Left here, it stays out of the shop." in html
    assert "Partner will be asked to" not in html


def test_image_is_inlined_or_marked_unavailable():
    cards = [card("A", suspicion()), card("B", suspicion("B"))]
    html = page(cards, [{"json": {}, "binary": JPEG}, {"json": {"error": "timeout"}}])
    assert html.count('src="data:image/jpeg;base64,') == 1
    assert "image unavailable" in html


FIGURE = r'<div class="figure[^"]*"><b>([^<]+)</b><span>([^<]+)</span>'


def test_figures_show_the_queue():
    sent = with_text(finding("B", "ean_invalid", "confirmed", "rule", partner_id="P2"))
    html = page([card("A", suspicion()), card("B", sent, partner_id="P2")])
    assert re.findall(FIGURE, html) == [
        ("1", "suspicion to decide"),
        ("–", "oldest one waiting"),
        ("1", "finding to send, to 1 partner"),
        ("0", "findings waiting for a partner's correction"),
    ]


def test_oldest_waiting_finding_gives_the_age():
    html = page([card("A", suspicion(created_at="2020-01-01T00:00:00Z"))])
    assert re.search(r"<b>\d+ d</b><span>oldest one waiting</span>", html)


def to_send_page() -> str:
    by_rule = with_text(finding("A", "ean_invalid", "confirmed", "rule", id=11))
    held = with_text(
        finding("B", "image_mismatch", "confirmed", id=12, decided_by="anna", partner_id="P2")
    )
    failed = with_text(finding("C", "model_unavailable", "confirmed", id=13, decided_by="anna"))
    return page([card("A", by_rule), card("B", held, partner_id="P2"), card("C", failed)])


def test_findings_to_send_are_listed_by_partner_with_the_address():
    html = to_send_page()
    assert re.findall(
        r'<div class="partner"><header><div><h3>([^<]+)</h3><p>([^<]+)</p>', html
    ) == [
        ("P1", "1 finding · p1@example.com"),
        ("P2", "1 finding · no address on file, the list cannot be sent"),
    ]
    assert '<span class="src">rule</span>' in html
    assert '<span class="src">held by anna</span>' in html
    assert "Nothing to decide." in html


def test_findings_to_send_show_the_product_image():
    by_rule = with_text(finding("A", "ean_invalid", "confirmed", "rule", id=11))
    html = page([card("A", by_rule)], [{"json": {}, "binary": JPEG}])
    assert '<div class="row pic"><img class="thumb" src="data:image/jpeg;base64,' in html


def sent(product_id: str, at: str, **fields) -> dict:
    return with_text(
        finding(product_id, "image_mismatch", "sent_to_partner", updated_at=at, **fields)
    )


def test_findings_with_the_partner_are_listed_longest_waiting_first():
    cards = [
        card("A", sent("A", "2020-01-03T00:00:00Z", id=21)),
        card("B", sent("B", "2020-01-01T00:00:00Z", id=22, partner_id="P2"), partner_id="P2"),
        card("C", sent("C", "2020-01-02T00:00:00Z", id=23)),
    ]
    html = page(cards, [{"json": {}, "binary": JPEG}, {}, {}])
    zone = html.split("Waiting for the partner's correction</h2>")[1].split("<section>")[0]
    assert re.findall(r"<h3>([^<]+)</h3><p>(\d) findings?", zone) == [("P2", "1"), ("P1", "2")]
    assert re.findall(r'<div class="name">([^<]+)<small>', zone) == ["B", "C", "A"]
    assert zone.count('<img class="thumb" src="data:image/jpeg;base64,') == 1
    assert zone.count('<div class="thumb"></div>') == 2
    assert re.search(r"Sent \d+ d ago", zone)
    assert zone.count('name="decision" value="waive"') == 3
    assert '<input type="hidden" name="finding" value="22">' in zone
    assert "Nothing to decide." in html
    assert "Nothing waits to be sent." in html


def test_figure_counts_findings_with_partners_and_the_oldest_sending():
    html = page([card("A", sent("A", "2020-01-03T00:00:00Z"))])
    assert re.search(
        r"<b>1</b><span>finding waiting for a partner's correction, oldest sent \d+ d ago</span>",
        html,
    )


def test_a_list_can_be_sent_now_only_to_a_partner_with_an_address():
    html = to_send_page()
    assert html.count('name="decision" value="send"') == 1
    assert '<input type="hidden" name="partner" value="P1">' in html


def test_a_finding_to_send_can_be_dropped_and_a_held_suspicion_sent_back():
    html = to_send_page()
    assert html.count('name="decision" value="drop"') == 2
    assert html.count('name="decision" value="review"') == 1
    back_to_review = '<input type="hidden" name="finding" value="12">' + (
        '<input type="hidden" name="decision" value="review">'
    )
    assert back_to_review in html


def test_a_failed_check_is_never_listed_for_the_partner():
    html = to_send_page()
    assert 'name="finding" value="13"' not in html
    assert ("2", "findings to send, to 2 partners") in re.findall(FIGURE, html)


def test_partner_search_lists_partners_with_open_work():
    rows = [
        finding("A", "image_mismatch", "needs_review"),
        finding("B", "ean_invalid", "confirmed", "rule", partner_id="P2"),
        finding("C", "ean_invalid", "dismissed", "rule", partner_id="P3"),
    ]
    html = page([card("A", suspicion())], partner="P1", rows=rows)
    assert '<option value="P1">1 to decide · 0 to send</option>' in html
    assert '<option value="P2">0 to decide · 1 to send</option>' in html
    assert 'value="P3"' not in html
    assert 'name="partner" class="path" list="partners" value="P1"' in html
    assert 'name="back" value="/webhook/review?partner=P1"' in html


def test_empty_page_says_nothing_to_decide_or_send():
    html = page([{"json": {}}])
    assert "Nothing to decide." in html
    assert "Nothing waits to be sent." in html
    assert "Nothing waits for a partner." in html


def test_description_is_folded_and_escaped():
    html = page([card("A", suspicion())])
    assert "<details><summary>Product description</summary>" in html
    assert "Wide brim &lt;b&gt;hat&lt;/b&gt;" in html


def test_confidence_always_has_two_decimals():
    html = page([card("A", suspicion(confidence="1"), suspicion(id=2, confidence="0.9"))])
    assert "Model, confidence 1.00" in html
    assert "Model, confidence 0.90" in html


def published_page(partner: str | None = None) -> str:
    today = datetime.now(UTC).strftime("%Y-%m-%dT09:42:00.000Z")
    rows = [
        finding("A", "image_mismatch", "dismissed", id=21, decided_by="anna", decided_at=today),
        finding(
            "B", "ean_invalid", "dismissed", "rule", id=22, decided_by="anna", decided_at=today
        ),
        finding(
            "C",
            "image_mismatch",
            "dismissed",
            id=23,
            decided_by="anna",
            decided_at="2020-01-01T10:00:00Z",
        ),
        finding("D", "image_mismatch", "dismissed", id=24, decided_by="anna", decided_at=today),
        finding("E", "image_mismatch", "dismissed", id=25, decided_at=today),
        finding(
            "F",
            "ean_invalid",
            "dismissed",
            "rule",
            id=26,
            decided_by="anna",
            decided_at=today,
            partner_id="P2",
        ),
    ]
    products = [product(p, "accepted") for p in "ABCE"] + [product("D", "held")]
    products.append(product("F", "accepted", partner_id="P2"))
    return page([{"json": {}}], partner=partner, rows=rows, products=products)


def test_products_published_by_decision_today_can_be_undone():
    html = published_page()
    undo = re.findall(
        r'name="finding" value="(\d+)"><input type="hidden" name="decision" value="undo"', html
    )
    assert sorted(undo) == ["21", "22", "26"]
    assert "09:42 · anna" in html
    assert "<b>A</b> (A) · dropped suspicion: image doesn&#39;t match the text" in html
    assert "<b>B</b> (B) · dropped finding: invalid EAN" in html


def test_published_products_follow_the_partner_filter():
    html = published_page(partner="P2")
    assert 'name="finding" value="26"' in html
    assert 'name="finding" value="21"' not in html


def test_nothing_published_today_is_said_plainly():
    assert "No product was published by a decision today." in page([{"json": {}}])


def test_models_reason_is_shown_as_a_note_to_the_reviewer():
    details = json.dumps({"reason": "Shows bottles <b>not</b> a hat."})
    html = page([card("A", suspicion(details=details))])
    assert "<b>Model's note</b> Shows bottles &lt;b&gt;not&lt;/b&gt; a hat." in html
    assert "Model's note" not in page([card("A", suspicion())])


def test_a_product_published_without_the_correction_is_listed_and_can_be_undone():
    today = datetime.now(UTC).strftime("%Y-%m-%dT09:42:00.000Z")
    rows = [finding("A", "image_mismatch", "waived", id=31, decided_by="anna", decided_at=today)]
    html = page([{"json": {}}], rows=rows, products=[product("A", "accepted")])
    assert "published without the correction: image doesn&#39;t match the text" in html
    assert '<input type="hidden" name="finding" value="31">' in html
    assert 'name="decision" value="undo"' in html


def queue_of(count: int) -> list:
    return [
        card(f"A{n:02}", suspicion(f"A{n:02}", id=100 + n, created_at=f"2020-01-01T00:{n:02}:00Z"))
        for n in range(count)
    ]


def shown_products(html: str) -> list:
    return re.findall(r"<h3>(A\d\d)</h3>", html)


def test_a_long_queue_is_shown_a_page_at_a_time():
    html = page(queue_of(45))
    assert shown_products(html) == [f"A{n:02}" for n in range(20)]
    assert '<span>1–20 of 45</span><a href="/webhook/review?decide=2">Next →</a>' in html
    assert "Previous" not in html
    assert "<b>45</b><span>suspicions to decide</span>" in html


def test_the_last_page_of_a_queue_has_the_rest_and_a_way_back():
    html = page(queue_of(45), decide="3")
    assert shown_products(html) == [f"A{n:02}" for n in range(40, 45)]
    assert '<a href="/webhook/review?decide=2">← Previous</a><span>41–45 of 45</span>' in html
    assert "Next" not in html


def test_a_page_past_the_end_shows_the_last_one():
    assert shown_products(page(queue_of(45), decide="99")) == [f"A{n:02}" for n in range(40, 45)]


def test_a_decision_comes_back_to_the_page_it_was_made_on():
    html = page(queue_of(45), partner="P1", decide="2")
    assert 'name="back" value="/webhook/review?partner=P1&amp;decide=2"' in html


def test_only_shown_products_have_their_image_fetched():
    held = [product(f"A{n:02}") for n in range(45)]
    items = [c["json"]["findings"][0] for c in queue_of(45)]
    nodes = {"Review page": webhook(decide="2"), "Read products": held}
    cards = review("Cards", nodes, [{"json": f} for f in items])
    assert [bool(c["json"]["image_url"]) for c in cards] == [False] * 20 + [True] * 20 + [False] * 5


def test_zones_turn_their_pages_apart():
    waiting = [
        card(f"B{n:02}", sent(f"B{n:02}", f"2020-01-01T00:{n:02}:00Z", id=200 + n))
        for n in range(25)
    ]
    html = page(queue_of(45) + waiting, decide="2", waiting="2")
    zone = html.split("Waiting for the partner's correction</h2>")[1].split("<section>")[0]
    assert re.findall(r'<div class="name">(B\d\d)<small>', zone) == [f"B{n}" for n in range(20, 25)]
    assert "<p>25 findings · oldest sent" in zone
    assert '<a href="/webhook/review?decide=2">← Previous</a><span>21–25 of 25</span>' in zone
    assert shown_products(html) == [f"A{n:02}" for n in range(20, 40)]
    assert '<a href="/webhook/review?decide=3&amp;waiting=2">Next →</a>' in html


def test_findings_to_send_are_paged_with_the_partners_whole_count():
    to_send = [
        card(f"C{n:02}", with_text(finding(f"C{n:02}", "ean_invalid", "confirmed", "rule", id=n)))
        for n in range(1, 31)
    ]
    html = page(to_send, send="2")
    zone = html.split("To send</h2>")[1].split("<section>")[0]
    assert zone.count('<div class="row pic">') == 10
    assert "<p>30 findings · p1@example.com</p>" in zone
    assert "<span>21–30 of 30</span>" in zone


def test_page_links_to_the_numbers():
    assert '<a href="/webhook/kpi">The checks in numbers</a>' in page([{"json": {}}])
