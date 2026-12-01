import json
from functools import partial

import pytest
from n8n_code import WORKFLOWS, run_node

run_node = partial(run_node, "content-checks")

TREE = [
    "Apparel",
    "Apparel > Shorts",
    "Apparel > Shorts > Cargo Shorts",
    "Apparel > Shorts > Chino Shorts",
    "Apparel > Hats",
    "Toys",
]
JPEG = {"image": {"mimeType": "image/jpeg", "data": "AA=="}}
NODES = {
    "Settings": [{"json": {"required_fields": ["description", "image"]}}],
    "Read categories": [{"json": {"path": p}} for p in TREE],
}


def article(**changes) -> dict:
    return {
        "article_id": "A1",
        "ean": "4006381333931",
        "price": 10,
        "regular_price": None,
        **changes,
    }


IN_THE_EU = {
    "manufacturer_name": "Demo Apparel GmbH",
    "manufacturer_address": "Beispielstraße 1, 10115 Berlin, Germany",
    "manufacturer_contact": "safety@demo-apparel.example",
}
OUTSIDE_THE_EU = {
    "manufacturer_name": "Harbour Light Trading Co., Ltd.",
    "manufacturer_address": "88 Harbour Road, Ningbo 315000, China",
    "manufacturer_contact": "www.harbour-light.example",
}
RESPONSIBLE_IN_THE_EU = {
    "responsible_name": "Nordlicht Handel GmbH",
    "responsible_address": "Hafenweg 3, 20457 Hamburg, Germany",
    "responsible_contact": "eu@nordlicht-handel.example",
}


def record(binary: dict | None = JPEG, **changes) -> dict:
    product = {
        "attributes": IN_THE_EU,
        "partner_id": "P1",
        "product_id": "X",
        "run_id": "r1",
        "name": "Shorts",
        "description": "Linen shorts",
        "brand": "B",
        "category": "Apparel > Shorts > Chino Shorts",
        "image_url": "http://feed-mock/media/x.jpg",
        "content_hash": "h",
        "language": "en",
        "articles": [article()],
    }
    item = {"json": {**product, **changes}}
    if binary:
        item["binary"] = binary
    return item


def apply_rules(item: dict) -> dict:
    return run_node("Apply rules", NODES, [item])[0]


def found(item: dict) -> list:
    return [(f["type"], f["details"]) for f in item["json"]["findings"]]


def test_complete_product_passes_with_content_siblings_and_image():
    item = apply_rules(record())
    assert (item["json"]["status"], item["json"]["findings"]) == ("accepted", [])
    assert item["json"]["checked_by"] == "rules"
    assert item["json"]["siblings"] == ["Cargo Shorts"]
    assert json.loads(item["json"]["content"]) == {
        "name": "Shorts",
        "description": "Linen shorts",
        "brand": "B",
        "category": "Apparel > Shorts > Chino Shorts",
        "image_url": "http://feed-mock/media/x.jpg",
        "language": "en",
    }
    assert item["binary"] == JPEG


def test_siblings_of_a_top_level_category_are_the_other_top_levels():
    assert apply_rules(record(category="Apparel"))["json"]["siblings"] == ["Toys"]


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (record(description="  "), [("field_missing:description", "")]),
        (
            record(None, image_url="", error={"message": "Invalid URL"}),
            [("field_missing:image", "")],
        ),
        (record(None, error={"message": "timeout"}), [("image_unavailable", "timeout")]),
        (record(None, error="socket hang up"), [("image_unavailable", "socket hang up")]),
        (record({"image": {"mimeType": "text/html"}}), [("image_unavailable", "text/html")]),
        (record(category="Apparel > Jeans"), [("category_unknown", "Apparel > Jeans")]),
        (record(articles=[article(ean="4006381333932")]), [("ean_invalid", "A1")]),
        (record(articles=[article(ean="")]), []),
        (record(articles=[article(price=0)]), [("price_invalid", "A1")]),
        (record(articles=[article(regular_price=8)]), [("price_invalid", "A1")]),
    ],
)
def test_rule_findings(item, expected):
    result = apply_rules(item)
    assert found(result) == expected
    assert result["json"]["status"] == ("held" if expected else "accepted")
    assert "error" not in result["json"]


RESPONSIBLE = "responsible_name,responsible_address,responsible_contact"


