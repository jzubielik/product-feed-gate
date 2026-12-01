from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "kpi-page")

HOUR = 3600000
NOW = "2026-11-27T12:00:00.000Z"


def run(started_at: str, **counts) -> dict:
    zeros = dict.fromkeys(
        ["unchanged", "held_by_rules", "held_by_model", "accepted", "check_failed"], 0
    )
    return {"started_at": started_at, **zeros, **counts}


def event(at: str, event_: str, product: str = "", finding: str = "", actor: str = "anna") -> dict:
    return {
        "at": at,
        "entity": "finding" if finding else "product",
        "partner_id": "P",
        "product_id": product,
        "content_hash": f"h-{product}",
        "finding": finding,
        "event": event_,
        "actor": actor,
    }


def finding(product: str, type_: str, state: str, created_at: str, decided_at: str = "", **fields):
    return {
        "partner_id": "P",
        "product_id": product,
        "content_hash": f"h-{product}",
        "type": type_,
        "source": "model",
        "state": state,
        "created_at": created_at,
        "decided_by": "anna" if decided_at else "",
        "decided_at": decided_at,
        **fields,
    }


def call(product: str, task: str, version: str, cost: float, created_at: str) -> dict:
    return {
        "partner_id": "P",
        "product_id": product,
        "content_hash": f"h-{product}",
        "task": task,
        "prompt_version": version,
        "cost_usd": cost,
        "created_at": created_at,
    }


RUNS = [
    run("2026-11-26T08:00:00Z", accepted=6, held_by_model=3, held_by_rules=1, unchanged=2,
        check_failed=1),
    run("2026-11-27T09:00:00Z", accepted=2),
    run("2026-11-15T08:00:00Z", accepted=1, held_by_model=1),
    run("2026-10-10T08:00:00Z", accepted=4, held_by_model=4),
]  # fmt: skip
FINDINGS = [
    finding("1", "image_mismatch", "sent_to_partner", "2026-11-26T08:00:00Z",
            "2026-11-26T10:00:00Z"),
    finding("2", "category_suspicious", "dismissed", "2026-11-26T08:00:00Z",
            "2026-11-26T11:00:00Z"),
    finding("3", "image_mismatch", "resolved", "2026-11-25T08:00:00Z", "2026-11-27T08:00:00Z"),
    finding("4", "ean_invalid", "superseded", "2026-11-24T06:00:00Z", source="rule"),
    finding("5", "image_mismatch", "needs_review", "2026-11-26T08:00:00Z"),
    finding("6", "image_mismatch", "dismissed", "2026-11-15T08:00:00Z", "2026-11-15T09:00:00Z"),
]  # fmt: skip
EVENTS = [
    event("2026-11-26T10:00:00Z", "confirmed", "1", "image_mismatch"),
    event("2026-11-26T11:00:00Z", "dismissed", "2", "category_suspicious"),
    event("2026-11-26T13:00:00Z", "returned_to_review", "8", "image_mismatch"),
    event("2026-11-27T07:00:00Z", "sent_to_partner", "1", "image_mismatch", actor="partner-lists"),
    # Told on the 25th, corrected two days later.
    event("2026-11-25T09:00:00Z", "sent_to_partner", "3", "image_mismatch", actor="partner-lists"),
    event("2026-11-27T09:00:00Z", "resolved", "3", "image_mismatch", actor="intake"),
    # Told on the 24th, the correction was still wrong.
    event("2026-11-24T07:00:00Z", "sent_to_partner", "4", "ean_invalid", actor="partner-lists"),
    event("2026-11-26T07:00:00Z", "superseded", "4", "ean_invalid", actor="intake"),
    # Closed by a new version before the partner was told.
    event("2026-11-26T07:00:00Z", "resolved", "5", "image_mismatch", actor="intake"),
    event("2026-11-26T08:00:00Z", "created", "1", "image_mismatch", actor="model"),
    event("2026-11-26T08:00:00Z", "created", "5", "image_mismatch", actor="model"),
    event("2026-11-26T08:00:00Z", "created", "2", "category_suspicious", actor="model"),
    event("2026-11-26T08:00:00Z", "created", "9", "field_missing:description", actor="rules"),
    event("2026-11-26T08:00:00Z", "created", "10", "field_missing:brand", actor="rules"),
    event("2026-11-26T08:00:00Z", "held", "9", actor="rules"),
    event("2026-11-27T08:00:00Z", "confirmed", "3", "image_mismatch"),
    event("2026-11-15T09:00:00Z", "dismissed", "6", "image_mismatch"),
]
CALLS = [
    call("1", "image_text_match", "1", 0.002, "2026-11-26T08:00:00Z"),
    call("3", "image_text_match", "1", 0.002, "2026-11-25T08:00:00Z"),
    call("2", "category_check", "S", 0.001, "2026-11-26T08:00:00Z"),
    call("9", "category_check", "S", 0.001, "2026-11-26T08:00:00Z"),
    call("6", "image_text_match", "1", 0.005, "2026-11-15T08:00:00Z"),
]


