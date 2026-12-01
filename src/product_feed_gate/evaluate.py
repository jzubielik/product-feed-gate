"""Scores one intake of an evaluation set against the generator's answer key: which inserted
defects the gate found, which it missed, and what it raised on products without them."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from product_feed_gate import n8n_setup

ANSWER_KEY = Path("out/feed/answer_key.json")
RUNS = Path("out/evaluation")
CHECK_FAILURES = ("model_unavailable", "model_invalid_response")
# What a run keeps of every model call, so that a finding can be traced to the answer behind it.
CALL_FIELDS = (
    "partner_id",
    "product_id",
    "task",
    "status",
    "verdict",
    "answer",
    "prompt_version",
    "execution_id",
    "cost_usd",
    "input_tokens",
    "output_tokens",
)


def kept_calls(calls: list[dict]) -> list[dict]:
    return [{field: call.get(field) for field in CALL_FIELDS} for call in calls]


def _kind(finding: dict) -> str:
    """The finding as the answer key names it: an image mismatch carries its kind."""
    if finding["type"] != "image_mismatch":
        return finding["type"]
    try:
        kind = json.loads(finding["details"]).get("mismatch_type")
    except (ValueError, AttributeError):
        kind = None
    return f"image_mismatch:{kind}"


def _type(expected: str) -> str:
    """The finding type of an expected finding: only an image mismatch adds its kind."""
    return expected.split(":")[0] if expected.startswith("image_mismatch:") else expected


def score(answers: list[dict], findings: list[dict]) -> dict:
    found_on: dict[tuple, list[dict]] = {}
    for f in findings:
        found_on.setdefault((f["partner_id"], f["product_id"]), []).append(f)

    checks: dict[str, Counter] = {}
    false_alarms: Counter = Counter()
    false_alarm_products = check_failed = 0
    for a in answers:
        expected = a["expected_finding"]
        raised = found_on.get((a["partner_id"], a["product_id"]), [])
        check_failed += sum(f["type"] in CHECK_FAILURES for f in raised)
        if expected:
            c = checks.setdefault(expected, Counter())
            c["inserted"] += 1
            kinds = {_kind(f) for f in raised}
            types = {f["type"] for f in raised}
            if expected in kinds:
                c["found"] += 1
            elif _type(expected) in types:
                c["found_as_other_kind"] += 1
            else:
                c["missed"] += 1
        wrong = [
            f
            for f in raised
            if f["type"] not in CHECK_FAILURES and (not expected or f["type"] != _type(expected))
        ]
        false_alarms.update(f["type"] for f in wrong)
        false_alarm_products += bool(wrong)
    return {
        "checks": [
            {
                "finding": name,
                **{k: c[k] for k in ("inserted", "found", "found_as_other_kind", "missed")},
            }
            for name, c in sorted(checks.items())
        ],
        "false_alarms": dict(sorted(false_alarms.items())),
        "false_alarm_products": false_alarm_products,
        "clean_products": sum(not a["expected_finding"] for a in answers),
        "products": len(answers),
        "check_failed": check_failed,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    answers = json.loads(ANSWER_KEY.read_text())
    n8n, project_id = n8n_setup.connect()
    findings = n8n_setup.rows(n8n, project_id, "findings")
    calls = n8n_setup.rows(n8n, project_id, "model_calls")
    result = score(answers, findings)
    result["model_calls"] = len(calls)
    result["cost_usd"] = round(sum(float(c.get("cost_usd") or 0) for c in calls), 6)
    result["prompt_versions"] = sorted({str(c.get("prompt_version")) for c in calls})
    result["findings"] = [
        {k: f[k] for k in ("product_id", "type", "source", "state", "details")} for f in findings
    ]
    RUNS.mkdir(parents=True, exist_ok=True)
    saved = RUNS / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    saved.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    answers = saved.with_name(f"{saved.stem}-calls.json")
    answers.write_text(json.dumps(kept_calls(calls), indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "findings"}, indent=2))
    print(f"saved to {saved}, model answers to {answers}")


if __name__ == "__main__":
    main()