@pytest.mark.parametrize(
    ("attributes", "missing"),
    [
        (IN_THE_EU, None),
        ({**OUTSIDE_THE_EU, **RESPONSIBLE_IN_THE_EU}, None),
        (OUTSIDE_THE_EU, RESPONSIBLE),
        ({**IN_THE_EU, "manufacturer_contact": " "}, "manufacturer_contact"),
        ({}, f"manufacturer_name,manufacturer_address,manufacturer_contact,{RESPONSIBLE}"),
        # An address without a country does not show the manufacturer is in the EU.
        ({**IN_THE_EU, "manufacturer_address": "Via Roma 21, 22100 Como"}, RESPONSIBLE),
        # The country named in another of the EU's languages.
        (
            {
                **IN_THE_EU,
                "manufacturer_address": "Voorbeeldstraat 1, 1234AB Voorbeeld, Niederlande",
            },
            None,
        ),
        (
            {
                **OUTSIDE_THE_EU,
                **RESPONSIBLE_IN_THE_EU,
                "responsible_address": "Calle Ejemplo, 10, 50000 Ejemplo (ZARAGOZA – España)",
            },
            None,
        ),
        # A responsible person outside the EU is not one.
        (
            {
                **OUTSIDE_THE_EU,
                **RESPONSIBLE_IN_THE_EU,
                "responsible_address": "Bahnhofstrasse 1, 8001 Zürich, Schweiz",
            },
            "responsible_country",
        ),
        # A responsible person in the EU needs every detail too.
        (
            {**OUTSIDE_THE_EU, **RESPONSIBLE_IN_THE_EU, "responsible_contact": ""},
            "responsible_contact",
        ),
        # A contact that is neither an e-mail address nor a website is no electronic address.
        ({**IN_THE_EU, "manufacturer_contact": "+49 30 1234567"}, "manufacturer_contact"),
        ({**IN_THE_EU, "manufacturer_contact": "see packaging"}, "manufacturer_contact"),
        ({**IN_THE_EU, "manufacturer_contact": "+49 30 1234567 safety@demo-apparel.example"}, None),
        ({**IN_THE_EU, "manufacturer_contact": "https://www.demo-apparel.example"}, None),
        ({**IN_THE_EU, "manufacturer_contact": "www.harbour-light.example"}, None),
    ],
)
def test_offer_must_name_the_manufacturer_and_a_responsible_person_in_the_eu(attributes, missing):
    result = apply_rules(record(attributes=attributes))
    expected = [("safety_info_missing", missing)] if missing else []
    assert found(result) == expected
    assert result["json"]["status"] == ("held" if missing else "accepted")


def saved_version(item: dict) -> tuple:
    return item["json"]["content_hash"], item["json"]["saved_content_hash"]


def test_product_for_the_model_is_saved_without_its_version():
    assert saved_version(apply_rules(record())) == ("h", "")


def test_product_held_by_a_rule_is_saved_with_its_version():
    assert saved_version(apply_rules(record(description=""))) == ("h", "h")


def test_products_are_saved_with_the_version_the_rules_give():
    nodes = json.loads((WORKFLOWS / "content-checks.json").read_text())["nodes"]
    save = next(n for n in nodes if n["name"] == "Save products")
    assert save["parameters"]["columns"]["value"]["content_hash"] == (
        "={{ $json.saved_content_hash }}"
    )


def test_rule_finding_names_its_product_version():
    finding = apply_rules(record(description=""))["json"]["findings"][0]
    assert (finding["partner_id"], finding["product_id"], finding["content_hash"]) == (
        "P1",
        "X",
        "h",
    )
    assert (finding["source"], finding["state"]) == ("rule", "confirmed")


def checked(**changes) -> dict:
    return apply_rules(record(**changes))


PRODUCT = checked()["json"]
DESCRIPTION = {"kind": "chino shorts", "colour": "grey", "description": "A pair of grey shorts."}
IMAGE_OK = {
    "same_product_throughout": True,
    "image_verdict": "match",
    "mismatch_type": None,
    "confidence": 0.9,
    "reason": "Fits.",
}
CATEGORY_OK = {
    "product_kind": "shorts",
    "parent_kind": "shorts",
    "naming_sibling": None,
    "reason": "Same kind.",
    "category_verdict": "ok",
    "confidence": 0.9,
}


RESULTS = {
    "image_description": DESCRIPTION,
    "image_text_match": IMAGE_OK,
    "category_check": CATEGORY_OK,
    "description_language": {"text_language": "en"},
}
FAILED = {"status": "failed", "result": None, "error": "timeout"}


def call(task: str, product: dict = PRODUCT, **fields) -> dict:
    result = RESULTS[task]
    return {"json": {"task": task, "product": product, "status": "ok", "result": result, **fields}}


def category_request(described: dict, *matches: dict) -> dict:
    nodes = {"Describe images": [described]}
    [request] = run_node("Category requests", nodes, list(matches))
    return request["json"]


