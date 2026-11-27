-include .env
export

SET ?= demo

.PHONY: up down logs reset reset-state fetch categories data corrections intake partner-lists digest scenario

up:
	@test -f .env || { echo "copy .env.example to .env and fill it in"; exit 1; }
	mkdir -p out/feed
	docker compose up -d --wait
	sh scripts/setup-owner.sh
	uv run python -m product_feed_gate.n8n_setup
	sh scripts/import-workflows.sh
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

# Empties the data tables: the next intake pulls and checks the whole feed.
reset-state:
	uv run python -m product_feed_gate.n8n_setup --reset

intake:
	curl -sf -X POST http://localhost:$${N8N_PORT:-5678}/webhook/catalog-intake
	@echo "catalog-intake finished"

# Sends every partner the list of confirmed findings now, as the morning schedule does.
partner-lists:
	curl -sf -X POST http://localhost:$${N8N_PORT:-5678}/webhook/partner-lists
	@echo "partner lists sent, see http://localhost:$${MAILPIT_PORT:-8025}"

# E-mails every partner manager the state of their partners now, as the morning schedule does.
digest:
	curl -sf -X POST http://localhost:$${N8N_PORT:-5678}/webhook/daily-digest
	@echo "digest sent, see http://localhost:$${MAILPIT_PORT:-8025}"

# The demo story from empty tables. After each step the tables are compared with the outcome
# in data/scenario and saved to out/scenario.
scenario:
	$(MAKE) data reset-state intake
	uv run python -m product_feed_gate.scenario \
		data/scenario/1-first-intake.json \
		data/scenario/2-decisions.json \
		data/scenario/3-partner-lists.json \
		data/scenario/4-publish-as-it-is.json \
		data/scenario/5-undo.json \
		data/scenario/6-corrections.json \
		data/scenario/7-digest.json \
		data/scenario/8-kpi.json \
		data/scenario/9-history.json

include ci.mk
