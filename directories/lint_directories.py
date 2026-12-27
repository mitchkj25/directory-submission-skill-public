"""Check directories.csv against SCHEMA.md. No network.

Errors break the schema. Warnings are rows worth a second look.
Exit code 1 when there is an error.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_CSV = HERE / "directories.csv"

ALLOWED = {
    "category_fit": {"", "ai-tools", "saas", "startup-launch", "seo", "mcp", "newsletter", "general"},
    "niche": {
        "", "general", "startup-launch", "consumer-apps", "saas", "ai-tools", "seo", "mcp",
        "newsletter", "dev-tools", "sports", "outdoors", "local", "pm",
    },
    "free_path": {"", "yes", "queue", "badge", "paid_only", "email_only"},
    "badge_required": {"", "yes", "no"},
    "reciprocal_required": {"", "yes", "no"},
    "account_type": {"", "none", "email", "password", "oauth"},
    "captcha": {"", "none", "arithmetic", "turnstile", "recaptcha", "hcaptcha"},
    "captcha_scan": {"", "not-seen", "turnstile", "recaptcha", "recaptcha-v3", "hcaptcha"},
    "email_verification": {"", "none", "code", "link"},
    "link_type_seen": {"", "dofollow", "nofollow", "mixed", "none", "unknown"},
    "checked_by": {"", "human", "script"},
    "hidden_ai_instructions": {"", "yes"},
}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL = re.compile(r"^https?://", re.I)
DATE_FIELDS = ("link_type_checked_on", "dr_checked_on", "last_checked_on", "ai_citations_checked_on", "url_checked_on")
INT_FIELDS = ("ai_cited_prompts", "ai_citations", "ai_cited_engines")
URL_STATUS = re.compile(r"^(?:\d{3}|timeout|dns|tls|error)?$")


def site_key(domain: str) -> str:
    parts = [part for part in domain.lower().removeprefix("www.").split(".") if part]
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def lint(rows: list[dict[str, str]]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    domains = Counter((row.get("domain") or "").strip().lower() for row in rows)
    sites = Counter(site_key((row.get("domain") or "").strip()) for row in rows)
    for number, row in enumerate(rows, start=2):
        domain = (row.get("domain") or "").strip().lower()
        where = f"line {number} ({domain or 'no domain'})"
        if not domain or "." not in domain:
            errors.append(f"{where}: domain is blank or not a hostname")
        elif domain.startswith("www."):
            errors.append(f"{where}: domain keeps www.")
        if domains[domain] > 1:
            errors.append(f"{where}: domain appears {domains[domain]} times")
        if domain and sites[site_key(domain)] > 1:
            warnings.append(f"{where}: another row is on the same site {site_key(domain)}")
        for field, allowed in ALLOWED.items():
            value = (row.get(field) or "").strip()
            if value not in allowed:
                errors.append(f"{where}: {field}={value!r} is not in SCHEMA.md")
        for field in DATE_FIELDS:
            value = (row.get(field) or "").strip()
            if value and not DATE.match(value):
                errors.append(f"{where}: {field}={value!r} is not YYYY-MM-DD")
        for field in ("submit_url", "source_url"):
            value = (row.get(field) or "").strip()
            if value and not URL.match(value):
                errors.append(f"{where}: {field} is not an http or https URL")
        for field in INT_FIELDS:
            value = (row.get(field) or "").strip()
            if value and not value.isdigit():
                errors.append(f"{where}: {field}={value!r} is not a whole number")
        if (row.get("ai_cited_prompts") or "").strip() and not (row.get("ai_citations_source") or "").strip():
            errors.append(f"{where}: ai counts need ai_citations_source and ai_citations_checked_on")
        status = (row.get("url_status") or "").strip()
        if not URL_STATUS.match(status):
            errors.append(f"{where}: url_status={status!r} is not a code or timeout, dns, tls, error")
        if status in {"404", "410"}:
            warnings.append(f"{where}: submit_url answered {status}. Find the new submit page.")
        if (row.get("link_type_seen") or "").strip() and not (row.get("link_type_checked_on") or "").strip():
            errors.append(f"{where}: link_type_seen needs link_type_checked_on")
        dr = (row.get("dr") or "").strip()
        if dr:
            try:
                float(dr)
            except ValueError:
                errors.append(f"{where}: dr={dr!r} is not a number")
            if not (row.get("dr_source") or "").strip() or not (row.get("dr_checked_on") or "").strip():
                errors.append(f"{where}: dr needs dr_source and dr_checked_on")
        submit = (row.get("submit_url") or "").strip()
        if not submit:
            warnings.append(f"{where}: no submit_url")
        elif re.fullmatch(r"https?://[^/]+/?", submit):
            warnings.append(f"{where}: submit_url is only the homepage")
        if not (row.get("free_path") or "").strip():
            warnings.append(f"{where}: free_path is blank")
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check directories.csv against SCHEMA.md.")
    parser.add_argument("--csv", default=str(DEFAULT_CSV))
    parser.add_argument("--warnings", action="store_true", help="Print every warning, not only the count.")
    args = parser.parse_args(argv)
    with open(args.csv, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    errors, warnings = lint(rows)
    for line in errors:
        print("ERROR " + line)
    if args.warnings:
        for line in warnings:
            print("WARN  " + line)
    print(f"{len(rows)} rows, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