def numbers(days: int = 7, runs=RUNS, findings=FINDINGS, events=EVENTS, calls=CALLS) -> dict:
    def table(rows):
        return [{"json": {"id": n, **row}} for n, row in enumerate(rows, 1)] or [{"json": {}}]

    nodes = {
        "Settings": [{"json": {"now": NOW, "days": days, "minutes_per_product": 5}}],
        "Read runs": table(runs),
        "Read model calls": table(calls),
        "Read events": table(events),
        "Read findings": table(findings),
    }
    return run_node("Numbers", nodes, [])[0]["json"]


def test_period_is_whole_days_up_to_now_and_the_days_before_it():
    result = numbers()
    assert result["current"]["from"] == "2026-11-21T00:00:00.000Z"
    assert result["previous"]["from"] == "2026-11-14T00:00:00.000Z"
    assert result["previous"]["to"] == result["current"]["from"]
    assert [d["from"][:10] for d in result["days"]] == [f"2026-11-{n}" for n in range(21, 28)]


def test_outcomes_of_checked_products_come_from_the_runs():
    now = numbers()["current"]
    assert (now["pulls"], now["checked"], now["unchanged"]) == (2, 12, 2)
    assert (now["accepted"], now["held_by_model"], now["held_by_rules"]) == (8, 3, 1)
    assert now["accepted_share"] == pytest.approx(8 / 12)
    assert (now["by_model"], now["check_failed"]) == (11, 1)
    assert now["check_failed_share"] == pytest.approx(1 / 11)


def test_time_not_needed_is_accepted_products_times_the_assumed_minutes():
    assert numbers()["current"]["hours_not_needed"] == pytest.approx(8 * 5 / 60)


def test_decisions_are_what_people_decided_not_what_workflows_did():
    assert numbers()["current"]["decisions"] == 3


def test_dismissed_suspicions_count_only_the_models_findings_decided_in_the_period():
    now = numbers()["current"]
    assert (now["suspicions_decided"], now["suspicions_dismissed"]) == (3, 1)
    assert now["dismissed_share"] == pytest.approx(1 / 3)


DAY = "2026-11-26T"
SUSPICION = finding("1", "image_mismatch", "needs_review", DAY + "08:00:00Z")


def story(*steps: tuple[str, str]) -> dict:
    """Figures after a reviewer's actions on one suspicion, each as (hour, event)."""
    events = [event(f"{DAY}{hour}:00:00Z", name, "1", "image_mismatch") for hour, name in steps]
    return numbers(findings=[SUSPICION], events=events, runs=[], calls=[])["current"]


def verdict(now: dict) -> tuple:
    return now["suspicions_decided"], now["suspicions_dismissed"]


