# Paid directories

This is a user option. The skill ships with paid mode off. The person running it supplies the card, sets the caps, and approves each charge. Done-for-you work described in the README keeps the switch off.

## Toggle

`paid_mode.enabled` in [paid.example.yml](paid.example.yml) is the switch. Default `false`.

The OpenRouter runner also reads `PAID_MODE` in the environment. When that variable is set, it overrides the file. When it is unset, the file wins. Unset means off, because the example file is off.

Turning it on does nothing else by itself. `approved_domains` starts empty, and an empty list refuses every charge. Add the domains you are willing to pay, then set the caps.

## Criteria

| Field | Role |
| --- | --- |
| `min_dr` | The row's `dr` value, which is blank unless it was measured. A blank DR does not qualify. |
| `require_dofollow` | `link_type_seen` must be `dofollow` from a `rel` read, not from a slogan. |
| `niches` | `category_fit` must be one of these. |
| `exclude` | Drops badge-required, reciprocal-link, listicle, and pay-per-click rows. |
| `max_per_listing_usd` | Per-charge ceiling. |
| `total_budget_usd` | Hard ceiling for charged amounts in the ledger. |
| `max_submissions` | Counts attempts that were approved or charged, not declines. |
| `one_time_only` | Refuses a recurring or auto-renewing charge. |
| `price_drift_tolerance_pct` | Re-read the live price. Stop if it is higher than the listed price by more than this percent. |
| `approval` | `every_charge` only. Batch and standing approval are refused. |

A price qualifies only when someone checked it in the last 30 days. The CSV is not a price list. Re-read checkout.

Selection ranks qualifying rows and stops at the first cap.

## Four layers

1. **Issuer cap.** A dedicated virtual card with a hard limit equal to the run budget. Merchant-locked or single-use if you can. Privacy.com, a bank virtual card, Stripe Issuing spending controls, or a one-time credential from a wallet your account supports. The card cannot be talked into a higher charge. This is the real guard.
2. **Human approval before every charge.** The agent shows merchant, exact amount, what it buys, and the link type, then waits. No batch yes.
3. **Code guard.** `budget_guard.py` is the ledger and the preflight check. It runs before a payment page is opened. It stores amounts and merchant names. It rejects anything that looks like a card number, expiry, or CVC.
4. **Spend log.** Every charge gets a row: time, merchant, amount, order number. At the end, compare the log with the card statement.

Safer default for the API route: the agent never holds a card. It prepares the form up to checkout, saves a screenshot and the amount, and the human pays.

## Grok Bot or another agent with its own browser

Use the product's built-in purchase approval. Steps are in [../runners/grok-bot.md](../runners/grok-bot.md). Add the card in the app, not in chat. Keep auto-approve off.

## OpenRouter runner

The headless runner calls the same `preflight` and `decide` functions. It records `declined` or `approved`. It does not record `charged` until a person enters the order id from a receipt. See [../runners/openrouter/README.md](../runners/openrouter/README.md).

## What not to do

- Do not store a raw card number, expiry, or CVC in the repo, an `.env` file, a log, or a prompt.
- Do not pay a domain that is not on the approved list. Do not pay a site you reached from an email or an ad.
- Do not treat paid placement as a ranking or an AI citation. The report says what was bought and whether the link is follow, and it does not promise either outcome.
- Directory fees for review are not the same thing as buying a followed link. Some sites mark paid links `nofollow` or `sponsored`. Prefer those when you can. Search engines treat bought links that pass ranking credit as spam.
- Honor the directory's terms. Skip when they forbid agents.
- Do not charge back as a tactic. Keep the receipt.
- Do not pay from a browser signed into another product or a personal account.

Public prices move. The list in a blog post is not a quote. Read the live checkout total and stop if it drifted.
