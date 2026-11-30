import json
from functools import partial

import pytest
from n8n_code import EXECUTION_ID, run_node

run_node = partial(run_node, "llm-call")

PRODUCT = {"partner_id": "P1", "product_id": "X", "content_hash": "h"}
IMAGE_OK = {
    "image_verdict": "match",
    "mismatch_type": None,
    "confidence": 0.9,
    "reason": "Fits.",
    "text_language": "de",
}
CATEGORY_OK = {
    "product_kind": "shorts",
    "parent_kind": "shorts",
    "naming_sibling": None,
    "reason": "Same kind.",
    "category_verdict": "ok",
    "confidence": 0.9,
}
DESCRIPTION = {"kind": "shorts", "colour": "grey", "description": "A pair of grey shorts."}
SIBLINGS = ["Cargo Shorts", "Denim Shorts"]
TREE = ["Apparel > Shorts", "Apparel > Hats"]
UNPARSED = "Model output doesn't fit required format"


def result(task: str, answer: dict, **request) -> dict:
    trigger = {"json": {"task": task, "product": PRODUCT, "run_id": "r1", **request}}
    nodes = {"When called by another workflow": [trigger]}
    return run_node("Result", nodes, [{"json": answer}])[0]["json"]


def test_valid_answer_is_ok_and_names_its_execution():
    call = result("image_text_match", {"output": IMAGE_OK})
    assert (call["status"], call["result"]) == ("ok", IMAGE_OK)
    assert (call["task"], call["product"], call["run_id"]) == ("image_text_match", PRODUCT, "r1")
    assert call["execution_id"] == EXECUTION_ID
    assert call["prompt_version"]


@pytest.mark.parametrize(
    "answer",
    [
        {**IMAGE_OK, "image_verdict": "maybe"},
        {**IMAGE_OK, "image_verdict": "mismatch"},
        {**IMAGE_OK, "mismatch_type": "different_color"},
        {**IMAGE_OK, "confidence": 2},
        {k: v for k, v in IMAGE_OK.items() if k != "reason"},
        {k: v for k, v in IMAGE_OK.items() if k != "text_language"},
        {**IMAGE_OK, "text_language": "German"},
        {**IMAGE_OK, "text_language": "DE"},
        {**IMAGE_OK, "text_language": "mixed"},
    ],
)
def test_image_answer_outside_the_schema_is_invalid(answer):
    call = result("image_text_match", {"output": answer})
    assert (call["status"], call["result"], call["answer"]) == ("invalid_response", None, answer)


def test_mismatch_with_its_type_is_ok():
    answer = {**IMAGE_OK, "image_verdict": "mismatch", "mismatch_type": "different_product"}
    assert result("image_text_match", {"output": answer})["status"] == "ok"


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (DESCRIPTION, "ok"),
        ({**DESCRIPTION, "kind": " "}, "invalid_response"),
        ({**DESCRIPTION, "colour": None}, "invalid_response"),
        ({k: v for k, v in DESCRIPTION.items() if k != "description"}, "invalid_response"),
    ],
)
def test_image_description_needs_every_field_filled(answer, status):
    assert result("image_description", {"output": answer})["status"] == status


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (CATEGORY_OK, "ok"),
        ({**CATEGORY_OK, "category_verdict": "suspicious", "naming_sibling": "Cargo Shorts"}, "ok"),
        ({**CATEGORY_OK, "naming_sibling": "Linen Shorts"}, "invalid_response"),
        ({**CATEGORY_OK, "category_verdict": "wrong"}, "invalid_response"),
    ],
)
def test_category_answer_may_only_name_a_given_sibling(answer, status):
    assert result("category_check", {"output": answer}, siblings=SIBLINGS)["status"] == status


@pytest.mark.parametrize(
    ("path", "status"), [("Apparel > Shorts", "ok"), ("Toys > Dolls", "invalid_response")]
)
def test_suggestion_must_come_from_the_tree(path, status):
    answer = {"output": {"suggested_category": path, "reason": "Shorts."}}
    assert result("category_suggestion", answer, categories=TREE)["status"] == status


