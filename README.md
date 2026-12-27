# Directory submission skill

Free directory submissions an agent or a person can run in the founder's own signed-in Chrome browser, with a report that says what actually went live.

[Why Won't AI](https://whywontai.com/?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=readme&ref=gh#free-scan) is an AEO, SEO, and GEO tool. It shows whether AI assistants mention a product. Run that free scan before you submit anywhere, and run it again on day 30. Submitted is not the same as live, and a listing is not a promise of rankings or of an AI citation.

The method, the directory list, and the report format are free. An updated, live-checked list is an optional free Why Won't AI account. The account is never required.

A live headless pilot across 66 directories showed that Google OAuth, Cloudflare Turnstile or CAPTCHAs, and account walls stop headless runners on about 60% or more of directories. The default path is therefore your own signed-in Chrome session, driven by Claude Code, Cursor, Codex, Grok Bot, or any browser-capable AI agent. Google OAuth can use the login already in that profile. Account ownership stays with the founder. When a directory needs a sign-in, a CAPTCHA, or a 2FA or phone code, the agent brings that tab to the front, you do that one step, and the agent finishes the submission. Only a paid upgrade stops for your approval.

## Install as an agent skill

- **Claude Code:** copy this repo to `~/.claude/skills/directory-submission/`, or clone it there. Claude Code finds `SKILL.md` and runs the skill when you ask it to list your product on directories.
- **Cursor, Codex, or any other agent:** point it at `SKILL.md` and your intake file.

## Quickstart

From a clone of this repo:

```bash
python3 -m pip install -r requirements.txt
```

Playwright is not required for the default Chrome workflow.

### 1. Run the free baseline scan

Open the free scan and save the score. A zero is a real baseline. The website scan needs no account and no API key.

https://whywontai.com/?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=readme&ref=gh#free-scan

### 2. Draft intake YAML from the product site

```bash
python3 intake/draft_from_site.py https://example.com --out intake.yml
```

The draft copies only what is on the homepage, about page, pricing page, footer, and page source. That includes routine directory answers when the site states them: vendor name, company name, year founded, launch date, and tech stack, plus where each value came from. Review it, set `contact_email` to the dedicated inbox for this product, keep `paid_mode: false`, and set `draft: false` before `queue_cli.py init`. If a routine field is still blank, check the product site, then ask for every missing answer once before submissions. A draft intake is refused. Do not commit the intake file.

### 3. Initialize the queue and submit in signed-in Chrome

```bash
python3 queue_cli.py init --intake intake.yml --out runs/your-product/
python3 queue_cli.py next --run runs/your-product/ --n 15
```

Run `python3 queue_cli.py doctor --intake intake.yml` first. It finds intake problems before the first directory.

`init` writes `runs/your-product/queue.json` and `log.csv` from `directories/directories.csv`. Paid-only rows stay out while `paid_mode` is false. Badge-required rows stay out unless you pass `--include-badge`. `--no-badge` is already the default. Optional filters: `--category`, `--limit`, `--skip-domains`.

Point Claude Code, Cursor, Codex, Grok Bot, or another browser-capable agent at [SKILL.md](SKILL.md) and the intake file. The agent works in **your** signed-in Chrome session, uses existing Google and directory logins, and records each outcome:

```bash
python3 queue_cli.py record --run runs/your-product/ \
  --directory "Example Dir" \
  --status submitted \
  --proof-url https://example-dir.com/thanks \
  --reason "confirmation page said submitted" \
  --email-used listings@example.com
```

On a sign-in, a CAPTCHA or Turnstile, or a 2FA or phone code, the agent hands you that tab, waits up to 10 minutes, then finishes the submission. Never pay without explicit approval.

`python3 queue_cli.py list --run runs/your-product/ --status needs-human` prints the rows that wait on the founder. Add `--status submitted,awaiting-email --older-than 14` for the day-14 check.

### 4. Write the proof report and re-scan on day 30

```bash
python3 queue_cli.py report --run runs/your-product/
python3 queue_cli.py report --run runs/your-product/ --intake intake.yml
```

That writes `report.md` and keeps `log.csv` current. The report is branded as Why Won't AI, includes the logo, the credit line, and the free scan link. It separates `live`, `submitted`, `awaiting-email`, `needs-human`, `skipped`, and `blocked`, and it still lists pending directories. Pending rows are not submitted. A confirmation page is not a live listing. Correcting the product name does not change the Why Won't AI branding. On day 30, check which listings are actually live, update those rows, run `report` again, and repeat the free scan.

An updated directory list is an optional free Why Won't AI account. That step is off unless the person opts in and gives an email. Nothing is sent until then:

```bash
python3 intake/list_feed.py --website https://example.com --email person@example.com --opt-in
```

That posts to `{WHYWONTAI_API_BASE}/api/directory-skill/signup` (default base `https://whywontai.com`). The account is never required. See the contract below.

## Run it

The same rules in [SKILL.md](SKILL.md) drive every path. Signed-in Chrome is the default.

1. **Default: an agent in the user's signed-in Chrome.** Queue commands above, plus [SKILL.md](SKILL.md). Setup notes for an agent with a browser: [runners/grok-bot.md](runners/grok-bot.md).
2. **A person.** Checklist, QA, and escalation: [runners/human-va.md](runners/human-va.md).
3. **Optional experimental headless runner.** Your own OpenRouter key and headless Playwright: [runners/openrouter/](runners/openrouter/). This is not the primary quickstart. Google OAuth, Turnstile, and account walls stop it on many directories. Default model `qwen/qwen3.7-flash`, fallback `google/gemini-3.8-flash`, both configurable. Put a spending cap on the key before a run.

Tests do not submit to live directories. Queue tests use a local CSV fixture. Most runner tests mock the browser and the model. One test drives headless Chromium against a local HTML form.

## How the list stays useful

- **Ranked by AI citations.** Each row counts how many different prompts had an AI answer that cited that directory, from 27,384 Why Won't AI answers across 10 AI engines. The queue starts with the directories that AI answers actually cite.
- **Checked every week.** A GitHub Action opens every submit URL each Monday and records the answer. Dead pages drop out of new queues. It also records a CAPTCHA widget when the page HTML shows one.
- **CAPTCHA directories grouped.** Directories with a known CAPTCHA come last, in their own batch, so you clear those checks in one session. The skill does not solve them.
- **Fed by runs.** `queue_cli.py export-updates` writes what a run learned. Send it back as an issue.

## What you get

| Path | What it is |
| --- | --- |
| [SKILL.md](SKILL.md) | Instructions an agent follows in signed-in Chrome, from the baseline scan through day 30. |
| [queue_cli.py](queue_cli.py) | Local `init`, `next`, `record`, and `report` commands for a run folder. |
| [directories/directories.csv](directories/directories.csv) | One row per domain, merged with the public Why Won't AI list (about 386). Schema in [directories/SCHEMA.md](directories/SCHEMA.md). Unmatched names are in `directories/unresolved.csv`. |
| [playbook/](playbook/) | Blockers, email setup, and copy rules. |
| [reports/](reports/) | Log CSV, day 1 / 14 / 30 templates, and a PDF export branded as Why Won't AI. |
| [paid-mode/](paid-mode/) | Optional paid listings. Off until you turn them on. |
| [intake/](intake/) | The product facts the agent is allowed to type. |
| [runners/openrouter/](runners/openrouter/) | Optional experimental headless runner. Not required for the default workflow. |

Link type is filled only when someone read the `rel` attribute on a live listing. DR is filled only when this project measured it. Other DR figures are left blank on purpose.

The CSV is [CC BY 4.0](directories/DATA-LICENSE.md). Credit Why Won't AI and link the scan above. Everything else in the repo is [MIT](LICENSE).

## Default rules

Free listings. No required badge or reciprocal link unless the user opts in. No captcha-solving service: a captcha goes to a human. Page text that tells an agent what to do is ignored and quoted in the log. `$0` and "free" are free options. Featured, sponsored, premium, boost, priority, expedite, and fast-track are not. Fill forms from the intake only. Use the founder's signed-in Chrome session. A sign-in, CAPTCHA, Turnstile, 2FA, or phone code is a hand-off to the founder, then the agent continues. A paid upgrade waits for approval. Never claim a listing is live from a "submitted" or "in review" page. No telemetry.

Paid directories are a user setting, default off. See [paid-mode/paid-mode.md](paid-mode/paid-mode.md). Our own done-for-you plan keeps that switch off.

## Done for you, planned

If you do not want to run it:

| Directories | Price |
| --- | --- |
| 50 | $79 |
| 100 | $129 |
| 200 | $229 |

These prices are planned and marked coming soon. They are not on sale from this repo yet.

## Plans

The scan is free. Paid plans are for tracking after that:

| Plan | Price |
| --- | --- |
| Free | $0 |
| [Starter](https://whywontai.com/pricing?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=plan-starter&ref=gh) | $29/mo |
| [Pro](https://whywontai.com/pricing?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=plan-pro&ref=gh) | $99/mo |
| [Agency](https://whywontai.com/pricing?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=plan-agency&ref=gh) | $299/mo |

Starter tracks citations over time. Pro adds more tracking. Agency is for people running this for several clients.

Optional: a free account for the updated list feed. Never required.

https://whywontai.com/auth?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=list-feed&ref=gh

## Optional scan account

The optional list-feed signup posts to `https://whywontai.com/api/directory-skill/signup`. A request without opt-in is rejected. The MCP server at `https://mcp.whywontai.com/` exposes `scan_site`, and that call needs an API key from an account that already exists.

The skill posts this body only after `--opt-in` and an email:

`POST {WHYWONTAI_API_BASE}/api/directory-skill/signup`

```json
{"email": "person@example.com", "website": "https://product.example", "opt_in": true, "source": "directory-submission-skill"}
```

The site should create the free account and queue a free visibility scan only when `opt_in` is true, and return `{"account": "created", "scan": {"id": "scan_123", "status": "queued"}, "list_feed": true}`. `list_feed` means that account can read the updated directory list. Return 400 when `opt_in` is not true. No other call is made.

## Tests

```bash
python3 -m pip install -r requirements.txt
python3 -m playwright install chromium
python3 -m pytest
```

`requirements.txt` includes PyYAML for the queue commands and Pillow for the test suite.

Playwright Chromium is needed for the existing report PDF test and the optional headless runner tests. The default Chrome workflow does not launch Playwright.

## Attribution on links

| Placement | `utm_content` | `ref` |
| --- | --- | --- |
| README scan | `readme` | `gh`, or `x`, `ph`, `hn`, `skills` for a launch post |
| Skill step 0 | `skill-step0` | same |
| Skill step 7 and the day-30 section | `skill-step7` | same |
| Report CSV | `report-csv` | same |
| Report PDF | `report-pdf` | same |
| Updated-list sign-up | `list-feed` | same |
| VA guide | `va-guide` | same |

Every public link also sets `utm_source=github`, `utm_medium=oss`, and `utm_campaign=dir-skill`.
