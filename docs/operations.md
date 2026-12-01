# Operations

This document describes how the gate is run and monitored, how it
behaves when a component fails, how model usage and cost are recorded,
and what is outside its scope.

## Running the gate

| Command | Effect |
|---|---|
| `make up` | Starts n8n, the feed mock and the mail catcher, creates the data tables and credentials, and imports and publishes the workflows. |
| `make fetch data` | Downloads the demo products and writes the demo feed. |
| `make intake` | Runs one retrieval and check of the feed. |
| `make partner-lists` | Sends all pending partner lists immediately. |
| `make digest` | Sends the daily summary immediately. |
| `make scenario` | Plays the demo scenario from empty tables, with the model. |
| `make scenario-replay` | Plays the same scenario from stored snapshots, without the model. |
| `make eval` | Runs the evaluation set through the gate and scores the result. |
| `make ci` | Runs the commit hooks and the tests in the CI container. |

| Page | Address |
|---|---|
| Product review | `http://localhost:5678/webhook/review` |
| Findings reviewers decided | `http://localhost:5678/webhook/history` |
| Catalogue checks in numbers | `http://localhost:5678/webhook/kpi` |
| Accepted products (CSV) | `http://localhost:5678/webhook/accepted` |
| Mail catcher | `http://localhost:8025` |

## Configuration

Settings and secrets are read from the file `.env`, which is not part of
the repository; `.env.example` lists the variables.

| Variable | Purpose |
|---|---|
| `N8N_ENCRYPTION_KEY` | Key with which n8n encrypts the stored credentials. Required. |
| `N8N_OWNER_EMAIL`, `N8N_OWNER_PASSWORD` | Account of the n8n owner, created by `make up`. |
| `N8N_PORT`, `MAILPIT_PORT` | Local ports of n8n and the mail catcher. |
| `TIMEZONE` | Time zone of the schedules; UTC by default. |
| `XAI_API_KEY` | Key of the model provider's API. |
| `REVIEW_USER`, `REVIEW_PASSWORD` | Login of the review pages and of the list of accepted products. The user name is recorded as the reviewer. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | Mail server. Without them, e-mail goes to the local mail catcher. |

`make up` turns these values into four n8n credentials, which the
workflows reference by fixed identifiers: the model API key, the login
of the review pages, the mail server, and an n8n API key restricted to
reading executions, with which token usage is read after each model
call. The secrets are stored in n8n in encrypted form and are not part
of the workflow files.

## Schedules

| Workflow | Schedule | Activity |
|---|---|---|
| `catalog-intake` | Hourly | Retrieves and checks the products changed since the previous retrieval, then notifies the manager if findings awaiting a decision were added. |
| `partner-lists` | Hourly | Sends the partner lists. A defect confirmed by a reviewer is included one hour after the confirmation at the earliest. |
| `daily-digest` | Daily at 07:15 | Sends the summary to the manager. |

## Monitoring

- **KPI page.** Products checked, accepted and withheld; reviewer
  decisions and the share of dismissed suspicions; corrections by
  partners and the share that remained defective; waiting times; model
  cost. A table lists every check by prompt version with its failed
  calls and cost.
- **Daily summary.** One e-mail per manager with the findings awaiting a
  decision, awaiting dispatch and awaiting a partner's correction, and
  the activity of the last 24 hours.
- **Failure alert.** An e-mail to the process owner when a workflow
  terminates with an error.
- **Records.** Every retrieval (`runs`), model call with its response
  (`model_calls`), and state change of a product or finding (`events`)
  is stored in a data table.

## Failure handling

A workflow that terminates with an error sends an alert to the process
owner. The alert names the workflow, the node at which it stopped, the
error and the consequence. Further failures of the same workflow within
15 minutes are recorded without another e-mail.

| Failed workflow | Consequence stated in the alert |
|---|---|
| Feed retrieval | The next hourly run retrieves the same changes again and checks every product this run did not complete. No manual repetition is required. |
| Partner lists | Lists that were sent and recorded remain sent. The others remain confirmed and are sent with the next hourly list or with Send now. A list that was sent but not recorded is sent again with a note that it may repeat an earlier one. |
| Daily summary | The summary is not sent; the next one follows the next day. The review page shows the same queue. |
| Reviewer's decision | The reviewer sees the page "This was not completed". The decision may be saved in part; the reviewer decides again whatever is still listed. |
| Review pages | The reviewer sees the page "This page could not be shown". Nothing was changed. |
| Accepted products | The requesting system receives an error. Nothing was changed. |

