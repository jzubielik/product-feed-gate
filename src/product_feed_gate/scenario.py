"""Compares the data tables in n8n with the outcome a step of the demo scenario should leave.

Saves the tables as they were, so the step can be read after the next reset empties them.
"""

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from product_feed_gate import n8n_setup

# The tables an intake and the decisions after it write to.
STATE = ("products", "findings", "runs", "model_calls", "events")
# What an intake does with a product it pulled: exactly one of these.
OUTCOMES = ("unchanged", "held_by_rules", "held_by_model", "accepted")
SAME_FINDING = ("partner_id", "product_id", "type")


def product_differences(expected: list[dict], products: list[dict], findings: list[dict]) -> list:
    """Products whose status or findings are not the expected ones, one line each."""
    status = {(p["partner_id"], p["product_id"]): p["status"] for p in products}
    found: dict[tuple, list] = {}
    for f in findings:
        found.setdefault((f["partner_id"], f["product_id"]), []).append([f["type"], f["state"]])
    differences = []
    for want in expected:
        key = (want["partner_id"], want["product_id"])
        wanted = (want["status"], sorted(want["findings"]))
        got = (status.get(key), sorted(found.get(key, [])))
        if got != wanted:
            differences.append(
                f"{key[0]} {key[1]}: expected status={wanted[0]} findings={wanted[1]}, "
                f"got status={got[0]} findings={got[1]}"
            )
    listed = {(want["partner_id"], want["product_id"]) for want in expected}
    differences += [f"{k[0]} {k[1]}: not expected in products" for k in status if k not in listed]
    return differences


def supersession_differences(findings: list[dict]) -> list[str]:
    """Superseded findings that do not point to the same finding of a later product version."""
    by_id = {str(f["id"]): f for f in findings}
    differences = []
    for f in findings:
        if f["state"] != "superseded":
            continue
        successor = by_id.get(str(f.get("superseded_by") or ""))
        same = successor and all(successor[k] == f[k] for k in SAME_FINDING)
        if not same or successor["content_hash"] == f["content_hash"]:
            differences.append(
                f"{f['partner_id']} {f['product_id']}: superseded {f['type']} "
                "does not point to a finding of a later version"
            )
    return differences


def run_differences(expected: dict, runs: list[dict]) -> list[str]:
    """Runs whose outcomes do not add up, and the latest run when it is not the expected one."""
    differences = []
    for run in runs:
        total = sum(run[outcome] for outcome in OUTCOMES)
        if run["pulled"] != total:
            differences.append(
                f"run {run['run_id']}: pulled {run['pulled']}, outcomes add up to {total}"
            )
    if not runs:
        return [*differences, "no run recorded"]
    latest = max(runs, key=lambda run: run["started_at"])
    got = {field: latest[field] for field in expected}
    if got != expected:
        differences.append(f"run {latest['run_id']}: expected {expected}, got {got}")
    return differences


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.rstrip()


def snapshot(step: str, tables: dict, differences: list[str], answer_key: Path, now: datetime):
    """Everything needed to read the step again after the tables are emptied."""
    return {
        "step": step,
        "taken_at": now.isoformat(timespec="seconds"),
        "commit": git("rev-parse", "HEAD"),
        # Workflows or code that differ from the commit, so the commit alone does not explain it.
        "uncommitted": git("status", "--porcelain").splitlines(),
        "differences": differences,
        "answer_key": json.loads(answer_key.read_text()) if answer_key.exists() else None,
        "tables": tables,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path, help="JSON with the expected outcome of the step")
    parser.add_argument("--save", type=Path, default=Path("out/scenario"), help="snapshot folder")
    parser.add_argument("--answer-key", type=Path, default=Path("out/feed/answer_key.json"))
    args = parser.parse_args(argv)
    expected = json.loads(args.expected.read_text())
    n8n, project_id = n8n_setup.connect()
    tables = {name: n8n_setup.rows(n8n, project_id, name) for name in STATE}
    differences = [
        *product_differences(expected["products"], tables["products"], tables["findings"]),
        *supersession_differences(tables["findings"]),
        *run_differences(expected["run"], tables["runs"]),
    ]
    now = datetime.now(UTC)
    saved = args.save / f"{now:%Y%m%dT%H%M%SZ}-{args.expected.stem}.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    content = snapshot(args.expected.stem, tables, differences, args.answer_key, now)
    saved.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
    print(f"tables saved to {saved}")
    for difference in differences:
        print(difference)
    if differences:
        sys.exit(1)
    print(f"tables match {args.expected}")


if __name__ == "__main__":
    main()
