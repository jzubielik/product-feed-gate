import base64
import json
import re
import zlib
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
        # Rows of a data table are numbered from 1, the same in every run of the tests.
        "id": fields.pop("id", zlib.crc32(f"{product_id}/{type_}".encode()) % 1000 + 1),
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
            "Replace the image, or correct the text so that both show the same product.",
        ),
        (
            "text_contradiction",
            {"reason": "A rabbit and a turtle."},
            "model",
            "A part of the description is about a different product than the name.",
            "Correct the description so that all of it is about this product.",
        ),
        (
            "language_mismatch",
            {"declared": "de", "detected": "it"},
            "model",
            "The feed says the description is in German, but it is written in Italian.",
            "Send the description in German, or correct the language in the feed.",
        ),
        (
            "language_mismatch",
            {"declared": "de", "detected": "sv"},
            "model",
            "but it is written in sv.",
            "in German",
        ),
        (
            "safety_info_missing",
            "manufacturer_contact",
            "rule",
            "The offer does not name the manufacturer's e-mail address or website.",
            "Add the product safety information (GPSR): the manufacturer, and for a manufacturer"
            " outside the EU, the person responsible in the EU.",
        ),
        (
            "safety_info_missing",
            "manufacturer_name,responsible_name,responsible_contact",
            "rule",
            "The offer does not name the manufacturer's name, the name of the person responsible"
            " in the EU and the e-mail address or website of the person responsible in the EU.",
            "(GPSR)",
        ),
        (
            "safety_info_missing",
            "responsible_country",
            "rule",
            "The offer does not name a person responsible in the EU (the one named is outside"
            " the EU).",
            "(GPSR)",
        ),
        (
            "safety_info_doubtful",
            {"fields": [{"field": "manufacturer_name", "value": "siehe Verpackung"}]},
            "model",
            'The manufacturer\'s name "siehe Verpackung" is not a name.',
            "Enter the real name and full postal address.",
        ),
        (
            "safety_info_doubtful",
            {
                "fields": [
                    {"field": "manufacturer_address", "value": "10115 Berlin"},
                    {"field": "responsible_name", "value": "n/a"},
                ]
            },
            "model",
            'The manufacturer\'s postal address "10115 Berlin" is incomplete. The name of the'
            ' person responsible in the EU "n/a" is not a name.',
            "Enter the real name",
        ),
        (
            "model_unavailable",
            [{"task": "image_text_match"}],
            "model",
            "could not be run",
            "manually",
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


def product(product_id: str, partner_id: str = "P1") -> dict:
    content = {**CONTENT, "name": product_id}
    return {
        "json": {
            "partner_id": partner_id,
            "product_id": product_id,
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


def test_cards_are_the_products_with_an_open_finding():
    items = [
        finding("A", "image_mismatch", "confirmed"),
        finding("B", "image_mismatch", "confirmed"),
    ]
    # No product row: the finding belongs to nothing the page can show.
    nodes = {"Review page": webhook(), "Read products": [product("B")]}
    cards = review("Cards", nodes, [{"json": f} for f in items])
    assert [c["json"]["product_id"] for c in cards] == ["B"]


def test_cards_skip_the_empty_item():
    assert review("Cards", {"Review page": webhook(), "Read products": []}, [{"json": {}}]) == []


TREE = ["Apparel > Shorts", "Apparel > Shorts > Cargo Shorts", "Apparel > Outerwear > Snow Pants"]
PARTNERS = [{"partner_id": "P1", "email": "p1@example.com"}, {"partner_id": "P2", "email": ""}]


def page(cards, images=None, partner: str | None = None, rows=None, **pages) -> str:
    """The page for these products and their findings, laid out by the Cards node."""
    held = [c["json"] for c in cards if c["json"]]
    on_cards = [f for c in held for f in c["findings"]]
    findings = rows if rows is not None else on_cards
    rows_of_held = [{"json": {**c, "content": json.dumps(c["content"])}} for c in held]
    laid_out = {"Review page": webhook(partner, **pages), "Read products": rows_of_held}
    cards = review("Cards", laid_out, [{"json": f} for f in on_cards])
    nodes = {
        "Review page": webhook(partner, **pages),
        "Read findings": [{"json": f} for f in findings],
        "Read categories": [{"json": {"path": p}} for p in TREE],
        "Read partners": [{"json": p} for p in PARTNERS],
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


def test_each_suspicion_has_one_form_with_both_verdicts():
    to_send = with_text(finding("A", "field_missing:description", "confirmed", "rule"))
    html = page([card("A", suspicion(id=7), to_send)])
    assert html.count('<form class="decision"') == 1
    assert 'name="finding" value="7"' in html
    assert '<button class="confirm" name="decision" value="confirm">Confirm</button>' in html
    assert '<button class="dismiss" name="decision" value="dismiss">Dismiss</button>' in html
    for gone in ("Publish", "Hold and tell", "reject"):
        assert gone not in html


def test_verdict_says_what_happens_to_the_product():
    alone = page([card("A", suspicion())])
    assert "The partner is told; the product stays out of the shop until it is corrected." in alone
    assert "The model was wrong. Nothing is sent to the partner." in alone
    second = with_text(finding("A", "field_missing:description", "confirmed", "rule"))
    both = page([card("A", suspicion(), second)])
    assert "The model was wrong. Still held by 1 other finding." in both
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


def test_failed_check_can_only_be_dismissed_or_left():
    failed = with_text(finding("A", "model_unavailable", "needs_review"))
    html = page([card("A", failed)])
    assert 'value="confirm"' not in html
    assert 'value="dismiss">Dismiss</button>' in html
    assert "Left here, it stays out of the shop." in html
    assert "Partner will be asked to" not in html


def test_a_finding_to_decide_names_no_finder():
    html = page([card("A", suspicion(confidence="0.9"))])
    assert "chip violet" not in html
    assert "confidence" not in html


def test_failed_check_is_told_as_a_warning():
    failed = with_text(finding("A", "model_unavailable", "needs_review"))
    assert '<p class="why warning">' in page([card("A", failed)])
    assert '<p class="why">' in page([card("A", suspicion())])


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
        ("1", "finding to decide"),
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
    assert "<span></span><span>Product</span><span>Found by</span><span>Action</span>" in html
    assert '<span class="by"><span class="chip slate">Rule</span></span>' in html
    assert '<span class="by"><span class="chip violet">Model</span></span>' in html
    assert "Nothing to decide." in html


def test_finding_to_send_is_described_under_the_products_name():
    html = to_send_page()
    row = (
        '<div class="name">A<small>A</small>'
        '<p class="finding"><b>Wrong &lt;script&gt;alert(1)&lt;/script&gt;</b> Fix it.</p></div>'
    )
    assert row in html


def test_findings_to_send_show_the_product_image():
    by_rule = with_text(finding("A", "ean_invalid", "confirmed", "rule", id=11))
    html = page([card("A", by_rule)], [{"json": {}, "binary": JPEG}])
    assert '<div class="row pic"><img class="thumb" src="data:image/jpeg;base64,' in html


def sent(product_id: str, at: str, **fields) -> dict:
    return with_text(
        finding(product_id, "image_mismatch", "sent_to_partner", updated_at=at, **fields)
    )


def test_findings_with_the_partner_are_counted_here_and_listed_on_the_other_page():
    cards = [
        card("A", sent("A", "2020-01-03T00:00:00Z", id=21)),
        card("B", sent("B", "2020-01-01T00:00:00Z", id=22, partner_id="P2"), partner_id="P2"),
    ]
    html = page(cards)
    assert "<b>2</b><span>findings waiting for a partner's correction" in html
    assert "Waiting for the partner's correction</h2>" not in html
    assert 'name="decision" value="waive"' not in html
    assert '<a href="/webhook/history">Findings reviewers decided</a>' in html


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


def test_only_a_reviewers_confirmation_can_be_cancelled_before_the_list_goes_out():
    html = to_send_page()
    assert html.count('name="decision" value="cancel"') == 1
    cancelled = '<input type="hidden" name="finding" value="12">' + (
        '<input type="hidden" name="decision" value="cancel">'
    )
    assert cancelled in html
    assert '<button class="small">Cancel</button>' in html
    # The rule's finding goes to the partner whatever the reviewer thinks of it.
    assert '<span class="chip slate">Rule</span></span><span class="acts"></span>' in html
    for gone in ("Don't send", "Publish", "Back to review", 'value="drop"', 'value="review"'):
        assert gone not in html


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


def test_description_is_folded_and_escaped():
    html = page([card("A", suspicion())])
    assert "<details><summary>Product description</summary>" in html
    assert "Wide brim &lt;b&gt;hat&lt;/b&gt;" in html


def test_decisions_already_made_are_not_listed_on_this_page():
    html = page([card("A", suspicion())])
    assert "Published by decision today" not in html
    assert 'name="decision" value="undo"' not in html


def test_models_reason_is_shown_as_a_note_to_the_reviewer():
    details = json.dumps({"reason": "Shows bottles <b>not</b> a hat."})
    html = page([card("A", suspicion(details=details))])
    assert "<b>Model's note</b> Shows bottles &lt;b&gt;not&lt;/b&gt; a hat." in html
    assert "Model's note" not in page([card("A", suspicion())])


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
    assert "<b>45</b><span>findings to decide</span>" in html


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
    to_send = [
        card(
            f"B{n:02}",
            with_text(finding(f"B{n:02}", "ean_invalid", "confirmed", "rule", id=200 + n)),
        )
        for n in range(25)
    ]
    html = page(queue_of(45) + to_send, decide="2", send="2")
    zone = html.split("To send</h2>")[1]
    assert re.findall(r'<div class="name">(B\d\d)<small>', zone) == [f"B{n}" for n in range(20, 25)]
    assert shown_products(html) == [f"A{n:02}" for n in range(20, 40)]
    assert '<a href="/webhook/review?decide=3&amp;send=2">Next →</a>' in html
    assert '<a href="/webhook/review?decide=2">← Previous</a><span>21–25 of 25</span>' in zone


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


WRONG_LANGUAGE = with_text(
    finding("A", "language_mismatch", "needs_review", details='{"declared":"it","detected":"de"}')
)


def test_product_shows_the_language_the_feed_gives():
    product = card("A", suspicion())
    product["json"]["content"]["language"] = "de"
    html = page([product])
    assert (
        '<p class="who">P1 · A · Brand · <span class="lang" title="Language of the description,'
        ' as the feed says">DE</span></p>' in html
    )


def test_product_whose_description_is_in_another_language_says_both():
    product = card("A", WRONG_LANGUAGE)
    product["json"]["content"]["language"] = "it"
    html = page([product])
    assert '<span class="lang wrong" title="The feed and the description are in different' in html
    assert ">Feed says IT, text is DE</span></p>" in html


def test_product_saved_without_a_language_has_no_badge():
    assert 'class="lang' not in page([card("A", suspicion())]).split("</style>")[1]
