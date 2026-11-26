# Product Feed Gate

Content checks for partner catalogue feeds of an online marketplace, built on n8n: deterministic rules first, a language model for text and image checks, and a human review step for the model's suspicions.

Work in progress.

## Run locally

Requires Docker.

```bash
cp .env.example .env   # set N8N_ENCRYPTION_KEY and the owner password
make fetch data        # download the demo products, write the feed to out/feed
make up                # n8n on http://localhost:5678, the feed mock next to it
make down
```

## Data

Test products come from the [Shopify/product-catalogue](https://huggingface.co/datasets/Shopify/product-catalogue) dataset (Apache-2.0). The repository keeps only row numbers with the defects to insert (`data/demo.csv`: 5 products, `data/eval.csv`: 100), the corrections a partner sends later (`data/demo-corrections.csv`) and the category tree derived from the evaluation set's labels (`data/categories.txt`). Texts and images are downloaded at run time.
