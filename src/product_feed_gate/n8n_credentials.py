"""Writes the credentials the workflows use as a file for `n8n import:credentials`.

The workflows refer to credentials by fixed ids, which only the CLI import can set.
"""

import argparse
import json
import os
from pathlib import Path

from product_feed_gate import n8n_setup

API_KEY_LABEL = "model-usage"


def usage_api_key(n8n: n8n_setup.N8n) -> str:
    """A fresh n8n API key that can only read executions; n8n shows a key once, on creation."""
    for key in n8n.call("GET", "/rest/api-keys")["items"]:
        if key["label"] == API_KEY_LABEL:
            n8n.call("DELETE", f"/rest/api-keys/{key['id']}")
    created = n8n.call(
        "POST",
        "/rest/api-keys",
        {"label": API_KEY_LABEL, "scopes": ["execution:read"], "expiresAt": None},
    )
    return created["rawApiKey"]


def credentials(xai_key: str, n8n_key: str, reviewer: str, password: str) -> list[dict]:
    env = os.environ
    return [
        {
            "id": "reviewbasic001",
            "name": "review-page",
            "type": "httpBasicAuth",
            "data": {"user": reviewer, "password": password},
        },
        {
            "id": "smtp001",
            "name": "mail",
            "type": "smtp",
            "data": {
                "host": env.get("SMTP_HOST", "mailpit"),
                "port": int(env.get("SMTP_PORT", "1025")),
                "user": env.get("SMTP_USER", ""),
                "password": env.get("SMTP_PASSWORD", ""),
                "secure": False,
                "disableStartTls": env.get("SMTP_HOST", "mailpit") == "mailpit",
            },
        },
        {
            "id": "xaigrok001",
            "name": "xai",
            "type": "xAiApi",
            "data": {"apiKey": xai_key, "url": "https://api.x.ai/v1"},
        },
        {
            "id": "n8napi001",
            "name": "n8n-api",
            "type": "httpHeaderAuth",
            "data": {"name": "X-N8N-API-KEY", "value": n8n_key},
        },
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="file to write, readable by the owner only")
    args = parser.parse_args(argv)
    n8n, _ = n8n_setup.connect()
    env = os.environ
    document = json.dumps(
        credentials(
            env["XAI_API_KEY"], usage_api_key(n8n), env["REVIEW_USER"], env["REVIEW_PASSWORD"]
        )
    )
    args.out.touch(mode=0o600)
    args.out.write_text(document)


if __name__ == "__main__":
    main()
