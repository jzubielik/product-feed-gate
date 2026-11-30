import json
from collections import Counter
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pytest

from product_feed_gate import scenario

EXPECTED = [
    {"partner_id": "P1", "product_id": "A", "held": False, "findings": []},
    {
        "partner_id": "P1",
        "product_id": "B",
        "held": True,
        "findings": [["image_mismatch", "superseded"], ["image_mismatch", "needs_review"]],
    },
]
RUN = {"pulled": 5, "unchanged": 1, "held_by_rules": 1, "held_by_model": 2, "accepted": 1}


def product(product_id: str, partner_id: str = "P1") -> dict:
    return {"partner_id": partner_id, "product_id": product_id}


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


PRODUCTS = [product("A"), product("B")]
FOUND = [finding(1, "B", "superseded", "v1", "2"), finding(2, "B", "needs_review")]


def run(run_id: str = "1", started_at: str = "2026-11-27T08:00:00Z", **changes) -> dict:
    return {"run_id": run_id, "started_at": started_at, **RUN, **changes}


def test_matching_tables_have_no_differences():
    assert scenario.product_differences(EXPECTED, PRODUCTS, FOUND) == []
    assert scenario.supersession_differences(FOUND) == []
    assert scenario.run_differences(RUN, [run()]) == []


def test_product_held_by_a_finding_that_should_not_be_is_named():
    found = [*FOUND, finding(3, "A", "confirmed")]
    [difference] = scenario.product_differences(EXPECTED, PRODUCTS, found)
    assert difference.startswith("P1 A: expected held=False findings=[]")
    assert "got held=True findings=[['image_mismatch', 'confirmed']]" in difference


@pytest.mark.parametrize(
    ("state", "held"),
    [
        ("needs_review", True),
        ("confirmed", True),
        ("sent_to_partner", True),
        ("dismissed", False),
        ("resolved", False),
        ("superseded", False),
    ],
)
def test_product_is_held_as_long_as_one_of_its_findings_holds_it(state, held):
    expected = [{**EXPECTED[0], "held": held, "findings": [["image_mismatch", state]]}]
    assert scenario.product_differences(expected, [product("A")], [finding(1, "A", state)]) == []


def test_missing_product_is_a_difference():
    [difference] = scenario.product_differences(EXPECTED, PRODUCTS[1:], FOUND)
    assert difference == "P1 A: not in products"


def test_unexpected_product_is_a_difference():
    products = [*PRODUCTS, product("C")]
    assert scenario.product_differences(EXPECTED, products, FOUND) == [
        "P1 C: not expected in products"
    ]


def test_same_product_id_of_another_partner_is_another_product():
    products = [*PRODUCTS, product("A", "P2")]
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


def sent(row_id: int, state: str, updated_at: str = "2026-11-27T07:00:00Z") -> dict:
    return {**finding(row_id, "B", state), "updated_at": updated_at}


def test_finding_still_with_the_partner_keeps_the_time_of_sending():
    then = [sent(1, "sent_to_partner")]
    assert scenario.sending_differences(then, [sent(1, "sent_to_partner")]) == []


def test_changed_time_of_sending_is_a_difference():
    then = [sent(1, "sent_to_partner")]
    [difference] = scenario.sending_differences(
        then, [sent(1, "sent_to_partner", "2026-11-27T09:00:00Z")]
    )
    assert difference == (
        "P1 B: image_mismatch was sent at 2026-11-27T07:00:00Z, now says 2026-11-27T09:00:00Z"
    )


def test_findings_that_were_not_or_are_no_longer_with_the_partner_may_change():
    then = [sent(1, "confirmed"), sent(2, "sent_to_partner")]
    now = [sent(1, "sent_to_partner", "later"), sent(2, "resolved", "later")]
    assert scenario.sending_differences(then, now) == []


def test_latest_snapshot_of_a_step_is_read(tmp_path):
    (tmp_path / "20261127T100000Z-3-partner-lists.json").write_text('{"step": "old"}')
    (tmp_path / "20261127T110000Z-3-partner-lists.json").write_text('{"step": "new"}')
    (tmp_path / "20261127T120000Z-2-decisions.json").write_text('{"step": "other"}')
    assert scenario.latest_snapshot(tmp_path, "3-partner-lists") == {"step": "new"}
    with pytest.raises(SystemExit, match="no snapshot of 5-cancel"):
        scenario.latest_snapshot(tmp_path, "5-cancel")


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
    assert not {"KPI page", "Build page"} & set(names)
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
    "status": "dismissed",
    "action": "cancel",
}


def test_history_rows_must_be_the_expected_ones():
    shown = [{**ROW, "finding_id": "2", "decided_at": "t"}]
    assert scenario.history_differences([ROW], shown) == []
    assert scenario.history_differences([ROW], [{"list": {"total": 0}}]) == [
        "history: P1 | A | image_mismatch | model | dismissed | cancel not listed"
    ]
    assert scenario.history_differences([], shown) == [
        "history: P1 | A | image_mismatch | model | dismissed | cancel not expected"
    ]
    back_in_review = [{**shown[0], "status": "confirmed"}]
    assert len(scenario.history_differences([ROW], back_in_review)) == 2


