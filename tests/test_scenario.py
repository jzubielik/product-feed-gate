import json
from datetime import UTC, datetime
from pathlib import Path

from product_feed_gate import scenario

EXPECTED = [
    {"partner_id": "P1", "product_id": "A", "status": "accepted", "findings": []},
    {
        "partner_id": "P1",
        "product_id": "B",
        "status": "held",
        "findings": [["image_mismatch", "superseded"], ["image_mismatch", "needs_review"]],
    },
]
RUN = {"pulled": 5, "unchanged": 1, "held_by_rules": 1, "held_by_model": 2, "accepted": 1}


def product(product_id: str, status: str, partner_id: str = "P1") -> dict:
    return {"partner_id": partner_id, "product_id": product_id, "status": status}


def finding(row_id, product_id, state, version="v2", superseded_by="", partner_id="P1") -> dict:
    return {
        "id": row_id,
        "partner_id": partner_id,
        "product_id": product_id,
        "type": "image_mismatch",
        "state": state,
        "content_hash": version,
        "superseded_by": superseded_by,
    }


PRODUCTS = [product("A", "accepted"), product("B", "held")]
FOUND = [finding(1, "B", "superseded", "v1", "2"), finding(2, "B", "needs_review")]


def run(run_id: str = "1", started_at: str = "2026-11-27T08:00:00Z", **changes) -> dict:
    return {"run_id": run_id, "started_at": started_at, **RUN, **changes}


def test_matching_tables_have_no_differences():
    assert scenario.product_differences(EXPECTED, PRODUCTS, FOUND) == []
    assert scenario.supersession_differences(FOUND) == []
    assert scenario.run_differences(RUN, [run()]) == []


def test_wrong_status_and_findings_name_the_product():
    products = [product("A", "held"), product("B", "held")]
    [difference] = scenario.product_differences(EXPECTED, products, [*FOUND, finding(3, "A", "x")])
    assert difference.startswith("P1 A: expected status=accepted findings=[]")
    assert "got status=held findings=[['image_mismatch', 'x']]" in difference


def test_missing_product_is_a_difference():
    [difference] = scenario.product_differences(EXPECTED, PRODUCTS[1:], FOUND)
    assert "P1 A" in difference and "got status=None" in difference


def test_unexpected_product_is_a_difference():
    products = [*PRODUCTS, product("C", "accepted")]
    assert scenario.product_differences(EXPECTED, products, FOUND) == [
        "P1 C: not expected in products"
    ]


def test_same_product_id_of_another_partner_is_another_product():
    products = [*PRODUCTS, product("A", "held", "P2")]
    found = [*FOUND, finding(3, "A", "needs_review", partner_id="P2")]
    assert scenario.product_differences(EXPECTED, products, found) == [
        "P2 A: not expected in products"
    ]


def test_superseded_finding_must_point_to_a_later_version():
    same_version = [finding(1, "B", "superseded", "v2", "2"), finding(2, "B", "needs_review")]
    nowhere = [finding(1, "B", "superseded", "v1")]
    other_product = [finding(1, "B", "superseded", "v1", "2"), finding(2, "A", "needs_review")]
    for found in (same_version, nowhere, other_product):
        [difference] = scenario.supersession_differences(found)
        assert difference.startswith("P1 B: superseded image_mismatch")


def test_outcomes_of_every_run_must_add_up_to_what_was_pulled():
    runs = [run("1", "2026-11-26T08:00:00Z", accepted=2), run("2")]
    assert scenario.run_differences(RUN, runs) == ["run 1: pulled 5, outcomes add up to 6"]


def test_latest_run_is_compared_with_the_expected_one():
    earlier = run("1", "2026-11-26T08:00:00Z", pulled=4, accepted=0)
    assert scenario.run_differences(RUN, [run("2"), earlier]) == []
    [difference] = scenario.run_differences({"pulled": 4}, [run("2"), earlier])
    assert difference.startswith("run 2: expected {'pulled': 4}, got {'pulled': 5}")


def test_no_run_is_a_difference():
    assert scenario.run_differences(RUN, []) == ["no run recorded"]


def test_snapshot_keeps_the_tables_the_differences_and_the_answer_key(tmp_path, monkeypatch):
    answers = {"git rev-parse HEAD": "abc123", "git status --porcelain": " M workflows/x.json"}
    monkeypatch.setattr(scenario, "git", lambda *args: answers["git " + " ".join(args)])
    key = tmp_path / "answer_key.json"
    key.write_text('[{"product_id": "A", "defect": null}]')
    now = datetime(2026, 11, 27, 16, 0, tzinfo=UTC)
    saved = scenario.snapshot("first-intake", {"runs": [run()]}, ["P1 A: wrong"], key, now)
    assert (saved["step"], saved["taken_at"]) == ("first-intake", "2026-11-27T16:00:00+00:00")
    assert (saved["commit"], saved["uncommitted"]) == ("abc123", [" M workflows/x.json"])
    assert saved["differences"] == ["P1 A: wrong"]
    assert saved["answer_key"] == [{"product_id": "A", "defect": None}]
    assert saved["tables"] == {"runs": [run()]}
    assert scenario.snapshot("s", {}, [], tmp_path / "none.json", now)["answer_key"] is None


def test_expected_outcomes_of_the_steps_add_up():
    for path in Path("data/scenario").glob("*.json"):
        expected = json.loads(path.read_text())["run"]
        assert expected["pulled"] == sum(expected[outcome] for outcome in scenario.OUTCOMES), path
