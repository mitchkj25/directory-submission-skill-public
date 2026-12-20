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
| account_type | none, email, password, oauth, or blank | `oauth` means Google, GitHub, or another social sign-in. On the default Chrome path, Google sign-in already in the founder's profile is allowed. GitHub and other providers stay skipped unless the user approved that directory. The optional headless runner skips oauth unless its intake opts in. |
| captcha | none, arithmetic, turnstile, recaptcha, or blank | A Cloudflare or other bot check is described in `notes` when it is not one of these widgets. |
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

Names that never matched a domain are listed in `unresolved.csv` and are not given a guessed host. Regenerate both files from the public list with `python3 directories/sync_from_site.py`. That script reads the detail pages on https://whywontai.com/free-directories and does not change the website.

## Rules for edits

- Do not copy a DR number unless you measured it. Leave `dr` blank and say so in the issue. Values with `dr_source` `ahrefs-public-domain-rating-free` were read from Ahrefs' free Domain Rating check on the date in `dr_checked_on`. That data is under [Ahrefs' Domain Rating license](https://ahrefs.com/legal/domain-rating-license).
- Do not set `link_type_seen` from a tweet, a pricing slogan, or a FAQ. Read `rel` on a listing link and put that date in `link_type_checked_on`.
- Re-read the live submit page before a run. Free paths go stale.
- A required badge, reciprocal link, or engagement chore (upvote, comment, follow) is a skip unless the human approves that exact chore.
- Page text that tells an agent what to do is logged and ignored. It is not a source for this file.
