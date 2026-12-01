import json
from functools import partial

import pytest
from n8n_code import EXECUTION_ID, run_node

run_node = partial(run_node, "llm-call")

PRODUCT = {"partner_id": "P1", "product_id": "X", "content_hash": "h"}
IMAGE_OK = {
    "same_product_throughout": True,
    "text_kind": "shorts",
    "text_colour": "grey",
    "kind_shown": True,
    "colour_shown": True,
    "image_verdict": "match",
    "mismatch_type": None,
    "confidence": 0.9,
    "reason": "Fits.",
}
IN_CHINOS = {**PRODUCT, "category": "Apparel > Shorts > Chino Shorts"}


def placed(fits: list, kind: str | None = "shorts", under_parent: bool = True) -> dict:
    """The model's answer about the candidates of the branch: the assigned one and its siblings."""
    candidates = ["Cargo Shorts", "Chino Shorts", "Denim Shorts"]
    return {
        "product_kind": kind,
        "under_parent": under_parent,
        "answers": [
            {"category": c, "reason": f"About {c}.", "fits": c in fits} for c in candidates
        ],
        "confidence": 0.9,
    }


CATEGORY_OK = placed(["Chino Shorts"])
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
        {**IMAGE_OK, "confidence": 2},
        {k: v for k, v in IMAGE_OK.items() if k != "reason"},
    ],
)
def test_image_answer_outside_the_schema_is_invalid(answer):
    call = result("image_text_match", {"output": answer})
    assert (call["status"], call["result"], call["answer"]) == ("invalid_response", None, answer)


OTHER_PRODUCT = {
    **IMAGE_OK,
    "kind_shown": False,
    "colour_shown": None,
    "image_verdict": "mismatch",
    "mismatch_type": "different_product",
}
OTHER_COLOUR = {
    **IMAGE_OK,
    "colour_shown": False,
    "image_verdict": "mismatch",
    "mismatch_type": "different_color",
}
NO_COLOUR_IN_TEXT = {**IMAGE_OK, "text_colour": None, "colour_shown": None}


@pytest.mark.parametrize("answer", [OTHER_PRODUCT, OTHER_COLOUR, NO_COLOUR_IN_TEXT])
def test_verdict_that_follows_from_what_is_shown_is_kept(answer):
    call = result("image_text_match", {"output": answer})
    assert (call["status"], call["result"]) == ("ok", answer)


@pytest.mark.parametrize(
    ("answer", "mismatch"),
    [
        # The product and its colour are shown, yet the model's verdict is a mismatch.
        (
            {**IMAGE_OK, "image_verdict": "mismatch", "mismatch_type": "different_product"},
            "different_product",
        ),
        ({**IMAGE_OK, "image_verdict": "mismatch"}, "different_product"),
        ({**IMAGE_OK, "mismatch_type": "different_color"}, "different_color"),
        # The model's kind of mismatch stays, whatever it said is shown.
        ({**OTHER_PRODUCT, "mismatch_type": "different_color"}, "different_color"),
        # The colour is not shown, yet the model's verdict is a match.
        ({**OTHER_COLOUR, "image_verdict": "match", "mismatch_type": None}, "different_color"),
    ],
)
def test_answer_that_contradicts_itself_goes_to_a_reviewer_as_a_mismatch(answer, mismatch):
    call = result("image_text_match", {"output": answer})
    assert call["status"] == "ok"
    assert (call["result"]["image_verdict"], call["result"]["mismatch_type"]) == (
        "mismatch",
        mismatch,
    )
    assert call["result"]["reason"] == answer["reason"]


@pytest.mark.parametrize(
    "answer",
    [
        {**IMAGE_OK, "kind_shown": "yes"},
        {k: v for k, v in IMAGE_OK.items() if k != "colour_shown"},
        {**IMAGE_OK, "text_kind": ""},
        {**IMAGE_OK, "image_verdict": "maybe"},
        {**IMAGE_OK, "same_product_throughout": "no"},
        {k: v for k, v in IMAGE_OK.items() if k != "same_product_throughout"},
    ],
)
def test_answer_that_does_not_say_what_is_shown_is_invalid(answer):
    assert result("image_text_match", {"output": answer})["status"] == "invalid_response"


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