Specific cases:

- **A model call fails or returns an unusable response.** The call is
  retried twice with a timeout of 60 seconds. If it still fails, the
  product receives a finding "Automatic check did not run", is withheld
  and is checked again at the next retrieval.
- **A partner list cannot be sent.** The lists of the other partners are
  still sent. One alert names every partner whose list was not sent and
  the cause. The findings remain confirmed and are sent with the next
  list.
- **The notification about new findings cannot be sent.** The alert
  states that the retrieval completed and its findings are saved.
- **The e-mail is sent before the state is recorded.** If recording
  fails, a partner may receive a list twice but never misses one.

## Model usage and cost

- **Model.** `grok-4.3` through the native n8n xAI Grok Chat Model node,
  with reasoning disabled, temperature 0 and JSON output.
- **Calls per product.** Five for each product that passes the rules:
  image description, image comparison, category check, safety
  information check and description language. A sixth call suggests a
  category when the category check raises a suspicion without naming a
  better category.
- **Recorded per call.** Check, prompt version, status, response, input
  and output tokens, duration and cost.

### How cost is calculated

Cost is calculated from the token counts recorded by the node and the
list prices of the model (1.25 USD per million input tokens, 2.50 USD
per million output tokens). The KPI page labels it "at list prices".

Limitations of the native node that determine this approach:

- The node records input and output tokens only. It records neither
  reasoning tokens nor the amount charged, and it does not report
  discounts for cached input.
- Reasoning is therefore disabled: with reasoning enabled, the provider
  charges for tokens the node does not record, and the recorded cost
  would be understated.
- The provider's API returns the exact amount charged for each request.
  The native node does not expose this value; a direct API call or a
  custom node would.
- Most input tokens of a call are fixed. In the description language
  call about 640 tokens are the instruction and the format
  instructions of the structured output parser; they are the same for
  every product. The description itself added 190 tokens on average
  and 710 at most.
- The number of tokens for a text depends on its length and its
  language.

### Measured cost

Averages from the evaluation run of prompt version 7:

| Call | Input tokens | Output tokens | Cost per call |
|---|---|---|---|
| Image description | 942 | 123 | 0.0015 USD |
| Image comparison | 1,315 | 110 | 0.0019 USD |
| Category check | 1,066 | 127 | 0.0017 USD |
| Safety information check | 760 | 83 | 0.0012 USD |
| Description language | 826 | 17 | 0.0011 USD |
| Category suggestion (9 of 94 products) | 2,695 | 51 | 0.0035 USD |

The run cost 0.72 USD for 100 products.

## Capacity

- **Changing what is checked.** A product is checked again when its
  content hash changes. A change to the fields included in the hash
  causes one re-check of the entire catalogue by the model.
- **Category suggestion.** The call receives the entire category tree
  (121 paths in the demo).

## Access

- The review pages, the decisions and the list of accepted products are
  protected by HTTP Basic Auth with one shared login.
- Decisions are recorded under the name of that login.

## Out of scope

The gate checks whether an offer is complete and consistent. The
following is not implemented:

- **Screening for prohibited content.** Images and texts are not checked
  for content that must not be published. The gate assumes a feed from
  known partners.
- **Protection against instructions in product text.** Names and
  descriptions from the feed are passed to the model unchanged. A text
  written to influence the model could suppress a finding, and a product
  without a finding is accepted without review.
- **Authentication of the feed.** The feed is retrieved over HTTP from a
  configured address without authentication or an integrity check.
- **Control over data sent to the model provider.** Product names,
  descriptions and images, and the names and addresses of manufacturers,
  are sent to the provider's API.
- **A spending limit.** The model is called for every changed product
  that passes the rules; no budget is enforced.
- **Roles and permissions.** All reviewers share one login.
- **Further legal requirements.** Of the GPSR, only the manufacturer and
  responsible person data of Article 19 (a) and (b) are checked.
  Warnings, markings and restricted products are not.
- **Removed products.** The feed carries no indicator for a removed
  product; its open findings remain.
