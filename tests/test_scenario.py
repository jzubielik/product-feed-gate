import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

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


HOLD = {"partner_id": "P1", "product_id": "B", "type": "image_mismatch", "decision": "hold"}


def decided(decisions: list[dict], found: list[dict], status: int = 303) -> tuple[list, list]:
    sent = []

    def post(finding_id: str, decision: str) -> int:
        sent.append((finding_id, decision))
        return status

    created = [{**f, "created_at": f"2026-11-2{f['id']}T08:00:00Z"} for f in found]
    return scenario.decide(decisions, created, post), sent


def test_decision_goes_to_the_finding_of_the_latest_version():
    assert decided([HOLD], FOUND) == ([], [("2", "hold")])


def test_decision_on_a_finding_that_does_not_exist_is_not_sent():
    other_partner = {**HOLD, "partner_id": "P2"}
    other_type = {**HOLD, "type": "category_suspicious"}
    differences, sent = decided([other_partner, other_type], FOUND)
    assert sent == []
    assert differences == [
        "P2 B: hold image_mismatch: no such finding",
        "P1 B: hold category_suspicious: no such finding",
    ]


def test_decision_the_page_refused_is_a_difference():
    differences, sent = decided([HOLD], FOUND, status=409)
    assert (differences, sent) == (["P1 B: hold image_mismatch: answered 409"], [("2", "hold")])


def event(product_id: str, name: str, actor: str = "anna", finding: str = "image_mismatch"):
    return {
        "partner_id": "P1",
        "product_id": product_id,
        "finding": finding,
        "event": name,
        "actor": actor,
    }


WANTED = [{k: v for k, v in event("B", "confirmed").items() if k != "actor"}]


def test_events_of_workflows_are_not_decisions():
    events = [event("B", "created", "model"), event("B", "confirmed"), event("B", "held", "rules")]
    assert scenario.event_differences(WANTED, events) == []


def test_missing_and_unexpected_reviewer_events_are_differences():
    assert scenario.event_differences(WANTED, [event("A", "dismissed")]) == [
        "P1 B image_mismatch confirmed: event not written by a reviewer",
        "P1 A image_mismatch dismissed: event not expected",
    ]


def test_decision_made_twice_is_one_event_too_many():
    events = [event("B", "confirmed"), event("B", "confirmed")]
    assert scenario.event_differences(WANTED, events) == [
        "P1 B image_mismatch confirmed: event not expected"
    ]


def mail(to: str, attachments: int = 1, subject: str = "List") -> dict:
    return {"to": [to], "subject": subject, "attachments": attachments, "created": ""}


LISTS = [
    {"to": "a@partner.example", "subject": "List", "attachments": 1},
    {"to": "b@partner.example", "subject": "List", "attachments": 1},
]


def test_expected_mails_were_sent():
    mails = [mail("b@partner.example"), mail("a@partner.example")]
    assert scenario.mail_differences(LISTS, mails) == []


def test_missing_unexpected_and_bare_mails_are_differences():
    mails = [mail("a@partner.example", attachments=0), mail("manager@shop.example", 0)]
    assert sorted(scenario.mail_differences(LISTS, mails)) == [
        'a@partner.example: e-mail "List" with 0 attachments not expected',
        'a@partner.example: e-mail "List" with 1 attachments not sent',
        'b@partner.example: e-mail "List" with 1 attachments not sent',
        'manager@shop.example: e-mail "List" with 0 attachments not expected',
    ]


def test_mail_with_another_subject_is_not_the_expected_one():
    mails = [mail("a@partner.example"), mail("b@partner.example", subject="Other")]
    assert sorted(scenario.mail_differences(LISTS, mails)) == [
        'b@partner.example: e-mail "List" with 1 attachments not sent',
        'b@partner.example: e-mail "Other" with 1 attachments not expected',
    ]


def test_step_without_mails_expects_none():
    assert scenario.mail_differences([], [mail("a@partner.example")]) == [
        'a@partner.example: e-mail "List" with 1 attachments not expected'
    ]


def test_finding_held_by_a_reviewer_must_name_them():
    want = [{"partner_id": "P1", "product_id": "B", "type": "image_mismatch"}]
    named = [{**finding(1, "B", "sent_to_partner"), "created_at": "t1", "decided_by": "anna"}]
    cleared = [{**named[0], "decided_by": ""}]
    assert scenario.holder_differences(want, named) == []
    assert scenario.holder_differences(want, cleared) == [
        "P1 B: image_mismatch does not name the reviewer who held it"
    ]
    assert scenario.holder_differences(want, []) == scenario.holder_differences(want, cleared)


def sent(row_id: int, state: str, updated_at: str = "2026-11-27T07:00:00Z") -> dict:
    return {**finding(row_id, "B", state), "updated_at": updated_at}


def test_waiving_and_undoing_keep_the_time_of_sending():
    then = [sent(1, "sent_to_partner")]
    assert scenario.sending_differences(then, [sent(1, "waived")]) == []
    assert scenario.sending_differences(then, [sent(1, "sent_to_partner")]) == []


def test_changed_time_of_sending_is_a_difference():
    then = [sent(1, "sent_to_partner")]
    [difference] = scenario.sending_differences(then, [sent(1, "waived", "2026-11-27T09:00:00Z")])
    assert difference == (
        "P1 B: image_mismatch was sent at 2026-11-27T07:00:00Z, now says 2026-11-27T09:00:00Z"
    )


