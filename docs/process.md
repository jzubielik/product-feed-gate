# Process

This document describes how a product moves from a partner's feed to the
shop: the baseline process without the gate, the process with the gate,
the simplifications made before automation, and the resulting business
case.

## Baseline process

This section describes an example of a manual review process.

1. A partner delivers a feed with new and changed products.
2. A reviewer opens each product and compares its name, description,
   image and category, and checks for missing fields and missing safety
   information.
3. For each defective product the reviewer informs the partner of the
   defect.
4. The reviewer maintains a list of open cases and checks subsequent
   feeds for corrections.
5. A product without defects, or with its defects corrected, is released
   to the shop.

Every product requires reviewer time regardless of whether it has a
defect, and the time required does not depend on how obvious the defect
is.

## Process with the gate

| Step | Actor | Activity |
|---|---|---|
| 1 | Gate, hourly | Retrieves the products that changed since the previous retrieval. |
| 2 | Rules | Verify what requires no judgement: required fields, an accessible image, a category from the shop's tree, EAN, price, and the manufacturer data required by the GPSR. A defect found by a rule is confirmed immediately. |
| 3 | Model | Assesses what requires interpretation: whether the image shows the product described, whether the category fits, whether the description is in the language stated in the feed, whether the whole description concerns this product, and whether the manufacturer's name and address are plausible. A doubt is recorded as a suspicion. |
| 4 | Reviewer | Decides each suspicion once: Confirm (the defect is real) or Dismiss (the model was wrong). |
| 5 | Gate, hourly | Sends each partner a single list of its confirmed defects, stating the defect and the required correction. A defect confirmed by a reviewer is included one hour after the confirmation at the earliest, which leaves the reviewer time to cancel it. |
| 6 | Partner | Delivers the corrected product in a subsequent feed. |
| 7 | Gate | Checks the new version. A corrected defect closes its finding; a defect that persists returns to the reviewer. |
| 8 | Shop system | Retrieves the list of products without an open finding. |

A product is withheld from the shop while it has an open finding. The
gate does not release a product with a confirmed defect.

### Finding states

| State | Meaning | Label on the review pages |
|---|---|---|
| `needs_review` | A suspicion raised by the model awaits the reviewer's decision. | To decide |
| `confirmed` | The defect is real and awaits the partner's list. | To send, Confirmed |
| `dismissed` | The reviewer determined that the model was wrong. | Dismissed |
| `sent_to_partner` | The mail server accepted the e-mail containing the finding. | Sent |
| `resolved` | The partner delivered a version without the defect. | Fixed |
| `superseded` | The partner delivered a version that still has the defect; a new finding replaces this one. | (the new finding is shown) |

### State transitions

| Event | From | To |
|---|---|---|
| A rule detects a defect | none | `confirmed` |
| The model raises a suspicion | none | `needs_review` |
| Confirm | `needs_review` | `confirmed` |
| Dismiss | `needs_review` | `dismissed` |
| Cancel | `confirmed` by a reviewer, or `dismissed` while no new version exists | `needs_review` |
| The partner's list is sent | `confirmed` | `sent_to_partner` |
| A new version without the defect | any open state | `resolved` |
| A new version with the defect | any open state | `superseded` |

No other transitions exist.

### Notifications

- The manager receives an e-mail when a retrieval adds findings that
  await a decision.
- The manager receives a summary daily at 07:15 with the number of
  findings awaiting a decision and the number awaiting dispatch.
- The process owner receives an e-mail when a workflow terminates with
  an error. The e-mail identifies the failed workflow and describes the
  consequences.

## Process simplifications

The following decisions were taken before any step was automated. Each
removes a step from the manual process instead of accelerating it.

- **One decision per finding.** The reviewer neither edits product data
  nor writes to the partner. Confirm and Dismiss are the only actions;
  the text sent to the partner is derived from the finding.
- **Unambiguous defects require no reviewer.** A missing field or an
  invalid EAN is a fact. A rule confirms it and it is included in the
  partner's next list.
- **One list per partner.** The confirmed defects of a partner are sent
  together, as an e-mail containing a table and the same content as a
  CSV attachment.
- **A correction closes its finding.** No manual case tracking is
  required. Each new version of a product is checked in the same way as
  the first; corrected defects are closed and persisting defects are
  raised again.
- **No separate product status.** A product is withheld exactly when it
  has an open finding, so no second status has to be kept consistent.
- **No release despite a defect, and no advisory findings.** Both were
  excluded deliberately: every finding withholds the product.

## Business case

### Measured results

One run of prompt version 7 on the evaluation set of 100 products, 39 of
which carry a deliberately inserted defect (see
[Evaluation](evaluation/README.md)):

| Outcome | Products |
|---|---|
| Accepted without manual review | 58 |
| Withheld by rules alone and reported to the partner without a decision | 6 |
| Withheld pending a reviewer's decision | 36 |

- Of the 61 products without an inserted defect, 58 were accepted. The
  3 that were withheld have defects of their own in the source data.
- All 39 inserted defects were detected.
- The model cost 0.72 USD for the 100 products at list prices.

The evaluation set contains considerably more defects than a production
feed is expected to contain. The share of products requiring a decision
(36 of 100) should therefore be read as an upper estimate.

### Calculation

For a number of products `N`:

```
reviewer time without the gate = N × t
reviewer time with the gate    = N × h × d
model cost                     = N × c
```

| Parameter | Meaning | Source |
|---|---|---|
| `t` | Minutes required to review one product manually | Assumption |
| `h` | Share of products withheld pending a decision | Measured: 0.36 on the evaluation set |
| `d` | Minutes required for one decision on the review page | Assumption |
| `c` | Model cost per product | Measured: 0.0072 USD |

### Example: 1,000 products

Assumptions: one minute per decision (`d` = 1) and three values for the
manual review time. Measured values: `h` = 0.36, `c` = 0.0072 USD.

| Manual review time per product | Without the gate | With the gate | Reviewer time saved | Model cost |
|---|---|---|---|---|
| 2 minutes | 33 hours | 6 hours | 27 hours | 7.20 USD |
| 5 minutes | 83 hours | 6 hours | 77 hours | 7.20 USD |
| 10 minutes | 167 hours | 6 hours | 161 hours | 7.20 USD |

The manual review times and the time per decision are assumptions. The
KPI page records the data needed to replace them with measured values:
the number of products checked, the number accepted, the number of
reviewer decisions and the waiting time of findings.

## Limitations

- A Confirm cannot be reversed after the partner's list has been sent.
- A product removed from the feed retains its open findings, because the
  feed carries no indicator for removed products.
- All reviewers share one login; decisions are therefore recorded under
  a single name.
- The review pages are a prototype served by the workflows. They offer
  no product search and no bulk decisions.

[Operations](operations.md) covers failure handling, limits and costs in
detail.