@pytest.mark.parametrize(
    ("steps", "decided_dismissed", "hours_to_decision"),
    [
        ([("10", "confirmed")], (1, 0), 2),
        ([("10", "dismissed")], (1, 1), 2),
        ([("10", "confirmed"), ("11", "returned_to_review")], (0, 0), None),
        ([("10", "dismissed"), ("11", "returned_to_review")], (0, 0), None),
        # Cancelled and decided again: the second verdict is the one that stands.
        ([("10", "confirmed"), ("11", "returned_to_review"), ("12", "dismissed")], (1, 1), 4),
        ([("10", "dismissed"), ("11", "returned_to_review"), ("12", "confirmed")], (1, 0), 4),
        # The verdict cancelled was given before the events that were read.
        ([("10", "returned_to_review")], (0, 0), None),
        ([("10", "returned_to_review"), ("11", "confirmed")], (1, 0), 3),
    ],
)
def test_verdict_on_a_suspicion_is_the_last_one_that_stands(
    steps, decided_dismissed, hours_to_decision
):
    now = story(*steps)
    assert verdict(now) == decided_dismissed
    assert now["to_decision_median_ms"] == (hours_to_decision and hours_to_decision * HOUR)


def test_decisions_count_the_ones_cancelled_later_and_not_the_cancelling():
    now = story(("10", "confirmed"), ("11", "returned_to_review"), ("12", "dismissed"))
    assert now["decisions"] == 2


def test_verdict_counts_in_the_period_it_was_given_in():
    events = [event("2026-11-15T09:00:00Z", "confirmed", "1", "image_mismatch")]
    result = numbers(findings=[SUSPICION], events=events, runs=[], calls=[])
    assert (result["current"]["suspicions_decided"], result["previous"]["suspicions_decided"]) == (
        0,
        1,
    )


def test_decision_on_a_finding_of_another_version_is_its_own():
    events = [
        event(DAY + "10:00:00Z", "dismissed", "1", "image_mismatch"),
        {
            **event(DAY + "11:00:00Z", "returned_to_review", "1", "image_mismatch"),
            "content_hash": "v2",
        },
    ]
    now = numbers(findings=[SUSPICION], events=events, runs=[], calls=[])["current"]
    assert verdict(now) == (1, 1)


def test_time_to_decision_is_the_median_with_the_longest_beside_it():
    now = numbers()["current"]
    assert now["to_decision_median_ms"] == 3 * HOUR
    assert now["to_decision_longest_ms"] == 48 * HOUR


def test_a_correction_is_a_new_version_of_a_finding_the_partner_was_told_about():
    now = numbers()["current"]
    assert (now["corrections"], now["still_wrong"]) == (2, 1)
    assert now["still_wrong_share"] == 0.5
    assert now["to_correction_median_ms"] == 48 * HOUR


def test_findings_sent_are_the_ones_partners_were_told_about():
    assert numbers()["current"]["sent"] == 3


def test_cost_is_summed_and_set_against_products_the_model_checked():
    now = numbers()["current"]
    assert now["cost_usd"] == pytest.approx(0.006)
    assert now["cost_per_1000_usd"] == pytest.approx(0.006 / 11 * 1000)


def test_previous_period_has_its_own_figures():
    before = numbers()["previous"]
    assert (before["checked"], before["accepted_share"]) == (2, 0.5)
    assert (before["suspicions_decided"], before["suspicions_dismissed"]) == (1, 1)
    assert before["cost_usd"] == pytest.approx(0.005)


def test_findings_are_counted_by_type_with_missing_fields_as_one():
    assert [(d["type"], d["source"], d["count"]) for d in numbers()["defects"]] == [
        ("field_missing", "rule", 2),
        ("image_mismatch", "model", 2),
        ("category_suspicious", "model", 1),
    ]


def test_suspicions_reviewers_dismissed_are_counted_by_type():
    dismissed = {d["type"]: d["dismissed"] for d in numbers()["defects"]}
    assert dismissed == {"field_missing": 0, "image_mismatch": 0, "category_suspicious": 1}


FAILED_CHECK = finding("1", "model_unavailable", "dismissed", DAY + "08:00:00Z", DAY + "10:00:00Z")
FAILED_CHECK_EVENTS = [
    event(DAY + "08:00:00Z", "created", "1", "model_unavailable", actor="model"),
    event(DAY + "10:00:00Z", "dismissed", "1", "model_unavailable"),
]


