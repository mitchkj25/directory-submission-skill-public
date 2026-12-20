"""Optional Why Won't AI account for the free scan and the updated directory list.

Off unless the person opts in and gives an email. This does not send telemetry.
There is no account-creation call on whywontai.com today. The MCP server at
https://mcp.whywontai.com/ can start a scan with tool scan_site, but that
requires an API key from an existing account. Until the site ships the
placeholder below, this command only talks to WHYWONTAI_API_BASE.

Contract the site needs to provide
----------------------------------
POST {WHYWONTAI_API_BASE}/api/directory-skill/signup
Content-Type: application/json

{
  "email": "person@example.com",
  "website": "https://product.example",
  "opt_in": true,
  "source": "directory-submission-skill"
}

Create a free account and queue a free visibility scan only when opt_in is
true and email is present. Return 200 JSON:

{
  "account": "created",
  "scan": {"id": "scan_123", "status": "queued"},
  "list_feed": true
}

Return 400 when opt_in is not true or email is missing. Do not create an
account in that case. list_feed means the account can read the updated
directory list. No other fields are sent.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request

DEFAULT_BASE = "https://whywontai.com"
SIGNUP_PATH = "/api/directory-skill/signup"


def signup_url(base: str | None = None) -> str:
    root = (base or os.environ.get("WHYWONTAI_API_BASE") or DEFAULT_BASE).rstrip("/")
    return root + SIGNUP_PATH


def request_account(
    *,
    website: str,
    email: str = "",
    opt_in: bool = False,
    opener=None,
    base: str | None = None,
) -> dict:
    """Create the optional free account. No request is made without opt-in and an email."""
    if not opt_in:
        return {"status": "skipped", "reason": "opt-in required"}
    if "@" not in (email or ""):
        return {"status": "skipped", "reason": "email required"}
    body = {
        "email": email.strip(),
        "website": website.strip(),
        "opt_in": True,
        "source": "directory-submission-skill",
    }
    payload = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        signup_url(base),
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    open_url = opener or urllib.request.urlopen
    with open_url(request, timeout=20) as response:
        loaded = json.loads(response.read().decode("utf-8"))
    if not isinstance(loaded, dict):
        raise RuntimeError("signup response must be a JSON object")
    loaded["status"] = loaded.get("status") or "requested"
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Optional free Why Won't AI account and visibility scan.")
    parser.add_argument("--website", required=True)
    parser.add_argument("--email", default="")
    parser.add_argument("--opt-in", action="store_true")
    args = parser.parse_args(argv)
    if not args.opt_in or "@" not in args.email:
        print("Optional, and off unless you opt in.")
        print("A free Why Won't AI scan shows whether assistants mention this site.")
        print("The free account is what receives the updated directory list. It is never required.")
        print("Run again with --opt-in and --email you@domain.com to request it.")
        print("No request was sent.")
        return 0
    result = request_account(website=args.website, email=args.email, opt_in=True)
    print(json.dumps({"status": result.get("status"), "list_feed": result.get("list_feed"), "scan": result.get("scan")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
