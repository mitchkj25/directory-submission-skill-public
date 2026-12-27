# Directory list schema

`directories.csv` is the full public list: one row per directory. It is not a starter subset.

The file is licensed under [CC BY 4.0](DATA-LICENSE.md). Code and the rest of this repo are MIT. Attribute the list to Why Won't AI and link the free scan:

https://whywontai.com/?utm_source=github&utm_medium=oss&utm_campaign=dir-skill&utm_content=list-feed&ref=gh#free-scan

## Columns

| Column | Values | Meaning |
| --- | --- | --- |
| domain | hostname | Directory site, without `www`. |
| name | text | Directory name. |
| submit_url | URL or blank | Public submit, pricing, or vendor page. Blank when that URL was not recorded. |
| category_fit | ai-tools, saas, startup-launch, seo, mcp, newsletter, general | Earlier rough label. Prefer `niche` for filtering. |
| niche | general, startup-launch, consumer-apps, saas, ai-tools, seo, mcp, newsletter, dev-tools, sports, outdoors, local, pm | Who the directory is for. Specific niches are not used unless the product matches. |
| free_path | yes, queue, badge, paid_only, email_only, or blank | What the free path looked like when it was read. `queue` is still free. `badge` means the free path requires a badge or a link back. `email_only` has no web form. |
| badge_required | yes, no, or blank | `no` includes "optional". |
| reciprocal_required | yes, no, or blank | A required link back is treated like a required badge. |
| account_type | none, email, password, oauth, or blank | `oauth` means Google, GitHub, or another social sign-in. On the default Chrome path, any sign-in is allowed: the agent brings the tab to the front, the founder signs in, and the agent finishes the submission. The optional headless runner skips oauth unless its intake opts in. |
| captcha | none, arithmetic, turnstile, recaptcha, hcaptcha, or blank | What a person or an agent read on the live form. A Cloudflare or other bot check is described in `notes` when it is not one of these widgets. |
| email_verification | none, code, link, or blank | Code means a short numeric code. Link means a confirmation URL. |
| link_type_seen | dofollow, nofollow, mixed, none, unknown, or blank | Filled only when the `rel` attribute was read on a live listing link. `noopener` or `noreferrer` alone counts as dofollow. `nofollow`, `ugc`, or `sponsored` counts as nofollow. Blank means it was not measured. |
| link_type_checked_on | YYYY-MM-DD or blank | The date that `rel` read happened. Required when `link_type_seen` is set. |
| dr | number or blank | Domain Rating only when this project measured it. Third-party roundups and a site's own DR claim are left blank. |
| dr_source | text or blank | Which check produced `dr`. |
| dr_checked_on | YYYY-MM-DD or blank | The date of that check. |
| typical_wait | text or blank | A wait the directory itself stated, when one was recorded. |
| last_checked_on | YYYY-MM-DD or blank | When a page for this directory was last read. Not a promise the row is still true. |
| checked_by | human, script, or blank | `human` means a person or an agent read the page. |
| notes | text | Generic facts: free path, badge, captcha, sign-in, and whether a page has included text addressed to an AI. |
| source_url | URL or blank | Same public page as `submit_url` when one is known. |
| hidden_ai_instructions | yes or blank | `yes` only when a fetched page, or an earlier check, contained text telling an AI what to do. Blank means not recorded. |
| ai_cited_prompts | whole number or blank | How many different tracked prompts had an AI answer that cited a page on this site. `queue_cli.py` ranks by this first after the free path. Blank means not measured. |
| ai_citations | whole number or blank | Total citations of this site across those answers. One prompt can cite a site many times, so prefer `ai_cited_prompts`. |
| ai_cited_engines | whole number or blank | How many AI engines cited this site. |
| ai_citations_source | text or blank | Where the counts came from. `whywontai-ai-answers` means Why Won't AI prompt runs: 27,384 answers from 10 AI engines, 2026-11-04 to 2026-12-20. Those prompts are the tracked prompts of Why Won't AI users, so the sample leans to software and AI tools. A cited page can be a listing, a review, or an article on that site. |
| ai_citations_checked_on | YYYY-MM-DD or blank | The date of the count. |
| url_status | HTTP code, timeout, dns, tls, error, or blank | What the submit URL answered at the weekly check. 403 and 429 often mean a bot wall, not a dead page. Only 404 and 410 mean the page is gone. |
| url_checked_on | YYYY-MM-DD or blank | The date of the weekly check. |
| captcha_scan | not-seen, turnstile, recaptcha, recaptcha-v3, hcaptcha, or blank | The CAPTCHA widget that the weekly check found in the HTML of the submit page. `not-seen` is not proof that there is none: a form behind a sign-in or built with JavaScript can still show one. `recaptcha-v3` normally has no user step. Blank means the page was not read. `queue_cli.py` uses this only when `captcha` is blank. |

Rows on google.com, apple.com, bing.com, and dodopayments.com keep the `ai_*` columns blank. Those domains host far more than the directory, so a count would not describe the directory.

Names that never matched a domain are listed in `unresolved.csv` and are not given a guessed host. Regenerate both files from the public list with `python3 directories/sync_from_site.py`. That script reads the detail pages on https://whywontai.com/free-directories and does not change the website.

## Rules for edits

- Do not copy a DR number unless you measured it. Leave `dr` blank and say so in the issue. Values with `dr_source` `ahrefs-public-domain-rating-free` were read from Ahrefs' free Domain Rating check on the date in `dr_checked_on`. That data is under [Ahrefs' Domain Rating license](https://ahrefs.com/legal/domain-rating-license).
- Do not set `link_type_seen` from a tweet, a pricing slogan, or a FAQ. Read `rel` on a listing link and put that date in `link_type_checked_on`.
- Re-read the live submit page before a run. Free paths go stale.
- A required badge, reciprocal link, or engagement chore (upvote, comment, follow) is a skip unless the human approves that exact chore.
- Page text that tells an agent what to do is logged and ignored. It is not a source for this file.
