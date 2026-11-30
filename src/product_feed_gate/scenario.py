"""Plays a step of the demo scenario and compares the data tables in n8n with its outcome.

A step file names what happens in the step, if anything (the partner's corrected feed, the
reviewer's decisions, the workflows to run), and the tables the step should leave. The tables
are saved as they were, so the step can be read after the next reset.
"""

import argparse
import base64
import csv
import http.client
import io
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from http import HTTPStatus
from pathlib import Path

from product_feed_gate import generate, n8n_setup

# The tables an intake and the decisions after it write to.
STATE = ("products", "findings", "runs", "model_calls", "events")
# What an intake does with a product it pulled: exactly one of these.
OUTCOMES = ("unchanged", "held_by_rules", "held_by_model", "accepted")
SAME_FINDING = ("partner_id", "product_id", "type")
# Who writes events besides people.
WORKFLOWS = ("rules", "model", "intake", "partner-lists")
REVIEWER_EVENT = ("partner_id", "product_id", "finding", "event")
# A page's workflow, the node that works its data out, and the nodes around it that receive the
# request, fetch images and lay the page out.
KPI_PAGE = (Path("workflows/kpi-page.json"), "Numbers", ("KPI page", "Build page"))
HISTORY_PAGE = (
    Path("workflows/history-page.json"),
    "Rows",
    ("History page", "Describe findings", "Fetch image", "Build page"),
)
HISTORY_ROW = ("partner_id", "product_id", "type", "found_by", "status", "action")
# States of a finding that keep its product out of the shop.
HOLDING = ("needs_review", "confirmed", "sent_to_partner")

# Sends one decision on a finding, by its row id, and returns the HTTP status.
Post = Callable[[str, str], int]


def post_decision(finding_id: str, decision: str) -> int:
    """Sends the decision as the form of the review page does."""
    login = f"{os.environ['REVIEW_USER']}:{os.environ['REVIEW_PASSWORD']}"
    connection = http.client.HTTPConnection("localhost", int(os.environ.get("N8N_PORT", "5678")))
    connection.request(
        "POST",
        "/webhook/review",
        urllib.parse.urlencode({"finding": finding_id, "decision": decision}),
        {
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic " + base64.b64encode(login.encode()).decode(),
        },
    )
    status = connection.getresponse().status
    connection.close()
    return status


def decide(decisions: list[dict], findings: list[dict], post: Post) -> list[str]:
    """Sends the decisions; a line for each that could not be sent or was not accepted."""
    differences = []
    for want in decisions:
        name = f"{want['partner_id']} {want['product_id']}: {want['decision']} {want['type']}"
        matching = [f for f in findings if all(f[k] == want[k] for k in SAME_FINDING)]
        if not matching:
            differences.append(f"{name}: no such finding")
            continue
        # A product checked again has a finding for each version; the decision is on the latest.
        finding = max(matching, key=lambda f: f["created_at"])
        status = post(str(finding["id"]), want["decision"])
        # The page answers a saved decision by sending the browser back to itself.
        if status != HTTPStatus.SEE_OTHER:
            differences.append(f"{name}: answered {status}")
    return differences


def event_differences(expected: list[dict], events: list[dict]) -> list[str]:
    """Events written by people that are not the expected ones, and expected ones not written."""
    written = Counter(
        tuple(e[k] for k in REVIEWER_EVENT) for e in events if e["actor"] not in WORKFLOWS
    )
    wanted = Counter(tuple(e[k] for k in REVIEWER_EVENT) for e in expected)
    return [
        *(f"{' '.join(e)}: event not written by a reviewer" for e in (wanted - written).elements()),
        *(f"{' '.join(e)}: event not expected" for e in (written - wanted).elements()),
    ]


def run_workflow(name: str) -> int:
    """Starts a workflow as its make target does, waits for it and returns the HTTP status."""
    connection = http.client.HTTPConnection("localhost", int(os.environ.get("N8N_PORT", "5678")))
    connection.request("POST", f"/webhook/{name}")
    status = connection.getresponse().status
    connection.close()
    return status


