from product_feed_gate import evaluate


def answer(product: str, expected: str | None) -> dict:
    return {"partner_id": "P", "product_id": product, "expected_finding": expected}


def finding(product: str, type_: str, details: str = "{}", source: str = "model") -> dict:
    return {
        "partner_id": "P",
        "product_id": product,
        "type": type_,
        "source": source,
        "details": details,
    }


SWAPPED = '{"mismatch_type": "different_product"}'
COLOURED = '{"mismatch_type": "different_color"}'


def test_each_inserted_defect_is_found_or_missed():
    answers = [
        answer("A", "image_mismatch:different_product"),
        answer("B", "image_mismatch:different_color"),
        answer("C", "language_mismatch"),
        answer("D", None),
    ]
    findings = [finding("A", "image_mismatch", SWAPPED), finding("B", "image_mismatch", SWAPPED)]
    checks = {c["finding"]: c for c in evaluate.score(answers, findings)["checks"]}

    swap = checks["image_mismatch:different_product"]
    assert (swap["inserted"], swap["found"], swap["missed"]) == (1, 1, 0)
    # Found as an image mismatch, but of another kind.
    colour = checks["image_mismatch:different_color"]
    assert (colour["inserted"], colour["found"], colour["found_as_other_kind"]) == (1, 0, 1)
    assert (checks["language_mismatch"]["found"], checks["language_mismatch"]["missed"]) == (0, 1)


def test_finding_a_product_was_not_given_is_a_false_alarm():
    answers = [answer("A", None), answer("B", "language_mismatch")]
    findings = [
        finding("A", "category_suspicious"),
        finding("B", "language_mismatch"),
        finding("B", "image_mismatch", SWAPPED),
    ]
    result = evaluate.score(answers, findings)
    assert result["false_alarms"] == {"category_suspicious": 1, "image_mismatch": 1}
    assert result["false_alarm_products"] == 2
    assert result["clean_products"] == 1


def test_failed_checks_are_counted_apart():
    answers = [answer("A", None), answer("B", None)]
    findings = [finding("A", "model_unavailable"), finding("B", "model_invalid_response")]
    result = evaluate.score(answers, findings)
    assert result["check_failed"] == 2
    assert result["false_alarms"] == {}


def test_type_with_a_colon_of_its_own_is_found_and_no_false_alarm():
    answers = [answer("A", "field_missing:description")]
    result = evaluate.score(answers, [finding("A", "field_missing:description", "", "rule")])
    assert result["checks"][0]["found"] == 1
    assert result["false_alarms"] == {}


def test_rule_defects_are_scored_like_the_others():
    answers = [answer("A", "ean_invalid"), answer("B", "safety_info_missing")]
    findings = [finding("A", "ean_invalid", "A-1", "rule")]
    checks = {c["finding"]: c for c in evaluate.score(answers, findings)["checks"]}
    assert checks["ean_invalid"]["found"] == 1
    assert checks["safety_info_missing"]["missed"] == 1


def test_every_model_call_is_kept_with_its_answer():
    row = {
        "id": 7,
        "createdAt": "x",
        "partner_id": "P",
        "product_id": "A",
        "task": "description_language",
        "status": "ok",
        "verdict": None,
        "answer": '{"text_language": "en"}',
        "prompt_version": "8",
        "execution_id": "31",
        "cost_usd": 0.001,
        "input_tokens": 900,
        "output_tokens": 60,
    }
    [kept] = evaluate.kept_calls([row])
    assert kept == {k: row[k] for k in evaluate.CALL_FIELDS}
    assert kept["answer"] == '{"text_language": "en"}'