def test_unparsed_answer_is_invalid():
    call = result("image_text_match", {"error": UNPARSED})
    assert (call["status"], call["answer"]) == ("invalid_response", UNPARSED)


@pytest.mark.parametrize(
    "answer", [{"error": "Bad request - please check your parameters"}, {"error": "timeout"}, {}]
)
def test_failed_call_keeps_the_error(answer):
    call = result("image_text_match", answer)
    assert (call["status"], call["result"]) == ("failed", None)
    assert call["error"] == answer.get("error", "no answer")


def test_every_task_has_its_own_way_through_the_workflow():
    from n8n_code import WORKFLOWS

    workflow = json.loads((WORKFLOWS / "llm-call.json").read_text())
    switch = next(n for n in workflow["nodes"] if n["name"] == "Task")
    tasks = [rule["outputKey"] for rule in switch["parameters"]["rules"]["values"]]
    ways = [out[0]["node"] for out in workflow["connections"]["Task"]["main"]]
    assert [way.lower().replace(" ", "_") for way in ways] == tasks


FIELDS = {"manufacturer_name": "n/a", "manufacturer_address": "Lindenstraße 12, 10115 Berlin"}
CHECKS = {
    "checks": [
        {"field": "manufacturer_name", "ok": False, "reason": "A placeholder."},
        {"field": "manufacturer_address", "ok": True, "reason": "Street, postcode and town."},
    ]
}


def test_every_field_checked_once_is_ok():
    call = result("safety_info_check", {"output": CHECKS}, fields=FIELDS)
    assert (call["status"], call["result"]) == ("ok", CHECKS)


@pytest.mark.parametrize(
    "answer",
    [
        # A field is missing.
        {"checks": CHECKS["checks"][:1]},
        # A field came twice.
        {"checks": [CHECKS["checks"][0], CHECKS["checks"][0]]},
        # A field it did not get.
        {"checks": [*CHECKS["checks"], {"field": "responsible_name", "ok": True, "reason": "."}]},
        {"checks": [{**CHECKS["checks"][0], "ok": "no"}, CHECKS["checks"][1]]},
        {"checks": [{**CHECKS["checks"][0], "reason": None}, CHECKS["checks"][1]]},
        {},
    ],
)
def test_checks_that_are_not_one_for_each_field_are_invalid(answer):
    call = result("safety_info_check", {"output": answer}, fields=FIELDS)
    assert call["status"] == "invalid_response"


def test_model_does_not_get_the_safety_information():
    from n8n_code import WORKFLOWS

    nodes = json.loads((WORKFLOWS / "llm-call.json").read_text())["nodes"]
    texts = [n["parameters"]["text"] for n in nodes if "$json.product.attributes" in str(n)]
    assert len(texts) == 3
    for text in texts:
        assert "filter(([key]) => !/^(manufacturer|responsible)_/.test(key))" in text


def test_model_settings():
    from n8n_code import WORKFLOWS

    nodes = {n["name"]: n for n in json.loads((WORKFLOWS / "llm-call.json").read_text())["nodes"]}
    options = nodes["Model"]["parameters"]["options"]
    assert (options["reasoning"], options["responseFormat"], options["temperature"]) == (
        "none",
        "json_object",
        0,
    )
    calls = (
        "Image description",
        "Image text match",
        "Category check",
        "Category suggestion",
        "Safety info check",
    )
    for name in calls:
        assert nodes[name]["onError"] == "continueErrorOutput"


def test_only_the_description_gets_the_image():
    from n8n_code import WORKFLOWS

    nodes = {n["name"]: n for n in json.loads((WORKFLOWS / "llm-call.json").read_text())["nodes"]}

    def kinds(name):
        return [
            m.get("messageType") for m in nodes[name]["parameters"]["messages"]["messageValues"]
        ]

    assert "imageBinary" in kinds("Image description")
    assert "imageBinary" not in kinds("Image text match")
    assert "$json" not in nodes["Image description"]["parameters"]["text"]
