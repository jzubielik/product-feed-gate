# Product Feed Gate

A quality gate for the product feeds that partners deliver to an online
marketplace. It checks every new or changed product before it reaches
the shop, withholds products with defects, informs the partner of the
required corrections and releases the remaining products automatically.

The gate is built on n8n. Deterministic rules detect unambiguous
defects, a language model assesses texts and images, and a reviewer
decides only the cases the model raises.

## How it works

1. The gate retrieves the changed products from the feed every hour.
2. Rules verify required fields, the image, the category, EAN, price and
   the manufacturer data required by the GPSR. A defect found by a rule
   is confirmed immediately.
3. The model compares the image with the text, assesses the category,
   determines the language of the description, checks that the whole
   description concerns the product, and assesses the manufacturer's
   name and address. A doubt becomes a suspicion.
4. A reviewer confirms or dismisses each suspicion on the review page.
5. Each partner receives a list of its confirmed defects with the
   required corrections.
6. A corrected product closes its finding automatically; the shop system
   retrieves the list of products without open findings.

## Demo

A 90-second video of the whole process, from the feed to the list of
accepted products:

https://github.com/user-attachments/assets/a0e5b8b8-4662-485e-9cd8-a1dfc5521d23

## Results

Measured on 100 real catalogue products, 39 of which carry a
deliberately inserted defect:

- all 39 inserted defects were detected;
- 58 products were accepted without manual review, 6 were reported to
  the partner by rules alone, and 36 required a reviewer's decision;
- the model cost 0.72 USD for the 100 products at list prices.

Details and limitations are described in the
[evaluation](docs/evaluation/README.md).

## Documentation

| Document | Content |
|---|---|
| [Process](docs/process.md) | The manual baseline process, the process with the gate, the states of a finding, the simplifications made before automation, and the business case with its calculation. |
| [Evaluation](docs/evaluation/README.md) | Detection results on 100 products, the history of runs and prompt versions, the evaluation set and the limitations of the measurement. |
| [Operations](docs/operations.md) | Commands, configuration, schedules, monitoring, failure handling, model usage and cost, and what is out of scope. |
| [Reviewer guide](docs/reviewer-guide.md) | The review pages, the available decisions and their effects, and the types of findings with the request each sends to the partner. |

## Running locally

Requirements: Docker, [uv](https://docs.astral.sh/uv/) and an API key of
the model provider.

```bash
cp .env.example .env   # set the encryption key, the passwords and XAI_API_KEY
make fetch data        # download the demo products and write the demo feed
make up                # start n8n, the feed mock and the mail catcher
make intake            # retrieve and check the feed (calls the model)
```

| Page | Address |
|---|---|
| Product review | <http://localhost:5678/webhook/review> |
| Findings reviewers decided | <http://localhost:5678/webhook/history> |
| Catalogue checks in numbers | <http://localhost:5678/webhook/kpi> |
| E-mails sent by the gate | <http://localhost:8025> |

`make scenario` plays a complete story on the eight demo products:
retrieval, decisions, partner lists, corrections, the daily summary and
the key figures. It verifies the state of the data after every step and
costs approximately 0.07 USD in model calls.

`make ci` runs the commit hooks and the tests in the CI container.

## Repository layout

| Path | Content |
|---|---|
| `workflows/` | The n8n workflows, one file each. |
| `src/product_feed_gate/` | Feed generator, feed mock, n8n setup, demo scenario and evaluation. |
| `tests/` | Tests of the workflow code nodes and of the Python modules. |
| `data/` | Demo and evaluation sets, the demo scenario, the category tree and the partners. |
| `schema/` | XML schema of the feed. |
| `docs/` | Documentation and the stored evaluation runs. |

## Data

The test products come from the
[Shopify/product-catalogue](https://huggingface.co/datasets/Shopify/product-catalogue)
dataset (Apache-2.0). The repository contains only row numbers with the
defects to insert (`data/demo.csv`: 8 products, `data/eval.csv`: 100),
the corrections a partner delivers later (`data/demo-corrections.csv`)
and the category tree derived from the labels of the evaluation set
(`data/categories.txt`). Texts and images are downloaded at run time.

## Licence

The code is licensed under the MIT licence; see [LICENSE](LICENSE).
