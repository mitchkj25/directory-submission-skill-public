# Contributing

Corrections are welcome. A change to `directories/directories.csv` needs a link to the page that shows the fact: the submit page, the pricing page, or the listing where you read `rel`.

Run `python3 directories/lint_directories.py` before you open a pull request that changes the list. It must report 0 errors.

## What to include

- The directory name and domain.
- The URL you opened, and the date.
- For a link type: the `rel` value on the visit link, not a slogan from the homepage.
- For DR: the tool you used and the date. If you did not measure it, leave `dr` blank.
- For a free path: quote the pricing line that says it is free, queued, badge-gated, or paid.

## What to leave out

- Email addresses, account names, passwords, verification codes, and vault ids.
- Notes about a private product, a personal name, or a specific brand's submission.
- Card numbers. Paid-mode files never store them.
- Copied DR numbers from a roundup or from the directory's own marketing.

## Behavior changes

The default stays: free listings, no badge, no captcha solver, no telemetry, paid mode off, a normal browser user agent. A pull request that flips one of those defaults needs a clear reason in the description.

Issues for a wrong row, a new directory, or a dead submit URL are the right channel. There is no promised response time. Support is community-only. People who want the work done for them can use the planned done-for-you prices in the README once that offer exists.

By contributing, you agree that code and docs are MIT and that directory rows you add are CC BY 4.0, the same as the rest of the list.