def test_dismissing_a_check_that_did_not_run_overrules_no_suspicion():
    result = numbers(findings=[FAILED_CHECK], events=FAILED_CHECK_EVENTS, runs=[], calls=[])
    now = result["current"]
    assert (now["decisions"], now["suspicions_decided"], now["suspicions_dismissed"]) == (1, 0, 0)
    [row] = result["defects"]
    assert (row["type"], row["count"], row["dismissed"]) == ("model_unavailable", 1, 0)
    assert row["source"] == "check failed"


def test_failed_calls_are_counted_for_each_check_and_version():
    calls = [
        {**call("1", "image_description", "2", 0, DAY + "08:00:00Z"), "status": "failed"},
        {**call("2", "image_description", "2", 0.002, DAY + "08:00:00Z"), "status": "ok"},
        {**call("1", "category_check", "2", 0.001, DAY + "08:00:00Z"), "status": "ok"},
    ]
    category, image = numbers(findings=[], events=[], runs=[], calls=calls)["versions"]
    assert (category["calls"], category["failed_calls"]) == (1, 0)
    assert (image["calls"], image["failed_calls"]) == (2, 1)


def test_suspicion_found_before_these_days_and_dismissed_in_them_is_listed():
    events = [event(DAY + "10:00:00Z", "dismissed", "1", "image_mismatch")]
    [row] = numbers(findings=[SUSPICION], events=events, runs=[], calls=[])["defects"]
    assert (row["source"], row["count"], row["dismissed"]) == ("model", 0, 1)


def test_dismissal_that_was_cancelled_is_not_counted():
    events = [
        event(DAY + "08:00:00Z", "created", "1", "image_mismatch", actor="model"),
        event(DAY + "10:00:00Z", "dismissed", "1", "image_mismatch"),
        event(DAY + "11:00:00Z", "returned_to_review", "1", "image_mismatch"),
    ]
    [row] = numbers(findings=[SUSPICION], events=events, runs=[], calls=[])["defects"]
    assert (row["count"], row["dismissed"]) == (1, 0)


def test_each_check_and_version_has_its_cost_and_its_suspicions():
    category, image = numbers()["versions"]
    assert (category["task"], category["prompt_version"], category["calls"]) == (
        "category_check",
        "S",
        2,
    )
    assert category["cost_per_1000_usd"] == pytest.approx(1.0)
    assert (category["suspicions_decided"], category["suspicions_dismissed"]) == (1, 1)
    assert (image["task"], image["calls"]) == ("image_text_match", 2)
    assert image["cost_per_1000_usd"] == pytest.approx(2.0)
    assert (image["suspicions_decided"], image["dismissed_share"]) == (2, 0)


LANGUAGE_CALLS = [
    call("1", "image_text_match", "3", 0.002, DAY + "08:00:00Z"),
    call("2", "image_text_match", "3", 0.002, DAY + "08:00:00Z"),
]
LANGUAGE_FINDINGS = [
    finding("1", "image_mismatch", "confirmed", DAY + "08:00:00Z", DAY + "10:00:00Z"),
    finding("2", "language_mismatch", "dismissed", DAY + "08:00:00Z", DAY + "10:00:00Z"),
]
LANGUAGE_EVENTS = [
    event(DAY + "10:00:00Z", "confirmed", "1", "image_mismatch"),
    event(DAY + "10:00:00Z", "dismissed", "2", "language_mismatch"),
]


def language_numbers(calls: list = LANGUAGE_CALLS) -> dict:
    return numbers(findings=LANGUAGE_FINDINGS, events=LANGUAGE_EVENTS, runs=[], calls=calls)


