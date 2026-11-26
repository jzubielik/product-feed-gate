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

# n8n limits sign-in attempts per minute; 429 means wait, not a wrong password.
login=$(printf '{"emailOrLdapLoginId":"%s","password":"%s"}' "$N8N_OWNER_EMAIL" "$N8N_OWNER_PASSWORD")
for _ in $(seq 1 12); do
    code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$url/rest/login" \
        -H 'Content-Type: application/json' -d "$login" || true)
    case "$code" in
        200) echo "owner already set up: $N8N_OWNER_EMAIL"; exit 0 ;;
        429) echo "n8n limits sign-ins, waiting 10 s"; sleep 10 ;;
        *) break ;;
    esac
done

echo "setup-owner: could not create or sign in as the owner. Last reply: $reply" >&2
exit 1