def accepted_products() -> list[dict]:
    """The list a shop system gets from the gate: the rows of GET /webhook/accepted."""
    login = f"{os.environ['REVIEW_USER']}:{os.environ['REVIEW_PASSWORD']}"
    connection = http.client.HTTPConnection("localhost", int(os.environ.get("N8N_PORT", "5678")))
    headers = {"Authorization": "Basic " + base64.b64encode(login.encode()).decode()}
    connection.request("GET", "/webhook/accepted", headers=headers)
    response = connection.getresponse()
    body = response.read().decode("utf-8-sig")
    connection.close()
    if response.status != HTTPStatus.OK:
        raise RuntimeError(f"accepted products: answered {response.status}")
    return list(csv.DictReader(io.StringIO(body)))


def accepted_differences(expected: list[dict], listed: list[dict]) -> list[str]:
    """Held products the gate hands on, and products it keeps back though nothing holds them."""
    wanted = {(p["partner_id"], p["product_id"]) for p in expected if not p["held"]}
    got = [(row["partner_id"], row["product_id"]) for row in listed]
    return [
        *(
            f"{' '.join(k)}: accepted, not in the list of accepted products"
            for k in sorted(wanted - set(got))
        ),
        *(
            f"{' '.join(k)}: in the list of accepted products, not expected"
            for k in sorted(set(got) - wanted)
        ),
        *(f"{' '.join(k)}: listed twice" for k in sorted({k for k in got if got.count(k) > 1})),
    ]


def mails_since(start: datetime) -> list[dict]:
    """E-mails the mail catcher got from the start of the step on."""
    port = os.environ.get("MAILPIT_PORT", "8025")
    with urllib.request.urlopen(f"http://localhost:{port}/api/v1/messages?limit=200") as response:
        messages = json.load(response)["messages"]
    return [
        {
            "to": [to["Address"] for to in m["To"]],
            "subject": m["Subject"],
            "attachments": m["Attachments"],
            "created": m["Created"],
        }
        for m in messages
        if datetime.fromisoformat(m["Created"]) >= start
    ]


def mail_differences(expected: list[dict], mails: list[dict]) -> list[str]:
    """E-mails of the step that were not expected, and expected ones that were not sent."""
    sent = Counter((to, m["subject"], m["attachments"]) for m in mails for to in m["to"])
    wanted = Counter((m["to"], m["subject"], m["attachments"]) for m in expected)

    def named(mail: tuple) -> str:
        to, subject, attachments = mail
        return f'{to}: e-mail "{subject}" with {attachments} attachments'

    return [
        *(f"{named(mail)} not sent" for mail in (wanted - sent).elements()),
        *(f"{named(mail)} not expected" for mail in (sent - wanted).elements()),
    ]


def product_differences(expected: list[dict], products: list[dict], findings: list[dict]) -> list:
    """Products whose findings, or being held by them, are not as expected, one line each."""
    known = {(p["partner_id"], p["product_id"]) for p in products}
    found: dict[tuple, list] = {}
    for f in findings:
        found.setdefault((f["partner_id"], f["product_id"]), []).append([f["type"], f["state"]])
    differences = []
    for want in expected:
        key = (want["partner_id"], want["product_id"])
        if key not in known:
            differences.append(f"{key[0]} {key[1]}: not in products")
            continue
        got = sorted(found.get(key, []))
        # No status is stored: a product is held as long as one of its findings holds it.
        held = any(state in HOLDING for _, state in got)
        if (held, got) != (want["held"], sorted(want["findings"])):
            differences.append(
                f"{key[0]} {key[1]}: expected held={want['held']} findings="
                f"{sorted(want['findings'])}, got held={held} findings={got}"
            )
    listed = {(want["partner_id"], want["product_id"]) for want in expected}
    differences += [
        f"{k[0]} {k[1]}: not expected in products" for k in sorted(known) if k not in listed
    ]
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


def sending_differences(then: list[dict], now: list[dict]) -> list[str]:
    """Findings the partner already had whose time of sending is not what it was."""
    before = {f["id"]: f for f in then if f["state"] == "sent_to_partner"}
    return [
        f"{f['partner_id']} {f['product_id']}: {f['type']} was sent at "
        f"{before[f['id']]['updated_at']}, now says {f['updated_at']}"
        for f in now
        if f["id"] in before
        and f["state"] == "sent_to_partner"
        and f["updated_at"] != before[f["id"]]["updated_at"]
    ]


