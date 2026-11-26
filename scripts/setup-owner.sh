#!/bin/sh
# Creates the n8n owner account from .env; an existing owner is left as is.
set -eu

url="http://localhost:${N8N_PORT:-5678}"
: "${N8N_OWNER_EMAIL:?set N8N_OWNER_EMAIL in .env}"
: "${N8N_OWNER_PASSWORD:?set N8N_OWNER_PASSWORD in .env}"

body=$(printf '{"email":"%s","firstName":"Demo","lastName":"Owner","password":"%s"}' \
    "$N8N_OWNER_EMAIL" "$N8N_OWNER_PASSWORD")

# /healthz is up before the REST API, which meanwhile replies "n8n is starting up" or,
# on a fresh volume during migrations, with an HTML page.
for _ in $(seq 1 90); do
    reply=$(curl -s -X POST "$url/rest/owner/setup" -H 'Content-Type: application/json' -d "$body" || true)
    case "$reply" in
        *'"isOwner":true'*) echo "owner created: $N8N_OWNER_EMAIL"; exit 0 ;;
        *'starting up'*) sleep 2 ;;
        '{'*) break ;;
        *) sleep 2 ;;
    esac
done

if curl -sf -X POST "$url/rest/login" -H 'Content-Type: application/json' \
    -d "$(printf '{"emailOrLdapLoginId":"%s","password":"%s"}' "$N8N_OWNER_EMAIL" "$N8N_OWNER_PASSWORD")" \
    >/dev/null; then
    echo "owner already set up: $N8N_OWNER_EMAIL"
    exit 0
fi

echo "setup-owner: could not create or sign in as the owner. Last reply: $reply" >&2
exit 1
