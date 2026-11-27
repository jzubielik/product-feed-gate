import json
from functools import partial

import pytest
from n8n_code import run_node

run_node = partial(run_node, "model-usage")

CALL = {
    "task": "category_check",
    "product": {"partner_id": "P1", "product_id": "X", "content_hash": "h"},
    "run_id": "r1",
    "prompt_version": "1",
    "execution_id": 23,
    "status": "ok",
    "result": {"category_verdict": "suspicious"},
}


def model_run(prompt: int, completion: int, model: str = "grok-4.3") -> dict:
    usage = {"promptTokens": prompt, "completionTokens": completion}
    return {
        "executionTime": 1500,
        "data": {"ai_languageModel": [[{"json": {"tokenUsage": usage}}]]},
        "metadata": {"tracing": {"gen_ai.request.model": model}},
    }


def usage(runs: list | None, call: dict = CALL) -> dict:
    execution = {} if runs is None else {"data": {"resultData": {"runData": {"Model": runs}}}}
    nodes = {"When called by another workflow": [{"json": call}]}
    return run_node("Usage", nodes, [{"json": execution}])[0]["json"]


def test_tokens_and_cost_of_one_call():
    row = usage([model_run(1_000_000, 100_000)])
    assert (row["input_tokens"], row["output_tokens"]) == (1_000_000, 100_000)
    assert row["cost_usd"] == pytest.approx(1.25 + 0.25)
    assert (row["model"], row["prompt_version"], row["execution_id"]) == ("grok-4.3", "1", "23")
    assert (row["partner_id"], row["product_id"], row["content_hash"]) == ("P1", "X", "h")
    assert (row["task"], row["status"], row["verdict"], row["run_id"]) == (
        "category_check",
        "ok",
        "suspicious",
        "r1",
    )
    assert row["created_at"]


def test_description_is_recorded_with_the_kind_it_saw():
    result = {"kind": "swim briefs", "colour": "red", "description": "Red swim briefs."}
    row = usage([model_run(900, 100)], {**CALL, "task": "image_description", "result": result})
    assert (row["task"], row["verdict"]) == ("image_description", "swim briefs")


def test_whole_answer_is_kept_also_when_nothing_was_found():
    answer = {"category_verdict": "ok", "reason": "Same kind.", "confidence": 0.9}
    row = usage([model_run(100, 10)], {**CALL, "result": answer})
    assert json.loads(row["answer"]) == answer
    assert row["duration_ms"] == 1500


@pytest.mark.parametrize(
    ("fields", "kept"),
    [
        ({"status": "invalid_response", "result": None, "answer": "{"}, "{"),
        ({"status": "failed", "result": None, "error": "timeout"}, "timeout"),
        ({"status": "failed", "result": None}, None),
    ],
)
def test_call_without_a_result_keeps_what_came_back(fields, kept):
    assert json.loads(usage([], {**CALL, **fields})["answer"]) == kept


def test_several_model_runs_are_summed():
    row = usage([model_run(100, 10), model_run(200, 20)])
    assert (row["input_tokens"], row["output_tokens"]) == (300, 30)
    assert row["duration_ms"] == 3000


def test_unknown_model_has_no_cost():
    assert usage([model_run(100, 10, model="other")])["cost_usd"] is None


@pytest.mark.parametrize("runs", [[], None])
def test_call_that_never_reached_the_model_costs_nothing(runs):
    failed = {**CALL, "status": "failed", "result": None}
    row = usage(runs, failed)
    assert (row["input_tokens"], row["output_tokens"], row["verdict"]) == (0, 0, "")
    assert row["cost_usd"] == 0
    assert row["status"] == "failed"


@pytest.mark.parametrize(
    ("result", "verdict"),
    [
        ({"image_verdict": "mismatch"}, "mismatch"),
        ({"suggested_category": "A > B"}, "A > B"),
    ],
)
def test_verdict_is_the_answer_of_the_task(result, verdict):
    assert usage([model_run(1, 1)], {**CALL, "result": result})["verdict"] == verdict
