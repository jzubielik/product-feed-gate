import json
from functools import partial

from n8n_code import run_node

run_node = partial(run_node, "catalog-intake")


def feed(language: str) -> dict:
    product = {
        "partner": "P1",
        "id": "X",
        "changed": "2026-11-29T08:00:00Z",
        "name": {"_": "Shorts", "xml:lang": language},
        "description": {"_": "Kurze Hose.", "xml:lang": language},
        "brand": "B",
        "categories": {"category": "Apparel > Shorts"},
        "articles": {
            "article": {
                "id": "A1",
                "ean": "4006381333931",
                "price": {"sale": "10", "currency": "EUR"},
            }
        },
    }
    return {"json": {"catalog": {"products": {"product": product}}}}


def mapped(language: str) -> dict:
    return run_node("Map to products", {}, [feed(language)])[0]["json"]


def test_language_of_the_feed_is_part_of_the_checked_content():
    german, italian = mapped("de"), mapped("it")
    assert (german["language"], json.loads(german["checked_content"])["language"]) == ("de", "de")
    assert german["checked_content"] != italian["checked_content"]


def test_manager_is_told_of_new_findings_after_the_state_of_the_run_is_saved():
    from n8n_code import WORKFLOWS

    workflow = json.loads((WORKFLOWS / "catalog-intake.json").read_text())
    nodes = {n["name"]: n for n in workflow["nodes"]}
    after = workflow["connections"]
    assert after["Save feed state"]["main"][0][0]["node"] == "Notice request"
    assert after["Notice request"]["main"][0][0]["node"] == "Review notice"
    assert nodes["Review notice"]["parameters"]["workflowId"]["value"] == "reviewnotice001"
    # A notice that cannot be sent is reported as that: the findings of the run are saved.
    assert nodes["Review notice"]["onError"] == "continueErrorOutput"
    assert after["Review notice"]["main"][1][0]["node"] == "Report notice failure"
    assert "findings are saved" in nodes["Report notice failure"]["parameters"]["errorMessage"]
