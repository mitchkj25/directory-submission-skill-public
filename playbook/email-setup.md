# Email setup

Use a dedicated inbox first. Verification codes and confirmation links stay out of a personal mailbox, a program can read them, and a mistake is limited to that inbox.

One inbox per product. The same address on every form. The log maps directory to address. Delete or rotate the inbox when the project ends.

## Options

| Option | How it works | Trade-offs |
| --- | --- | --- |
| The agent's own mailbox | Some agents, including Grok Bot, give the agent its own address. The agent reads that inbox for codes and confirmation links. | Simplest. The address is often on a shared mail domain, so a few directories reject it. Never publish the address in this repo or in a log you commit. |
| [AgentMail](https://www.agentmail.to/) | Programmatic inboxes made for agents. You can create an inbox with an API call and use your own domain. Their pricing page has described a free tier and a paid developer plan. Check the current limits before you rely on them. | Best fit for the OpenRouter runner, because it can read mail through an API. A third party sees the mail. |
| Domain alias or catch-all | Create something like `listings@yourdomain` and forward it to a mailbox the runner can read. Cloudflare Email Routing is one way if the domain is already there. | Looks like a normal work address and survives changing agents. Needs DNS access and a mailbox to receive. Forwarding can delay a code past the site's timer. |
| Google sign-in | On the default Chrome path, use the Google account already signed in to the founder's Chrome profile. On the optional headless runner, Google stays off unless the intake opts in. | The founder keeps the account. A phone-approval prompt still pauses for the human. |

## Defaults

1. No account, if the form allows it.
2. The dedicated inbox (agent mailbox, AgentMail, or the domain alias).
3. The product's own domain address, if the directory rejects the dedicated inbox as disposable and the human provided that address in the intake.
4. Google sign-in in the founder's signed-in Chrome session, when the directory offers it.
5. Any other sign-in (GitHub, Microsoft, a password account): the agent brings the tab to the front, the user signs in, and the agent finishes the submission. It is `needs-human` only if the sign-in is not done in 10 minutes.

Do not send passwords in chat. A shared password manager is for the human and the VA, not for the git repo.

## IMAP for the OpenRouter runner

The live runner can read confirmation mail if you set these in `runners/openrouter/.env`. Leave them empty and the runner records `awaiting email confirmation` instead of waiting.

| Variable | Example |
| --- | --- |
| `IMAP_HOST` | `imap.gmail.com` |
| `IMAP_USER` | the dedicated address |
| `IMAP_PASSWORD` | an app password, not the account password |
| `IMAP_FOLDER` | `INBOX` |
| `IMAP_POLL_MINUTES` | `2` |

Gmail and Google Workspace both use `imap.gmail.com` on port 993 (IMAP over SSL).

1. Turn on 2-step verification for that Google account.
2. Open the Google account, then Security, then App passwords. Create one named for this runner. Google shows a 16-character password once.
3. Put that password in `IMAP_PASSWORD`. Do not commit `.env`.
4. In Gmail settings, enable IMAP (Settings, See all settings, Forwarding and POP/IMAP).
5. On a Workspace account, an admin may have to allow IMAP and app passwords before step 2 exists. Use a dedicated user, not a personal mailbox.

The runner only opens a confirmation link whose host is the directory it just submitted to. A numeric code is written under `runs/<slug>/email/` and is not printed.