def test_language_is_a_check_of_its_own_in_the_call_that_compares_the_image():
    image, language = language_numbers()["versions"]
    assert (image["task"], image["calls"]) == ("image_text_match", 2)
    assert (image["suspicions_decided"], image["suspicions_dismissed"]) == (1, 0)
    assert (language["task"], language["prompt_version"]) == ("text_language", "3")
    assert (language["suspicions_decided"], language["suspicions_dismissed"]) == (1, 1)
    # Its calls and their cost are those of the image comparison, not counted twice.
    assert (language["calls"], language["failed_calls"], language["cost_per_1000_usd"]) == (
        None,
        None,
        None,
    )


def test_language_is_not_a_check_before_the_version_that_asked_for_it():
    calls = [call("1", "image_text_match", "2", 0.002, DAY + "08:00:00Z")]
    assert [v["task"] for v in language_numbers(calls)["versions"]] == ["image_text_match"]


def test_page_says_the_language_shares_the_call_of_the_image():
    html = run_node("Build page", {}, [{"json": language_numbers()}])[0]["json"]["html"]
    shared = '<td class="shared" colspan="2">Shared with Image against text</td>'
    assert f"<td>Description language</td><td>3</td><td>1</td><td>100%</td>{shared}" in html


def test_language_asked_in_a_call_of_its_own_has_its_calls_and_cost():
    calls = [
        call("1", "image_text_match", "7", 0.002, DAY + "08:00:00Z"),
        call("2", "image_text_match", "7", 0.002, DAY + "08:00:00Z"),
        call("2", "description_language", "7", 0.001, DAY + "08:00:00Z"),
    ]
    result = language_numbers(calls)
    language, image, text = result["versions"]
    assert (language["task"], language["calls"]) == ("description_language", 1)
    assert language["cost_per_1000_usd"] == pytest.approx(1.0)
    assert (language["suspicions_decided"], language["suspicions_dismissed"]) == (1, 1)
    assert (image["task"], image["suspicions_decided"]) == ("image_text_match", 1)
    # The same version asks in the image comparison whether the description is about one product.
    assert (text["task"], text["calls"], text["suspicions_decided"]) == (
        "text_consistency",
        None,
        0,
    )
    html = run_node("Build page", {}, [{"json": result}])[0]["json"]["html"]
    assert "<td>Description language</td><td>7</td><td>1</td><td>100%</td><td>0 of 1</td>" in html


def test_description_against_name_is_a_check_of_its_own_in_the_call_that_compares_the_image():
    calls = [call("1", "image_text_match", "7", 0.002, DAY + "08:00:00Z")]
    findings = [
        finding("1", "text_contradiction", "dismissed", DAY + "08:00:00Z", DAY + "10:00:00Z")
    ]
    events = [event(DAY + "10:00:00Z", "dismissed", "1", "text_contradiction")]
    result = numbers(findings=findings, events=events, runs=[], calls=calls)
    image, text = result["versions"]
    assert (image["task"], image["calls"], image["suspicions_decided"]) == (
        "image_text_match",
        1,
        0,
    )
    assert (text["task"], text["calls"]) == ("text_consistency", None)
    assert (text["suspicions_decided"], text["suspicions_dismissed"]) == (1, 1)
    html = run_node("Build page", {}, [{"json": result}])[0]["json"]["html"]
    shared = '<td class="shared" colspan="2">Shared with Image against text</td>'
    assert f"<td>Description against name</td><td>7</td><td>1</td><td>100%</td>{shared}" in html
    assert "Description is partly about a different product" in html


def test_safety_information_check_is_a_check_of_its_own():
    calls = [call("1", "safety_info_check", "4", 0.001, DAY + "08:00:00Z")]
    findings = [
        finding("1", "safety_info_doubtful", "dismissed", DAY + "08:00:00Z", DAY + "10:00:00Z"),
        {**finding("2", "safety_info_missing", "confirmed", DAY + "08:00:00Z"), "source": "rule"},
    ]
    events = [
        event(DAY + "08:00:00Z", "created", "2", "safety_info_missing", actor="intake"),
        event(DAY + "10:00:00Z", "dismissed", "1", "safety_info_doubtful"),
    ]
    result = numbers(findings=findings, events=events, runs=[], calls=calls)
    [row] = result["versions"]
    assert (row["task"], row["calls"], row["suspicions_decided"]) == ("safety_info_check", 1, 1)
    html = run_node("Build page", {}, [{"json": result}])[0]["json"]["html"]
    assert "<td>Safety information</td><td>4</td>" in html
    assert "Product safety information looks wrong" in html
    assert "Product safety information missing" in html


