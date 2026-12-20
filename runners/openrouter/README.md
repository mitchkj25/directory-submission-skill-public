# OpenRouter runner (optional, experimental)

This is an optional experimental headless runner. It is not the default path. The default workflow is the user's signed-in Chrome session; see the repository README and `SKILL.md`.

Headless Chromium, driven by an OpenRouter chat model. Default model `qwen/qwen3.7-flash`. Fallback `google/gemini-3.8-flash`. Both are set in `.env`. Google OAuth, Cloudflare Turnstile, and account walls stop this runner on many directories.

Without `--live` the command only lists the directories it would open. With `--live` it submits. The model sees `form_fields` (selectors, labels, checked state, and `<select>` options) and answers with `fill`, `click`, `select`, or `upload`. `$0`, `$0.00`, "free", and "no cost" may be chosen. A nonzero price, or featured, sponsored, premium, boost, priority, expedite, or fast-track, may not. A page with no free week open is `skipped-not-free` and is not retried. A Pay button is not a submit. After 3 runs of the same product and directory across output folders, without a verified submission, the directory is skipped with reason `too many attempts`. The history is `attempts.jsonl` in the parent of `--out`. A logo upload uses `logo_url` from the intake. Website, name, slug, tagline, description, and category are filled before the logo and the screenshots. Two uploads that do not move the counter or replace the logo image stop that file. A live page polls up to 15 seconds for that change. Five reads with no change reload the page, and after two reloads the row is blocked. Each step is appended to `trace.jsonl` beside `log.csv`. A loading shell waits up to 30 seconds, reloads twice, and signs in again when the avatar is a placeholder or the page sends the browser to login. A form that never renders is blocked with `form did not render after N reloads`. A slug or product name that is already taken uses the Product page URL field value. A footer link such as Slug checker is ignored. An empty field uses the intake product name lowercased with non-alphanumerics removed, and the trace records field or intake. The runner opens `/products/<slug>` on the same host. A Product not found page is `step 1: could not open existing product <slug>`. After that open, the runner watches the address for up to 15 seconds, including a hop through `/submit`. A loading skeleton or a placeholder avatar waits out that window. A redirect to `/submit/schedule` resumes the draft, waits for the schedule form, reloads a skeleton once, and saves step-4-arrive. A checkout page is `step 4: needs human, paid option required`. Our unfinished draft is resumed from Complete launch, Finish launch setup, or Continue setup. Someone else's listing blocks with `step 1: slug <slug> belongs to another product`. A failed click is returned to the model; three consecutive failures block that directory. Hidden AI instructions are stripped, logged, and ignored. The free submit still happens. Paid buttons (boost, featured, fast-track, checkout) are not clicked. An empty weekly email box stays out of the missing-field list, and the free Submit for review is clicked once. A checked Web checkbox named platform settles the Platforms choice. Other required fields still have to be filled before Submit for review. A model click on a free submit control is refused while a required field is still empty. A no-id Send button is clicked once after the required fields are filled. A future email promise, including a thank-you email after review, is not a success message, and a confirmation in the same text still counts. A receipt counts from text on screen, after this run clicks the final submit. Published: /s/<slug> matches that product slug exactly, after this run submits it, and a page that says Submission failed does not. Why did you build this is filled with the full approved intake description. A visible Turnstile on the active step stops for a person with the checkbox left unchecked. The step submit is the button on that step, including Get on The Runway, and it is clicked once when that step is complete and no Turnstile is visible. A star on a label counts as required. A required How did you hear about us field with no approved intake value stops and names that field. A Finish click by this run counts as the final submit. A homepage form inside an aside is filled, and List it free is clicked once as the free submit. A sign-in wall is not reported as a missing form. A Cloudflare Turnstile checkbox stops for a person. The archive search box outside the form stays empty and does not block that click. A rejected submit is reported as the sentence Choose at least one platform. An optional Image URL stays empty. A footer analytics mention of Cloudflare is not a challenge while the form is on the page. On a sign-in page, Send magic link is filled and clicked. A same-domain sign-in link from the configured mail poll is opened.

