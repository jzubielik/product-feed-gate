# Product Feed Gate

Content checks for partner catalogue feeds of an online marketplace, built on n8n: deterministic rules first, a language model for text and image checks, and a human review step for the model's suspicions.

Work in progress.

## Run locally

Requires Docker.

```bash
cp .env.example .env   # set N8N_ENCRYPTION_KEY and the owner password
make up                # n8n on http://localhost:5678
make down
```
