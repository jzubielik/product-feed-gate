-include .env
export

.PHONY: up down logs reset

up:
	@test -f .env || { echo "copy .env.example to .env and fill it in"; exit 1; }
	docker compose up -d --wait
	sh scripts/setup-owner.sh
	@echo "n8n ready at http://localhost:$${N8N_PORT:-5678}"

down:
	docker compose down

logs:
	docker compose logs -f n8n

reset:
	docker compose down -v

include ci.mk