def test_findings_that_were_not_or_are_no_longer_with_the_partner_may_change():
    then = [sent(1, "confirmed"), sent(2, "sent_to_partner")]
    now = [sent(1, "sent_to_partner", "later"), sent(2, "resolved", "later"), sent(3, "waived")]
    assert scenario.sending_differences(then, now) == []


def test_latest_snapshot_of_a_step_is_read(tmp_path):
    (tmp_path / "20261127T100000Z-3-partner-lists.json").write_text('{"step": "old"}')
    (tmp_path / "20261127T110000Z-3-partner-lists.json").write_text('{"step": "new"}')
    (tmp_path / "20261127T120000Z-2-decisions.json").write_text('{"step": "other"}')
    assert scenario.latest_snapshot(tmp_path, "3-partner-lists") == {"step": "new"}
    with pytest.raises(SystemExit, match="no snapshot of 5-undo"):
        scenario.latest_snapshot(tmp_path, "5-undo")


def test_execution_data_is_read_back_from_its_flat_form():
    flat = [
        {"resultData": "1"},
        {"runData": "2", "count": 3},
        ["4", "4"],
        "unused",
        {"name": "5"},
        "x",
    ]
    data = scenario.unflatted(flat)
    assert data == {"resultData": {"runData": [{"name": "x"}, {"name": "x"}], "count": 3}}


class FakeN8n:
    """Answers the calls that run the KPI page's nodes, and records them."""

    def __init__(self, status: str = "success"):
        self.calls = []
        figures = {"current": {"pulls": 2}}
        run = [{"data": {"main": [[{"json": figures}]]}}]
        self.execution = {"finished": status == "success", "status": status, "data": json.dumps(
            [{"resultData": "1"}, {"runData": "2"}, {"Numbers": "3"}, ["4"], {"data": "5"},
             {"main": "6"}, ["7"], ["8"], {"json": "9"}, {"current": "10"}, {"pulls": 2}]
        )}  # fmt: skip
        assert scenario.unflatted(json.loads(self.execution["data"]))["resultData"]["runData"] == {
            "Numbers": run
        }

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        self.calls.append((method, path, body))
        if path == "/rest/workflows":
            return {"id": "w1", **body}
        if path.endswith("/run"):
            return {"executionId": "e1"}
        return self.execution if path.startswith("/rest/executions/") else {}


def test_kpi_figures_come_from_the_pages_nodes_without_the_web_page():
    n8n = FakeN8n()
    figures = scenario.page_data(n8n, "p1", scenario.KPI_PAGE, wait=lambda _: None)
    assert figures == [{"current": {"pulls": 2}}]
    created = n8n.calls[0][2]
    names = [node["name"] for node in created["nodes"]]
    assert names[0] == "Start" and "Numbers" in names and "Settings" in names
    assert not {"KPI page", "Build page", "Respond"} & set(names)
    assert created["connections"]["Start"]["main"][0][0]["node"] == "Settings"
    assert "Numbers" not in created["connections"]
    assert [(method, path) for method, path, _ in n8n.calls[-2:]] == [
        ("POST", "/rest/workflows/w1/archive"),
        ("DELETE", "/rest/workflows/w1"),
    ]


def test_history_rows_come_from_its_nodes_before_texts_and_images():
    file, node, around = scenario.HISTORY_PAGE
    page = json.loads(file.read_text())
    names = [n["name"] for n in page["nodes"]]
    assert node in names and set(around) <= set(names)
    assert names.index(node) < min(names.index(n) for n in around[1:])


ROW = {
    "partner_id": "P1",
    "product_id": "A",
    "type": "image_mismatch",
    "found_by": "model",
    "partner_told": "yes",
    "correction": "waiting",
    "product_now": "held",
    "action": "waive",
}


def test_history_rows_must_be_the_expected_ones():
    shown = [{**ROW, "finding_id": "2", "decided_at": "t"}]
    assert scenario.history_differences([ROW], shown) == []
    assert scenario.history_differences([ROW], [{"list": {"total": 0}}]) == [
        "history: P1 | A | image_mismatch | model | yes | waiting | held | waive not listed"
    ]
    assert scenario.history_differences([], shown) == [
        "history: P1 | A | image_mismatch | model | yes | waiting | held | waive not expected"
    ]
    published = [{**shown[0], "product_now": "published", "action": "undo"}]
    assert len(scenario.history_differences([ROW], published)) == 2


def test_kpi_figures_that_differ_are_named():
    figures = {"current": {"pulls": 2, "sent": 3}, "previous": {"pulls": 9}}
    assert scenario.kpi_differences({"pulls": 2, "sent": 3}, figures) == []
    assert scenario.kpi_differences({"pulls": 1, "waived": 0}, figures) == [
        "KPI pulls: expected 1, got 2",
        "KPI waived: expected 0, got None",
    ]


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


def test_each_step_sends_the_decisions_its_events_name():
    made = {"hold": "confirmed", "waive": "waived", "undo": "decision_undone"}
    earlier = []
    for path in sorted(Path("data/scenario").glob("*.json")):
        step = json.loads(path.read_text())
        events = step.get("reviewer_events", [])
        new = [e for e in events if e not in earlier and e["finding"]]
        sent = [
            (d["product_id"], d["type"], made[d["decision"]]) for d in step.get("decisions", [])
        ]
        assert [(e["product_id"], e["finding"], e["event"]) for e in new] == sent, path
        earlier = events


def test_expected_outcomes_of_the_steps_add_up():
    for path in Path("data/scenario").glob("*.json"):
        expected = json.loads(path.read_text())["run"]
        assert expected["pulled"] == sum(expected[outcome] for outcome in scenario.OUTCOMES), path