def latest_snapshot(folder: Path, step: str, not_after: str = "") -> dict:
    """The tables as the last run of a step left them, or the last one up to a moment."""
    saved = [json.loads(path.read_text()) for path in sorted(folder.glob(f"*-{step}.json"))]
    saved = [snap for snap in saved if not not_after or snap["taken_at"] <= not_after]
    if not saved:
        raise SystemExit(f"no snapshot of {step} in {folder}: run that step first")
    return saved[-1]


def number(step: str) -> int:
    return int(step.split("-")[0])


def restore(n8n: n8n_setup.N8n, project_id: str, tables: dict) -> None:
    """Puts the state tables back as a snapshot has them, every row under the id it had."""
    n8n_setup.drop_tables(n8n, project_id, STATE)
    created = n8n_setup.ensure_tables(n8n, project_id)
    for name in STATE:
        rows = sorted(tables[name], key=lambda row: row["id"])
        # Findings point at each other by id, and new tables number their rows from 1.
        if [row["id"] for row in rows] != list(range(1, len(rows) + 1)):
            raise SystemExit(f"{name}: the snapshot's rows are not numbered from 1 without gaps")
        if rows:
            # A snapshot taken before a column was removed still has it.
            columns = {column.split(":")[0] for column in n8n_setup.TABLES[name]}
            kept = [{k: v for k, v in row.items() if k in columns} for row in rows]
            n8n_setup.insert(n8n, project_id, created[name], kept)


def unflatted(values: list):
    """Reads the format n8n stores execution data in: a list whose strings point at its items."""
    seen: dict[int, object] = {}

    def at(index: int):
        if index in seen:
            return seen[index]
        value = values[index]
        if isinstance(value, list):
            seen[index] = items = []
            items.extend(at(int(v)) if isinstance(v, str) else v for v in value)
            return items
        if isinstance(value, dict):
            seen[index] = fields = {}
            fields.update((k, at(int(v)) if isinstance(v, str) else v) for k, v in value.items())
            return fields
        seen[index] = value
        return value

    return at(0)


def page_data(n8n: n8n_setup.N8n, project_id: str, page: tuple, wait=time.sleep) -> list[dict]:
    """What a page shows, from its own nodes run without the web page around them."""
    file, node, around = page
    page = json.loads(file.read_text())
    start = {
        "id": "start",
        "name": "Start",
        "type": "n8n-nodes-base.manualTrigger",
        "typeVersion": 1,
        "position": [-220, 0],
        "parameters": {},
    }
    workflow = n8n.call(
        "POST",
        "/rest/workflows",
        {
            "name": f"scenario-{file.stem}",
            "nodes": [start, *(n for n in page["nodes"] if n["name"] not in around)],
            "connections": {
                "Start": {"main": [[{"node": "Settings", "type": "main", "index": 0}]]},
                **{k: v for k, v in page["connections"].items() if k not in (*around, node)},
            },
            "settings": {"executionOrder": "v1"},
            "projectId": project_id,
        },
    )
    try:
        run = n8n.call(
            "POST",
            f"/rest/workflows/{workflow['id']}/run",
            {"workflowData": workflow, "triggerToStartFrom": {"name": "Start"}},
        )
        for _ in range(60):
            execution = n8n.call("GET", f"/rest/executions/{run['executionId']}")
            if execution.get("finished") or execution.get("status") in ("error", "crashed"):
                break
            wait(1)
        nodes = unflatted(json.loads(execution["data"]))["resultData"]["runData"]
        return [item["json"] for item in nodes[node][0]["data"]["main"][0]]
    finally:
        n8n.call("POST", f"/rest/workflows/{workflow['id']}/archive")
        n8n.call("DELETE", f"/rest/workflows/{workflow['id']}")


