import json
from pathlib import Path

from product_feed_gate import scenario

WORKFLOW = json.loads(
    (Path(__file__).parents[1] / "workflows" / "accepted-products.json").read_text()
)
NODES = {n["name"]: n for n in WORKFLOW["nodes"]}


def filters(name: str) -> list[tuple]:
    conditions = NODES[name]["parameters"]["filters"]["conditions"]
    return [(c["keyName"], c["condition"], c.get("keyValue")) for c in conditions]


def test_only_checked_versions_of_products_are_read():
    # A product waiting for the model, or whose check failed, is saved without its version.
    assert filters("Read checked products") == [("content_hash", "isNotEmpty", None)]


def test_findings_that_hold_a_product_are_the_ones_the_process_names():
    assert NODES["Read open findings"]["parameters"]["matchType"] == "anyCondition"
    assert filters("Read open findings") == [("state", "eq", state) for state in scenario.HOLDING]


def test_products_with_such_a_finding_are_left_out():
    merge = NODES["Without open findings"]["parameters"]
    assert (merge["joinMode"], merge["outputDataFrom"]) == ("keepNonMatches", "input1")
    assert merge["fieldsToMatchString"] == "partner_id, product_id"
    wired = WORKFLOW["connections"]
    assert wired["Read checked products"]["main"][0][0]["index"] == 0
    assert wired["Read open findings"]["main"][0][0]["index"] == 1


def test_list_with_no_product_has_the_same_columns():
    columns = [a["name"] for a in NODES["Columns"]["parameters"]["assignments"]["assignments"]]
    assert (
        NODES["Respond nothing accepted"]["parameters"]["responseBody"] == ",".join(columns) + "\n"
    )
    # With nothing to list the merge still passes one empty item on, so the request is answered.
    assert NODES["Without open findings"]["alwaysOutputData"] is True
    assert NODES["Read open findings"]["alwaysOutputData"] is True


def test_list_is_built_without_code_and_asks_for_the_login():
    assert not [n["name"] for n in WORKFLOW["nodes"] if n["type"] == "n8n-nodes-base.code"]
    assert NODES["Accepted products"]["parameters"]["authentication"] == "basicAuth"
