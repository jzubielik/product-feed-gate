#!/bin/sh
# Imports every workflow in workflows/, publishes them, then restarts n8n:
# a running n8n picks up CLI publishing only after a restart.
set -eu

workflow_id() {
    sed -n 's/^  "id": "\(.*\)",$/\1/p' "$1" | head -1
}

publish() {
    docker compose exec -T n8n n8n publish:workflow --id="$(workflow_id "$1")"
}

: "${XAI_API_KEY:?set XAI_API_KEY in .env}"
: "${REVIEW_USER:?set REVIEW_USER in .env}"
: "${REVIEW_PASSWORD:?set REVIEW_PASSWORD in .env}"

# Workflows refer to credentials by fixed ids, which only this import can set.
credentials=$(mktemp -t n8n-credentials.XXXXXX)
trap 'rm -f "$credentials"; docker compose exec -T n8n rm -f /tmp/credentials.json' EXIT
uv run --quiet python -m product_feed_gate.n8n_credentials "$credentials"
docker compose cp "$credentials" n8n:/tmp/credentials.json >/dev/null
docker compose exec -T n8n n8n import:credentials --input=/tmp/credentials.json >/dev/null
echo "credentials imported: xai, n8n-api, review-page, mail"

for file in workflows/*.json; do
    docker compose cp "$file" n8n:/tmp/workflow.json >/dev/null
    docker compose exec -T n8n n8n import:workflow --input=/tmp/workflow.json >/dev/null
    echo "workflow imported: $file"
done

# n8n refuses to publish a workflow that calls an unpublished one, so passes repeat
# until every workflow is published or a pass publishes nothing.
pending=$(ls workflows/*.json)
while [ -n "$pending" ]; do
    failed=""
    for file in $pending; do
        if publish "$file" >/dev/null 2>&1; then
            echo "workflow published: $file"
        else
            failed="$failed $file"
        fi
    done
    if [ "$(echo $failed)" = "$(echo $pending)" ]; then
        for file in $failed; do
            echo "cannot publish $file:"
            publish "$file" || true
        done
        exit 1
    fi
    pending=$failed
done

docker compose restart n8n >/dev/null
docker compose up -d --wait n8n >/dev/null