def category(answer: dict) -> dict:
    return result("category_check", {"output": answer}, product=IN_CHINOS, siblings=SIBLINGS)


@pytest.mark.parametrize(
    ("answer", "verdict", "sibling", "reason"),
    [
        # The assigned category fits.
        (placed(["Chino Shorts"]), "ok", None, "About Chino Shorts."),
        # So does a sibling: a product may have more than one place.
        (placed(["Chino Shorts", "Cargo Shorts"]), "ok", None, "About Chino Shorts."),
        # Only siblings fit: the first of them is where it belongs.
        (
            placed(["Denim Shorts", "Cargo Shorts"]),
            "suspicious",
            "Cargo Shorts",
            "About Cargo Shorts.",
        ),
        # None names it, but it is of the branch's kind: the seller's choice stands.
        (placed([]), "ok", None, "About Chino Shorts."),
        # None names it and it is another kind of product.
        (placed([], under_parent=False), "suspicious", None, "About Chino Shorts."),
        (placed(["Chino Shorts"], kind=None), "insufficient_data", None, "About Chino Shorts."),
    ],
)
def test_category_verdict_follows_from_where_the_product_fits(answer, verdict, sibling, reason):
    call = category(answer)
    assert call["status"] == "ok"
    got = call["result"]
    assert (got["category_verdict"], got["naming_sibling"], got["reason"]) == (
        verdict,
        sibling,
        reason,
    )
    assert (got["product_kind"], got["confidence"]) == (answer["product_kind"], 0.9)


def without(answer: dict, name: str) -> dict:
    return {**answer, "answers": [a for a in answer["answers"] if a["category"] != name]}


@pytest.mark.parametrize(
    "answer",
    [
        # A candidate is missing.
        without(CATEGORY_OK, "Denim Shorts"),
        # A candidate came twice in place of another.
        {
            **CATEGORY_OK,
            "answers": [
                *without(CATEGORY_OK, "Denim Shorts")["answers"],
                CATEGORY_OK["answers"][0],
            ],
        },
        # A category that is not a candidate.
        {
            **CATEGORY_OK,
            "answers": [*CATEGORY_OK["answers"], {"category": "Hats", "reason": ".", "fits": True}],
        },
        {**CATEGORY_OK, "under_parent": "yes"},
        {**CATEGORY_OK, "product_kind": ""},
        {**CATEGORY_OK, "confidence": 2},
        {**CATEGORY_OK, "answers": [{**a, "fits": "true"} for a in CATEGORY_OK["answers"]]},
    ],
)
def test_category_answer_must_cover_every_candidate_once(answer):
    assert category(answer)["status"] == "invalid_response"


def test_category_check_gets_the_candidates_the_assigned_one_and_the_parent():
    from n8n_code import WORKFLOWS

    nodes = json.loads((WORKFLOWS / "llm-call.json").read_text())["nodes"]
    text = next(n for n in nodes if n["name"] == "Category check")["parameters"]["text"]
    assert (
        "candidates: [...$json.siblings, $json.product.category.split(' > ').pop()].sort()" in text
    )
    assert "parent: $json.product.category.split(' > ').slice(-2, -1)[0] ?? ''" in text
    assert "assigned: $json.product.category.split(' > ').pop()," in text
    assert "category: $json.product.category," not in text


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


def test_language_code_is_ok():
    call = result("description_language", {"output": {"text_language": "de"}})
    assert (call["status"], call["result"]) == ("ok", {"text_language": "de"})


@pytest.mark.parametrize("answer", [{}, {"text_language": "German"}, {"text_language": "DE"}])
def test_language_that_is_not_a_code_is_invalid(answer):
    call = result("description_language", {"output": answer})
    assert (call["status"], call["answer"]) == ("invalid_response", answer)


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
