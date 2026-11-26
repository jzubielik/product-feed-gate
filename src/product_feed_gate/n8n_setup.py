"""Creates the data tables the workflows use, through the n8n editor's REST API."""

import argparse
import json
import os
import urllib.request
from pathlib import Path

TABLES = {
    "feed_state": ["feed", "last_pull"],
    "products": [
        "partner_id",
        "product_id",
        "content_hash",
        "content",
        "status",
        "checked_at",
        "decided_by",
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
}
# Shop data, not state: rebuilt from the file on every run.
CATEGORIES = Path("data/categories.txt")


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
            {"name": name, "columns": [{"name": c, "type": "string"} for c in columns]},
        )
        created[name] = table["id"]
    return created


def load_categories(n8n: N8n, project_id: str, table_id: str, paths: list[str]) -> None:
    n8n.call(
        "POST",
        f"/rest/projects/{project_id}/data-tables/{table_id}/insert",
        {"data": [{"path": p} for p in paths], "returnType": "count"},
    )


def connect() -> tuple[N8n, str]:
    """Logs in as the owner; returns the client and the owner's project id."""
    n8n = N8n(f"http://localhost:{os.environ.get('N8N_PORT', '5678')}")
    n8n.call(
        "POST",
        "/rest/login",
        {
            "emailOrLdapLoginId": os.environ["N8N_OWNER_EMAIL"],
            "password": os.environ["N8N_OWNER_PASSWORD"],
        },
    )
    return n8n, n8n.call("GET", "/rest/projects/personal")["id"]


def rows(n8n: N8n, project_id: str, name: str) -> list[dict]:
    tables = n8n.call("GET", f"/rest/projects/{project_id}/data-tables")["data"]
    table_id = next(t["id"] for t in tables if t["name"] == name)
    page = n8n.call("GET", f"/rest/projects/{project_id}/data-tables/{table_id}/rows?take=1000")
    if page["count"] != len(page["data"]):
        raise RuntimeError(f"{name}: {page['count']} rows, only {len(page['data'])} returned")
    return page["data"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="empty the tables: start from scratch")
    args = parser.parse_args(argv)
    n8n, project_id = connect()
    drop_tables(n8n, project_id, TABLES if args.reset else ["categories"])
    created = ensure_tables(n8n, project_id)
    paths = CATEGORIES.read_text().splitlines()
    load_categories(n8n, project_id, created["categories"], paths)
    print(f"data tables created: {', '.join(created)}; {len(paths)} categories loaded")


if __name__ == "__main__":
    main()