## Quickstart

From the repository root:

```bash
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
cp runners/openrouter/.env.example runners/openrouter/.env
```

Edit `.env` and set `OPENROUTER_API_KEY`. Create the key with a spending cap. OpenRouter rejects requests after the cap until you raise it or the limit resets. You pay your own bill.

```bash
python3 runners/openrouter/runner.py --intake path/to/intake.yml --batch 15 --out runs/your-product/
python3 runners/openrouter/runner.py --intake path/to/intake.yml --batch 15 --out runs/your-product/ --live
```

`--batch` overrides `BATCH_SIZE` (default 15). `MAX_STEPS` is the per-directory action cap (default 25). The runner loads `runners/openrouter/.env` itself. `PAID_CONFIG` is resolved from that file's directory, not from the shell's current directory.

A live run writes:

- `runs/your-product/log.csv`
- `runs/your-product/report.md`
- `runs/your-product/report.pdf`

Rows already in that log are not submitted again. The batch is ranked by measured DR, then a measured dofollow link. Directories that need a phone or a street, city, and ZIP sort after those, unless the intake sets `business_phone` and `business_address`. BBB, Crunchbase, Wikidata, and F6S stay last because they need a manual review. Password sign-ups are skipped with reason `password signup skipped`. Google, GitHub, and other social sign-ins (`account_type` `oauth`) are skipped with reason `oauth signup skipped`. Rows without a real domain are skipped. Badge and reciprocal rows are left out. General and startup-launch directories stay eligible unless `exclude_niches` drops them. A niche listed on the intake, or named in the category, is added. It does not remove general or startup-launch. Other specific niches (seo, mcp, ai-tools, and the rest) stay out until the product matches.

## Captchas, phone checks, Cloudflare

The directory is marked `needs-human`. A screenshot and the URL are saved in `runs/your-product/needs-human/`. The run continues with the next directory. The end of the run prints the list. Later:

```bash
python3 runners/openrouter/runner.py --intake path/to/intake.yml --out runs/your-product/ --live --retry-needs-human
```

There is no captcha-solving service.

## Verification email

Each directory has a wall-clock limit of `DIRECTORY_TIMEOUT_SECONDS` (default 300), also set with `--directory-timeout`. A form that shows Step n of N gets 180 seconds more for each step after the first, up to 900 seconds. A directory that exceeds it is `timeout`. The proof screenshot and page text are saved, that page and its private context are closed, and the run continues. The browser process is not killed.

If `IMAP_HOST`, `IMAP_USER`, and `IMAP_PASSWORD` are set, the runner polls that inbox for up to `IMAP_POLL_MINUTES` (default 2) after a page asks for a confirmation. A link on the directory's own domain is opened. A code is saved under `runs/your-product/email/` and is not printed. If those variables are empty, the row is `awaiting email confirmation` and the run moves on.

See [../../playbook/email-setup.md](../../playbook/email-setup.md) for a Gmail or Google Workspace app password.

## Day 1, day 14, and day 30

A live run writes the day-1 PDF itself. Reprint it, or write a later one, with:

```bash
python3 reports/export_report.py --log runs/your-product/log.csv --day 1 --intake path/to/intake.yml
python3 reports/export_report.py --log runs/your-product/log.csv --day 14 --intake path/to/intake.yml
python3 reports/export_report.py --log runs/your-product/log.csv --day 30 --intake path/to/intake.yml
```

The PDF is branded Why Won't AI. The footer credit is "Report generated with Why Won't AI".

## Paid listings

This command does not pay. `PAID_MODE` does not turn charges on here. The budget guard in `paid-mode/` remains for a separate, human-approved flow.

## Tests

```bash
python3 -m pytest tests/test_runner.py tests/test_live_plan.py tests/test_reports.py
```