def test_kpi_figures_that_differ_are_named():
    figures = {"current": {"pulls": 2, "sent": 3}, "previous": {"pulls": 9}}
    assert scenario.kpi_differences({"pulls": 2, "sent": 3}, figures) == []
    assert scenario.kpi_differences({"pulls": 1, "decisions": 0}, figures) == [
        "KPI pulls: expected 1, got 2",
        "KPI decisions: expected 0, got None",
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
    made = {"confirm": "confirmed", "dismiss": "dismissed", "cancel": "returned_to_review"}
    named = scenario.REVIEWER_EVENT
    earlier = Counter()
    steps = sorted(
        Path("data/scenario").glob("*.json"), key=lambda path: int(path.stem.split("-")[0])
    )
    for path in steps:
        step = json.loads(path.read_text())
        events = Counter(tuple(e[k] for k in named) for e in step.get("reviewer_events", []))
        new = sorted(e for e in (events - earlier).elements() if e[2])
        sent = sorted(
            (d["partner_id"], d["product_id"], d["type"], made[d["decision"]])
            for d in step.get("decisions", [])
        )
        assert new == sent, path
        earlier = events


def test_expected_outcomes_of_the_steps_add_up():
    for path in Path("data/scenario").glob("*.json"):
        expected = json.loads(path.read_text())["run"]
        assert expected["pulled"] == sum(expected[outcome] for outcome in scenario.OUTCOMES), path


class Tables:
    """Records how the state tables are dropped, created again and filled."""

    def __init__(self):
        self.calls = []

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        self.calls.append((method, path, body))
        if method == "GET":
            return {"data": [{"id": "old", "name": "findings"}] if len(self.calls) == 1 else []}
        return {"id": f"new-{body['name']}"} if "name" in (body or {}) else {}


def test_restoring_puts_every_row_back_under_its_id_without_what_n8n_adds():
    n8n = Tables()
    # The second row is of a snapshot taken when the table still had another column.
    rows = [
        {"id": 2, "createdAt": "c", "updatedAt": "u", "state": "b"},
        {"id": 1, "state": "a", "gone": "x"},
    ]
    scenario.restore(n8n, "p1", {**dict.fromkeys(scenario.STATE, []), "findings": rows})
    assert ("DELETE", "/rest/projects/p1/data-tables/old", None) in n8n.calls
    inserts = [(path, body["data"]) for method, path, body in n8n.calls if path.endswith("/insert")]
    assert inserts == [
        ("/rest/projects/p1/data-tables/new-findings/insert", [{"state": "a"}, {"state": "b"}])
    ]


def test_snapshot_with_a_gap_in_its_ids_cannot_be_restored():
    tables = {**dict.fromkeys(scenario.STATE, []), "findings": [{"id": 1}, {"id": 3}]}
    with pytest.raises(SystemExit, match="findings: the snapshot's rows are not numbered"):
        scenario.restore(Tables(), "p1", tables)


def saved(folder: Path, name: str, taken_at: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(json.dumps({"taken_at": taken_at, "from": folder.name}))


def test_replay_reads_earlier_steps_from_the_run_it_was_restored_from(tmp_path):
    recorded, played = tmp_path / "recorded", tmp_path / "played"
    saved(recorded, "20261127T100000Z-3-partner-lists.json", "2026-11-27T10:00:00+00:00")
    saved(recorded, "20261127T100500Z-6-corrections.json", "2026-11-27T10:05:00+00:00")
    # A later run that is not the one restored from.
    saved(recorded, "20261127T120000Z-3-partner-lists.json", "2026-11-27T12:00:00+00:00")
    saved(played, "20261127T130000Z-3-partner-lists.json", "2026-11-27T13:00:00+00:00")
    saved(played, "20261127T130100Z-8-kpi.json", "2026-11-27T13:01:00+00:00")
    start = scenario.latest_snapshot(recorded, "6-corrections")
    earlier = partial(scenario.recorded_or_played, recorded, played, "6-corrections", start)
    assert earlier("3-partner-lists")["taken_at"] == "2026-11-27T10:00:00+00:00"
    assert earlier("8-kpi")["from"] == "played"
    after_first = partial(scenario.recorded_or_played, recorded, played, "1-first-intake", start)
    assert after_first("3-partner-lists")["from"] == "played"


def expected_product(product_id: str, held: bool) -> dict:
    return {"partner_id": "P1", "product_id": product_id, "held": held, "findings": []}


def listed(*product_ids: str) -> list[dict]:
    return [{"partner_id": "P1", "product_id": p} for p in product_ids]


def test_list_of_accepted_products_is_every_product_that_is_not_held():
    expected = [expected_product("A", False), expected_product("B", True)]
    assert scenario.accepted_differences(expected, listed("A")) == []


def test_held_product_handed_on_and_accepted_one_kept_back_are_named():
    expected = [expected_product("A", False), expected_product("B", True)]
    assert scenario.accepted_differences(expected, listed("B")) == [
        "P1 A: accepted, not in the list of accepted products",
        "P1 B: in the list of accepted products, not expected",
    ]


def test_product_listed_twice_is_named():
    assert scenario.accepted_differences([expected_product("A", False)], listed("A", "A")) == [
        "P1 A: listed twice"
    ]