def test_category_request_carries_the_kind_seen_in_a_matching_image():
    request = category_request(call("image_description"), call("image_text_match"))
    assert (request["task"], request["run_id"]) == ("category_check", "r1")
    assert (request["product"], request["siblings"]) == (PRODUCT, ["Cargo Shorts"])
    assert request["image_kind"] == "chino shorts"


def test_image_in_another_colour_still_tells_the_kind():
    answer = {**IMAGE_OK, "image_verdict": "mismatch", "mismatch_type": "different_color"}
    request = category_request(call("image_description"), call("image_text_match", result=answer))
    assert request["image_kind"] == "chino shorts"


@pytest.mark.parametrize(
    "calls",
    [
        # The image shows another product.
        (
            call("image_description"),
            call(
                "image_text_match",
                result={
                    **IMAGE_OK,
                    "image_verdict": "mismatch",
                    "mismatch_type": "different_product",
                },
            ),
        ),
        # The comparison failed.
        (call("image_description"), call("image_text_match", **FAILED)),
        # The image was not described, so it was not compared: the failed call comes instead.
        (call("image_description", **FAILED), call("image_description", **FAILED)),
        # The match of another partner's product with the same id.
        (call("image_description"), call("image_text_match", {**PRODUCT, "partner_id": "P2"})),
    ],
)
def test_category_is_checked_from_the_text_alone(calls):
    request = category_request(*calls)
    assert request["task"] == "category_check"
    assert "image_kind" not in request


def test_every_described_product_gets_a_category_request():
    other = {**PRODUCT, "product_id": "Y"}
    nodes = {"Describe images": [call("image_description"), call("image_description", other)]}
    requests = run_node("Category requests", nodes, [call("image_text_match", other)])
    assert [(r["json"]["product"]["product_id"], "image_kind" in r["json"]) for r in requests] == [
        ("X", False),
        ("Y", True),
    ]


def existing(*findings: dict) -> dict:
    return {"Read findings": [{"json": f} for f in findings or [{}]]}


def verdicts(
    image: dict | None = None, category: dict | None = None, language: dict | None = None
) -> dict:
    items = [
        call("image_description"),
        call("image_text_match", **(image or {})),
        call("category_check", **(category or {})),
        call("description_language", **(language or {})),
    ]
    return run_node("Apply verdicts", existing(), items)[0]["json"]


def test_description_in_the_language_of_the_feed_raises_nothing():
    product = verdicts()
    assert (product["findings"], product["status"]) == ([], "accepted")


def safety_checked(*checks: tuple) -> dict:
    result = {"checks": [{"field": f, "reason": ".", "ok": ok} for f, ok in checks]}
    items = [
        call("image_text_match"),
        {
            "json": {
                "task": "safety_info_check",
                "product": PRODUCT,
                "status": "ok",
                "result": result,
            }
        },
    ]
    return run_node("Apply verdicts", existing(), items)[0]["json"]


def test_safety_information_that_looks_right_raises_nothing():
    product = safety_checked(("manufacturer_name", True), ("manufacturer_address", True))
    assert (product["findings"], product["status"]) == ([], "accepted")


def test_safety_information_that_looks_wrong_goes_to_review_with_its_values():
    product = safety_checked(("manufacturer_name", False), ("manufacturer_address", False))
    assert kinds(product) == [("safety_info_doubtful", "needs_review")]
    assert json.loads(product["findings"][0]["details"]) == {
        "fields": [
            {"field": "manufacturer_name", "value": IN_THE_EU["manufacturer_name"]},
            {"field": "manufacturer_address", "value": IN_THE_EU["manufacturer_address"]},
        ]
    }
    assert product["status"] == "held"


def test_description_in_another_language_goes_to_review():
    product = verdicts(language={"result": {"text_language": "it"}})
    assert kinds(product) == [("language_mismatch", "needs_review")]
    assert json.loads(product["findings"][0]["details"]) == {"declared": "en", "detected": "it"}
    assert product["status"] == "held"


def test_description_partly_about_another_product_goes_to_review_with_the_models_note():
    answer = {**IMAGE_OK, "same_product_throughout": False, "reason": "A rabbit and a turtle."}
    product = verdicts(image={"result": answer})
    assert kinds(product) == [("text_contradiction", "needs_review")]
    assert json.loads(product["findings"][0]["details"]) == {"reason": "A rabbit and a turtle."}
    assert product["status"] == "held"