def test_days_and_months_are_figures_of_their_own_span():
    result = numbers()
    assert [d["checked"] for d in result["days"]] == [0, 0, 0, 0, 0, 10, 2]
    assert [(m["from"][:7], m["checked"], m["so_far"]) for m in result["months"]] == [
        ("2026-11", 14, True),
        ("2026-10", 8, False),
        ("2026-09", 0, False),
    ]


def test_thirty_days_reach_back_further():
    result = numbers(days=30)
    assert result["current"]["from"] == "2026-10-29T00:00:00.000Z"
    assert result["current"]["checked"] == 14
    assert len(result["days"]) == 30


def test_nothing_recorded_gives_no_shares_and_no_times():
    result = numbers(runs=[], findings=[], events=[], calls=[])
    now = result["current"]
    assert (now["checked"], now["decisions"], now["cost_usd"]) == (0, 0, 0)
    assert now["accepted_share"] is None
    assert now["dismissed_share"] is None
    assert now["to_decision_median_ms"] is None
    assert now["cost_per_1000_usd"] is None
    assert (result["defects"], result["versions"]) == ([], [])


def page(**tables) -> str:
    return run_node("Build page", {}, [{"json": numbers(**tables)}])[0]["json"]["html"]


def test_page_leads_with_the_share_accepted_and_its_change():
    html = page()
    assert "<b>67%</b>" in html
    assert '<i class="up">▲ 17 points</i> from 50%' in html
    assert 'title="Held by the model: 3 of 12">25% · 3</div>' in html
    assert "<b>12</b> products checked in 2 pulls · 2 more pulled unchanged" in html


def test_page_states_the_assumption_behind_the_hours():
    html = page()
    assert "<b>0.7 h</b>" in html
    assert "assumes 5 min per product" in html


def test_page_shows_times_as_hours_or_days():
    html = page()
    assert "<b>3 h</b>" in html
    assert 'longest <b class="inline">2 d</b>' in html


def test_page_says_the_cost_is_counted_at_list_prices():
    assert '<span class="assumed">at list prices</span>' in page()


def test_page_keeps_cents_of_a_small_cost_readable():
    html = page()
    assert "<b>$0.006</b>" in html
    assert "$0.545 per 1,000 products checked by the model" in html


def test_page_names_findings_and_checks_in_plain_words():
    html = page()
    assert 'Missing field<span class="src">rule</span>' in html
    assert (
        "<td>Image against text</td><td>1</td><td>2</td><td>0%</td><td>0 of 2</td><td>$2.00</td>"
        in html
    )


def test_page_says_what_reviewers_dismissed_only_where_they_did():
    html = page()
    assert '<span class="src">model</span><small class="over">1 dismissed</small></span>' in html
    assert html.count('<small class="over">') == 1
    assert 'Missing field<span class="src">rule</span></span>' in html
    assert "a day, cancelled ones included" in html
    for gone in ("Published", "published", "undone"):
        assert gone not in html


def test_page_escapes_what_the_tables_hold():
    calls = [call("1", "image_text_match", "<b>", 0.002, "2026-11-26T08:00:00Z")]
    assert "<td>&lt;b&gt;</td>" in page(calls=calls)


def test_page_with_nothing_recorded_says_so():
    html = page(runs=[], findings=[], events=[], calls=[])
    assert "No product was checked in these days." in html
    assert "Nothing was found in these days." in html
    assert "The model was not called in these days." in html
    assert "<b>0 h</b>" in html
    assert ">2</text>" in html and ">1</text>" in html


def test_period_switch_marks_the_one_shown():
    assert '<a class="on" href="/webhook/kpi?days=30">30 days</a>' in page(days=30)
