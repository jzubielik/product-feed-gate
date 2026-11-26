-include .env
export

SET ?= demo

.PHONY: up down logs reset fetch categories data corrections

up:
	@test -f .env || { echo "copy .env.example to .env and fill it in"; exit 1; }
	mkdir -p out/feed
	docker compose up -d --wait
	sh scripts/setup-owner.sh
	@echo "n8n ready at http://localhost:$${N8N_PORT:-5678}"

down:
	docker compose down

logs:
	docker compose logs -f n8n

reset:
	docker compose down -v

fetch:
	uv run python -m product_feed_gate.source data/$(SET).csv

categories:
	uv run python -m product_feed_gate.categories

data:
	uv run python -m product_feed_gate.generate data/$(SET).csv

# The same feed after the partner's corrections; corrected products carry a later date.
corrections:
	uv run python -m product_feed_gate.generate data/demo.csv --corrections data/demo-corrections.csv

include ci.mk