def test_language_check_without_an_answer_says_nothing_of_the_language():
    product = verdicts(language={"status": "invalid_response", "result": None, "answer": {}})
    assert kinds(product) == [("model_invalid_response", "needs_review")]


def test_failed_description_goes_to_review():
    items = [call("image_description", **FAILED), call("category_check")]
    product = run_node("Apply verdicts", existing(), items)[0]["json"]
    assert kinds(product) == [("model_unavailable", "needs_review")]
    assert json.loads(product["findings"][0]["details"]) == [
        {"task": "image_description", "error": "timeout"}
    ]
    assert (product["content_hash"], product["version"]) == ("", "h")


def checked_again(state: str, type_: str = "model_unavailable") -> dict:
    """The outcome of a check that fails for a version which already has a finding."""
    before = {
        "partner_id": PRODUCT["partner_id"],
        "product_id": PRODUCT["product_id"],
        "content_hash": PRODUCT["content_hash"],
        "type": type_,
        "state": state,
    }
    items = [call("image_description", **FAILED), call("category_check")]
    return run_node("Apply verdicts", existing(before), items)[0]["json"]


@pytest.mark.parametrize("state", ["needs_review", "dismissed"])
def test_finding_the_version_already_has_is_not_saved_again(state):
    product = checked_again(state)
    assert (product["findings"], product["found_again"]) == ([], ["model_unavailable"])


def test_product_stays_held_while_the_finding_found_again_is_open():
    assert checked_again("needs_review")["status"] == "held"


@pytest.mark.parametrize("state", ["resolved", "superseded"])
def test_finding_closed_by_another_version_is_raised_anew(state):
    product = checked_again(state)
    assert kinds(product) == [("model_unavailable", "needs_review")]
    assert product["found_again"] == []


def test_finding_of_another_type_does_not_stand_for_this_one():
    product = checked_again("needs_review", type_="image_mismatch")
    assert kinds(product) == [("model_unavailable", "needs_review")]


def test_finding_found_again_is_logged_as_such():
    logged = events([{"json": checked_again("needs_review")}])
    assert logged == [
        ("finding", "found_again", "model_unavailable", "model"),
        ("product", "held", "", "model"),
    ]


def kinds(product: dict) -> list:
    return [(f["type"], f["state"]) for f in product["findings"]]


def test_clean_verdicts_accept_the_product():
    product = verdicts()
    assert (product["status"], product["findings"], product["checked_by"]) == (
        "accepted",
        [],
        "model",
    )
    assert (product["content_hash"], product["run_id"]) == ("h", "r1")
    assert product["version"] == "h"
    assert product["content"] == PRODUCT["content"]


@pytest.mark.parametrize(
    ("image", "category", "expected"),
    [
        (None, {"category_verdict": "suspicious"}, [("category_suspicious", "needs_review")]),
        (None, {"category_verdict": "insufficient_data"}, [("insufficient_data", "confirmed")]),
        (
            {"image_verdict": "mismatch", "mismatch_type": "different_color"},
            None,
            [("image_mismatch", "needs_review")],
        ),
    ],
)
def test_model_verdicts_become_findings(image, category, expected):
    product = verdicts(
        {"result": {**IMAGE_OK, **(image or {})}}, {"result": {**CATEGORY_OK, **(category or {})}}
    )
    assert kinds(product) == expected
    assert product["status"] == "held"


def test_naming_sibling_is_the_suggested_category():
    answer = {**CATEGORY_OK, "category_verdict": "suspicious", "naming_sibling": "Cargo Shorts"}
    details = json.loads(verdicts(category={"result": answer})["findings"][0]["details"])
    assert details["suggested_category"] == "Apparel > Shorts > Cargo Shorts"
    assert details["assigned_category"] == "Apparel > Shorts > Chino Shorts"


def test_products_of_two_partners_with_one_id_stay_apart():
    other = {**PRODUCT, "partner_id": "P2"}
    items = [call("image_text_match"), call("category_check"), call("image_text_match", other)]
    items.append(call("category_check", other))
    products = run_node("Apply verdicts", existing(), items)
    assert [(p["json"]["partner_id"], p["json"]["product_id"]) for p in products] == [
        ("P1", "X"),
        ("P2", "X"),
    ]


def test_failed_and_invalid_calls_go_to_review():
    failed = {"status": "failed", "result": None, "error": "timeout"}
    invalid = {"status": "invalid_response", "result": None, "answer": "{"}
    product = verdicts(failed, invalid)
    assert kinds(product) == [
        ("model_unavailable", "needs_review"),
        ("model_invalid_response", "needs_review"),
    ]
    assert json.loads(product["findings"][0]["details"]) == [
        {"task": "image_text_match", "error": "timeout"}
    ]
    assert json.loads(product["findings"][1]["details"]) == [
        {"task": "category_check", "answer": "{"}
    ]
    assert (product["content_hash"], product["version"]) == ("", "h")


