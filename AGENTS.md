# Agent instructions

This repo is the directory submission skill. Read `SKILL.md` first and follow it.

- The default path is the user's own signed-in Chrome session.
- For a sign-in, a CAPTCHA, or a 2FA or phone code, bring that tab to the front, let the user do that step, then finish the submission.
- Run `python3 queue_cli.py doctor --intake intake.yml` before `init`.
- Record each directory with `queue_cli.py record` before you open the next one.
- Never commit an intake file, a run folder, or any email, password, or code.
- Run `python3 -m pytest` and `python3 directories/lint_directories.py` before you commit a change.
