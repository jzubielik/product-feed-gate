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
