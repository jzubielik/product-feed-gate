# Evaluation on 100 products

This document reports the defect detection performance of the gate,
measured on 100 real catalogue products, 39 of which carry a
deliberately inserted defect.

## Results

Prompt version 7, one run on 2026-11-30.

| Inserted defect | Detected |
|---|---|
| Image of a different product | 8 of 8 |
| Image in a different colour than stated in the text | 5 of 5 |
| Incorrect category | 8 of 8 |
| Description not in the language stated in the feed | 6 of 6 |
| Placeholder or incomplete safety information | 6 of 6 |
| Missing safety information | 2 of 2 |
| Invalid EAN | 2 of 2 |
| Missing description | 2 of 2 |
| **Total** | **39 of 39** |

In addition to the inserted defects, the model raised 7 findings on 5
products:

- 5 are genuine defects in the source data: a plush turtle whose
  description refers to a rabbit in one sentence, a cap whose
  description mainly concerns the seller's printing service and its
  other products, a sleeveless top shown as a cardigan (image and
  category), and a horse puzzle listed among alphabet puzzles;
- 1 is a consequence of one of these defects: the turtle also received
  an image finding although its image is correct;
- 1 is a false positive: a baby mobile assessed as a different product.

All checks completed. The run comprised 479 model calls at a cost of
0.72 USD at list prices.

## Run history

| Prompt version | Inserted defects detected | Additional findings | Checks not completed | Model calls | Cost |
|---|---|---|---|---|---|
| 5 | 39 of 39 | 20 on 18 products | 0 | 386 | 0.59 USD |
| 6 | 39 of 39 | 5 on 4 products | 1 | 385 | 0.61 USD |
| 7 | 39 of 39 | 7 on 5 products | 0 | 479 | 0.72 USD |

Each run is stored locally in `out/evaluation/` as two files: the score
(`<time>.json`) and every model response of the run
(`<time>-calls.json`). These files are not part of the repository.

## Prompt version history

| Version | Change | Motivation | Outcome |
|---|---|---|---|
| 5 | The image comparison states its reasoning before its verdict. | False positives caused by a fabric inferred from the image. | First run on this set. |
| 6 | The image comparison answers two questions: whether a product of the stated kind is shown, and whether its colour is shown. The category check answers separately for each candidate category. | 15 additional image findings and 5 additional category findings. | Additional findings reduced from 20 to 5. |
| 7 | The description language is determined in a separate call that receives only the description. The image comparison first determines whether the entire description concerns the same product as the name. | An English description stating "Language: ES" was classified as Spanish. A description of a plush turtle containing one sentence about a rabbit was not reported once the language had its own call. | Language correct for 94 of 94 descriptions. The turtle is reported; the same question identified a second description of this kind. |

From version 7, a response in which the verdict contradicts the model's
own answers about the image is recorded as a finding for the reviewer.
Previously the workflow rejected such a response and the reviewer saw
"Check failed"; this accounts for the check not completed in version 6.

Version 7 adds a sixth model call per product, which accounts for the
increase in cost.

## Evaluation set

- 100 products from the test split of
  [Shopify/product-catalogue](https://huggingface.co/datasets/Shopify/product-catalogue),
  in 12 languages, listed in `data/eval.csv`.
- 39 products carry one defect each, written into the feed by the
  generator; 61 are unchanged. `out/feed/answer_key.json` records the
  inserted defects.
- A substituted image or category is always taken from a different
  branch of the category tree. Colour changes were selected manually
  for products whose name states a colour visible in the image.

## Limitations

- Version 5 was developed on the eight demo products and had not been
  exposed to this set: 39 of 39 is therefore a result on unseen
  products, and it was maintained through version 7. Versions 6 and 7
  were developed with reference to the results on this set; the
  reduction in additional findings is therefore not a result on unseen
  products.
- Each version was run once, and the result for a single product varies
  between runs.
- The inserted defects are unambiguous. A top listed among blouses, or
  a trilby listed among fedoras, is a case the category check accepts.
- The source data contains defects of its own: additional findings are
  not equivalent to false positives.

## Reproduction

```
make fetch SET=eval   # once: downloads the 100 products
make eval             # feed, empty tables, intake, score
```

A run calls the model for every product that passes the rules and
clears the state tables beforehand.

## Data licence

The products originate from the Shopify/product-catalogue dataset,
licensed under Apache-2.0. Product texts, images and the model's
responses are not included in this repository.
