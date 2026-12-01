# Reviewer guide

This guide describes how a reviewer works with the gate: which pages
exist, what a finding shows, which decisions are available and what each
decision causes.

## Pages

| Page | Address | Purpose |
|---|---|---|
| Product review | `/webhook/review` | Findings awaiting a decision and findings awaiting dispatch to partners. |
| Findings reviewers decided | `/webhook/history` | Decided findings and their current status. |
| Catalogue checks in numbers | `/webhook/kpi` | Key figures of the process. |

All pages require the reviewer login.

## Product review: To decide

The section lists the findings that await a decision, oldest first. Each
card shows:

- the product: image, name, partner, product identifier, brand and the
  language stated in the feed;
- the finding: its title, a statement of the defect and, for a finding
  raised by the model, the model's note explaining it;
- the request that the partner will receive if the finding is confirmed.

Each finding requires one decision.

| Decision | Meaning | Effect |
|---|---|---|
| Confirm | The defect is real. | The partner is informed with the next list. The product remains withheld until it is corrected. |
| Dismiss | The model was wrong. | Nothing is sent to the partner. The product is released unless another finding is open. |

A product can carry several findings. Each is decided separately, and
the product remains withheld while any of them is open.

### Category findings

A finding "Category looks wrong" shows the assigned category and, where
available, a suggested one. The reviewer can replace the suggestion
before confirming; the category entered must exist in the shop's
category tree. The partner is asked to move the product to that
category.

### Failed automatic checks

If the model does not respond, or its response cannot be used, the
product has not been checked and is withheld. The card is titled
"Automatic check did not run" or "Automatic check gave no usable
answer". It reports a failed check, not a suspected defect.

- Without any action, the product is checked again at the next feed
  retrieval, within one hour. If that check succeeds, the card is
  closed automatically.
- Dismiss releases the product. It records that the reviewer examined
  the product and found it acceptable; this version is not checked
  again.

Confirm is not available: nothing is reported to the partner.

## Product review: To send

The section lists confirmed findings by partner. Partner lists are sent
every hour. A finding confirmed by a reviewer is sent one hour after the
confirmation at the earliest; a defect found by a rule is sent with the
next list.

| Action | Effect |
|---|---|
| Send now | Sends the partner's list immediately, including findings confirmed within the last hour. |
| Cancel | Withdraws the reviewer's confirmation. The finding returns to "To decide" and nothing is sent. |

A confirmation cannot be withdrawn after the list has been sent.

## Findings reviewers decided

The page lists decided findings with their date, product, origin and
status. One defect of a product is shown as one row across all versions
of the product.

| Status | Meaning | Cancel available |
|---|---|---|
| Confirmed | The defect is confirmed and awaits the partner's list. | Only if a reviewer confirmed it |
| Sent | The partner has been informed. | No |
| Fixed | The partner delivered a version without the defect. | No |
| Dismissed | A reviewer determined that the model was wrong. | Until the partner delivers a new version |

Cancel returns the finding to "To decide". Open findings are shown
without a time limit; closed findings are shown for the last 7 or 30
days. The list can be filtered by partner, origin and status.

## Finding types

### Found by rules

A defect found by a rule is confirmed immediately and requires no
decision.

| Title | Request to the partner |
|---|---|
| Missing field | Add the missing field. |
| Image cannot be loaded | Check the image URL and use a JPEG or PNG file. |
| Category not in the shop tree | Assign a category from the shop's tree. |
| Invalid EAN | Correct the EAN: 13 digits with a valid check digit. |
| Invalid price | Set a sale price above 0 and not above the regular price. |
| Product safety information missing | Add the product safety information (GPSR): the manufacturer, and for a manufacturer outside the EU, the person responsible in the EU. |

### Raised by the model

A suspicion raised by the model awaits a decision.

| Title | Statement shown | Request to the partner |
|---|---|---|
| Image doesn't match the text (different product) | The image shows a different product than the text describes. | Replace the image, or correct the text so that both show the same product. |
| Image doesn't match the text (different colour) | The image shows the product in a different colour than the text describes. | Use an image in the colour described, or correct the colour in the text. |
| Description is partly about a different product | A part of the description is about a different product than the name. | Correct the description so that all of it is about this product. |
| Description isn't in the feed's language | The feed says the description is in one language, but it is written in another. | Send the description in the stated language, or correct the language in the feed. |
| Category looks wrong | The assigned category is not a category for this kind of product. | Move the product to the suggested category. |
| Product safety information looks wrong | The manufacturer's name is not a name, or the postal address is incomplete. | Enter the real name and full postal address. |

The model also reports "Text too thin to check" when the text does not
state clearly what the product is. This finding is confirmed without a
decision, and the partner is asked to describe the product in more
detail.

## Notifications

- An e-mail when a feed retrieval adds findings that await a decision.
- A summary every day at 07:15 with the findings awaiting a decision,
  awaiting dispatch and awaiting a partner's correction.

## When a page fails

| Page shown | Meaning | Action |
|---|---|---|
| This page could not be shown | The page could not be built. Nothing was changed. | Open the page again. |
| This was not completed | An error occurred while a decision was being saved or a list was being sent. A part of it may have been saved or sent. | Return to the review page and decide or send again whatever is still listed. |

In both cases the process owner is notified.