def suspicious(product_id: str, **details) -> dict:
    answer = {**CATEGORY_OK, "category_verdict": "suspicious", **details}
    finding = {
        "partner_id": "P1",
        "product_id": product_id,
        "type": "category_suspicious",
        "details": json.dumps(answer),
        "content_hash": "h",
    }
    return {"json": {"partner_id": "P1", "product_id": product_id, "findings": [finding]}}


def test_suggestion_only_for_suspicions_without_a_named_sibling():
    nodes = {
        "Read categories": NODES["Read categories"],
        "Passed rules": [{"json": {**PRODUCT, "product_id": p}, "binary": JPEG} for p in "ABC"],
        "Apply verdicts": [
            suspicious("A"),
            suspicious("B", suggested_category="Apparel > Shorts > Cargo Shorts"),
            {"json": {"partner_id": "P1", "product_id": "C", "findings": []}},
        ],
    }
    [request] = run_node("Suggestion request", nodes, [])
    assert request["json"]["product"]["product_id"] == "A"
    assert (request["json"]["task"], request["json"]["run_id"]) == ("category_suggestion", "r1")
    assert request["json"]["categories"] == TREE
    assert "binary" not in request


def add_suggestion(answer: dict) -> dict:
    nodes = {"Apply verdicts": [suspicious("X")]}
    item = {"json": {"product": {"partner_id": "P1", "product_id": "X"}, **answer}}
    return json.loads(run_node("Add suggestion", nodes, [item])[0]["json"]["details"])


def test_suggestion_is_added_to_the_category_finding():
    result = {"suggested_category": "Apparel > Shorts", "reason": "Shorts."}
    details = add_suggestion({"status": "ok", "result": result})
    assert (details["suggested_category"], details["suggestion_reason"]) == (
        "Apparel > Shorts",
        "Shorts.",
    )
    assert details["reason"] == "Same kind."


def test_failed_suggestion_is_recorded_on_the_finding():
    details = add_suggestion({"status": "failed", "result": None, "error": "timeout"})
    assert (details["suggestion_status"], details["suggestion_error"]) == ("failed", "timeout")
    assert "suggested_category" not in details


def events(items: list, known: list | None = None) -> list:
    nodes = {"Read products": [{"json": k} for k in (known or [{}])]}
    return [
        (e["json"]["entity"], e["json"]["event"], e["json"]["finding"], e["json"]["actor"])
        for e in run_node("Events", nodes, items)
    ]


def test_new_product_held_by_a_rule():
    assert events([checked(description="")]) == [
        ("product", "first_seen", "", "rules"),
        ("finding", "created", "field_missing:description", "rules"),
        ("product", "held", "", "rules"),
    ]


def test_product_that_passed_the_rules_has_no_outcome_yet():
    assert events([checked()]) == [("product", "first_seen", "", "rules")]


def test_known_product_is_not_seen_for_the_first_time():
    assert events([checked()], known=[{"partner_id": "P1", "product_id": "X"}]) == []


def test_model_gives_the_outcome():
    accepted = {"json": verdicts()}
    held = {
        "json": verdicts(category={"result": {**CATEGORY_OK, "category_verdict": "suspicious"}})
    }
    assert events([accepted]) == [("product", "accepted", "", "model")]
    assert events([held]) == [
        ("finding", "created", "category_suspicious", "model"),
        ("product", "held", "", "model"),
    ]


def test_event_carries_the_run_and_the_version():
    item = checked()
    [event] = run_node("Events", {"Read products": [{"json": {}}]}, [item])
    assert (event["json"]["run_id"], event["json"]["content_hash"]) == ("r1", "h")
    assert event["json"]["at"] == item["json"]["checked_at"]


def test_event_of_a_failed_check_names_the_version():
    held = {"json": verdicts({"status": "failed", "result": None, "error": "timeout"})}
    logged = run_node("Events", {"Read products": [{"json": {}}]}, [held])
    assert {e["json"]["content_hash"] for e in logged} == {"h"}


def test_events_of_the_rules_are_saved_before_the_model_is_asked():
    # Branches run from the top down: a run that stops at the model has logged what the rules saw.
    nodes = json.loads((WORKFLOWS / "content-checks.json").read_text())["nodes"]
    height = {n["name"]: n["position"][1] for n in nodes}
    assert height["Events"] < height["Passed rules"]