def history_differences(expected: list[dict], rows: list[dict]) -> list[str]:
    """Rows of the page of decided findings that are not the expected ones."""
    shown = Counter(tuple(r[k] for k in HISTORY_ROW) for r in rows if "finding_id" in r)
    wanted = Counter(tuple(r[k] for k in HISTORY_ROW) for r in expected)
    return [
        *(f"history: {' | '.join(r)} not listed" for r in (wanted - shown).elements()),
        *(f"history: {' | '.join(r)} not expected" for r in (shown - wanted).elements()),
    ]


def kpi_differences(expected: dict, figures: dict) -> list[str]:
    """Figures of the period shown that are not the expected ones."""
    current = figures["current"]
    return [
        f"KPI {name}: expected {want}, got {current.get(name)}"
        for name, want in expected.items()
        if current.get(name) != want
    ]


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
    parser.add_argument("steps", type=Path, nargs="+", help="step files, in the order to play")
    parser.add_argument("--save", type=Path, default=Path("out/scenario"), help="snapshot folder")
    parser.add_argument("--answer-key", type=Path, default=Path("out/feed/answer_key.json"))
    parser.add_argument("--restore", help="start from the tables a step left, without the model")
    parser.add_argument("--recorded", type=Path, default=Path("out/scenario"))
    args = parser.parse_args(argv)
    # One sign-in for all the steps: n8n limits how often an account may sign in.
    n8n, project_id = n8n_setup.connect()
    earlier = partial(latest_snapshot, args.save)
    if args.restore:
        start = latest_snapshot(args.recorded, args.restore)
        restore(n8n, project_id, start["tables"])
        print(f"tables restored from {args.restore} of {start['taken_at']}")
        earlier = partial(recorded_or_played, args.recorded, args.save, args.restore, start)
    for step in args.steps:
        play(step, n8n, project_id, args.save, args.answer_key, earlier)


def recorded_or_played(recorded: Path, save: Path, restored: str, start: dict, step: str) -> dict:
    """An earlier step's tables: of the recorded run up to the restored step, played ones after."""
    if number(step) <= number(restored):
        return latest_snapshot(recorded, step, not_after=start["taken_at"])
    return latest_snapshot(save, step)


def play(
    step: Path, n8n: n8n_setup.N8n, project_id: str, save: Path, answer_key: Path, earlier
) -> None:
    """Plays one step and stops the scenario when the tables are not what it should leave."""
    expected = json.loads(step.read_text())
    start = datetime.now(UTC)
    if feed := expected.get("feed"):
        generate.main([feed["set"], "--corrections", feed["corrections"]])
    not_done = decide(
        expected.get("decisions", []), n8n_setup.rows(n8n, project_id, "findings"), post_decision
    )
    for name in expected.get("workflows", []):
        status = run_workflow(name)
        if status != HTTPStatus.OK:
            not_done.append(f"{name}: answered {status}")
    tables = {name: n8n_setup.rows(n8n, project_id, name) for name in STATE}
    mails = mails_since(start)
    differences = [
        *not_done,
        *product_differences(expected["products"], tables["products"], tables["findings"]),
        *supersession_differences(tables["findings"]),
        *run_differences(expected["run"], tables["runs"]),
        *event_differences(expected.get("reviewer_events", []), tables["events"]),
        *mail_differences(expected.get("mails", []), mails),
    ]
    kept_accepted = accepted_products()
    differences += accepted_differences(expected["products"], kept_accepted)
    if before := expected.get("sent_as_in"):
        sent = earlier(before)["tables"]["findings"]
        differences += sending_differences(sent, tables["findings"])
    kept = {**tables, "mails": mails, "accepted": kept_accepted}
    if "kpi" in expected:
        [kept["kpi"]] = page_data(n8n, project_id, KPI_PAGE)
        differences += kpi_differences(expected["kpi"], kept["kpi"])
    if "history" in expected:
        kept["history"] = page_data(n8n, project_id, HISTORY_PAGE)
        differences += history_differences(expected["history"], kept["history"])
    now = datetime.now(UTC)
    saved = save / f"{now:%Y%m%dT%H%M%SZ}-{step.stem}.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    content = snapshot(step.stem, kept, differences, answer_key, now)
    saved.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
    print(f"tables saved to {saved}")
    for difference in differences:
        print(difference)
    if differences:
        sys.exit(1)
    print(f"tables match {step}")


if __name__ == "__main__":
    main()
