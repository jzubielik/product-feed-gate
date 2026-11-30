"""Creates the data tables the workflows use, through the n8n editor's REST API."""

import argparse
import csv
import json
import os
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from pathlib import Path

TABLES = {
    "feed_state": ["feed", "last_pull"],
    "products": [
        "partner_id",
        "product_id",
        "content_hash",
        "content",
        "checked_at",
    ],
    "findings": [
        "partner_id",
        "product_id",
        "type",
        "source",
        "details",
        "confidence",
        "state",
        "decided_by",
        "decided_at",
        "content_hash",
        "superseded_by",
        "created_at",
        "updated_at",
    ],
    "categories": ["path"],
    "partners": ["partner_id", "name", "email", "manager_email"],
    "model_calls": [
        "run_id",
        "partner_id",
        "product_id",
        "content_hash",
        "task",
        "status",
        "verdict",
        "input_tokens:number",
        "output_tokens:number",
        "cost_usd:number",
        "model",
        "prompt_version",
        "execution_id",
        "created_at",
        "answer",
        "duration_ms:number",
    ],
    "runs": [
        "run_id",
        "started_at",
        "finished_at",
        "pulled:number",
        "unchanged:number",
        "held_by_rules:number",
        "held_by_model:number",
        "accepted:number",
        "check_failed:number",
    ],
    "events": [
        "at",
        "run_id",
        "entity",
        "partner_id",
        "product_id",
        "content_hash",
        "finding",
        "event",
        "actor",
    ],
}
# Shop data, not state: rebuilt from the file on every run.
CATEGORIES = Path("data/categories.txt")
PARTNERS = Path("data/partners.csv")
# Tables loaded from the files above.
SHOP_DATA = ["categories", "partners"]
LOGIN_TRIES = 12


class N8n:
    def __init__(self, url: str):
        self.url = url
        self.cookie = ""

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        # Cookie passed by hand: http.cookiejar does not send cookies set by "localhost".
        request = urllib.request.Request(
            self.url + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "Cookie": self.cookie},
            method=method,
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            if cookie := response.headers.get("Set-Cookie"):
                self.cookie = cookie.split(";", 1)[0]
            return json.loads(response.read())["data"]


def column(spec: str) -> dict:
    """A column from "name" (a string column) or "name:type"."""
    name, _, kind = spec.partition(":")
    return {"name": name, "type": kind or "string"}


def drop_tables(n8n: N8n, project_id: str, names) -> None:
    for table in n8n.call("GET", f"/rest/projects/{project_id}/data-tables")["data"]:
        if table["name"] in names:
            n8n.call("DELETE", f"/rest/projects/{project_id}/data-tables/{table['id']}")


def ensure_tables(n8n: N8n, project_id: str) -> dict[str, str]:
    """Creates missing tables; returns the id of every created table by name."""
    existing = {
        t["name"] for t in n8n.call("GET", f"/rest/projects/{project_id}/data-tables")["data"]
    }
    created = {}
    for name, columns in TABLES.items():
        if name in existing:
            continue
        table = n8n.call(
            "POST",
            f"/rest/projects/{project_id}/data-tables",
            {"name": name, "columns": [column(c) for c in columns]},
        )
        created[name] = table["id"]
    return created


def insert(n8n: N8n, project_id: str, table_id: str, rows: list[dict]) -> None:
    n8n.call(
        "POST",
        f"/rest/projects/{project_id}/data-tables/{table_id}/insert",
        {"data": rows, "returnType": "count"},
    )


def connect(wait=time.sleep) -> tuple[N8n, str]:
    """Logs in as the owner; returns the client and the owner's project id."""
    n8n = N8n(f"http://localhost:{os.environ.get('N8N_PORT', '5678')}")
    credentials = {
        "emailOrLdapLoginId": os.environ["N8N_OWNER_EMAIL"],
        "password": os.environ["N8N_OWNER_PASSWORD"],
    }
    # n8n limits sign-in attempts per minute; 429 means wait, not a wrong password.
    for attempt in range(LOGIN_TRIES):
        try:
            n8n.call("POST", "/rest/login", credentials)
            break
        except urllib.error.HTTPError as error:
            if error.code != HTTPStatus.TOO_MANY_REQUESTS or attempt == LOGIN_TRIES - 1:
                raise
            print("n8n limits sign-ins, waiting 10 s", flush=True)
            wait(10)
    return n8n, n8n.call("GET", "/rest/projects/personal")["id"]


def rows(n8n: N8n, project_id: str, name: str) -> list[dict]:
    tables = n8n.call("GET", f"/rest/projects/{project_id}/data-tables")["data"]
    table_id = next(t["id"] for t in tables if t["name"] == name)
    # n8n gives at most 250 rows a page.
    read: list[dict] = []
    while True:
        path = f"/rest/projects/{project_id}/data-tables/{table_id}/rows?take=250&skip={len(read)}"
        page = n8n.call("GET", path)
        read += page["data"]
        if not page["data"] or len(read) >= page["count"]:
            break
    if len(read) != page["count"]:
        raise RuntimeError(f"{name}: {page['count']} rows, {len(read)} read")
    return read


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="empty the tables: start from scratch")
    args = parser.parse_args(argv)
    n8n, project_id = connect()
    drop_tables(n8n, project_id, TABLES if args.reset else SHOP_DATA)
    created = ensure_tables(n8n, project_id)
    paths = CATEGORIES.read_text().splitlines()
    insert(n8n, project_id, created["categories"], [{"path": p} for p in paths])
    with PARTNERS.open(encoding="utf-8", newline="") as f:
        partners = list(csv.DictReader(f))
    insert(n8n, project_id, created["partners"], partners)
    state = [name for name in created if name not in SHOP_DATA]
    print(f"data tables created: {', '.join(state) or 'none'}")
    print(f"shop data loaded: {len(paths)} categories, {len(partners)} partners")


if __name__ == "__main__":
    main()
