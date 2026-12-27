"""Rebuild directories.csv from the public Why Won't AI directory list.

Reads https://whywontai.com/free-directories detail pages, keeps rows already
in this file when the domain matches, and adds site-only domains. A name with
no domain is attached only when that name matches a site title. Everything
else is written to unresolved.csv instead of being guessed.

Does not change the website.
"""

from __future__ import annotations

import csv
import html
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "directories" / "directories.csv"
UNRESOLVED_PATH = ROOT / "directories" / "unresolved.csv"
SITEMAP = "https://whywontai.com/sitemap.xml"
CHECKED_ON = "2026-12-14"
COLUMNS = [
    "domain",
    "name",
    "submit_url",
    "category_fit",
    "niche",
    "free_path",
    "badge_required",
    "reciprocal_required",
    "account_type",
    "captcha",
    "email_verification",
    "link_type_seen",
    "link_type_checked_on",
    "dr",
    "dr_source",
    "dr_checked_on",
    "typical_wait",
    "last_checked_on",
    "checked_by",
    "notes",
    "source_url",
    "hidden_ai_instructions",
    "ai_cited_prompts",
    "ai_citations",
    "ai_cited_engines",
    "ai_citations_source",
    "ai_citations_checked_on",
    "url_status",
    "url_checked_on",
    "captcha_scan",
]
LOGIN_PARTS = ("/login", "/signin", "/sign-in", "/auth", "/pricing", "/checkout", "/wp-login")
CATEGORY_NICHE = {
    "launch platform": "startup-launch",
    "ai tools": "ai-tools",
    "software reviews": "saas",
    "startup database": "startup-launch",
    "developer tools": "dev-tools",
    "mcp and agents": "mcp",
    "web directory": "general",
    "seo and aeo tools": "seo",
}
META_RE = re.compile(
    r"How to list your product on (.+?) \(([a-z0-9.-]+)\): price ([a-z ]+), link ([a-z ]+), Domain Rating ([0-9.]+)\. (.*)",
    re.I,
)


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _normalize_domain(value: str) -> str:
    host = (value or "").strip().lower()
    host = host.removeprefix("https://").removeprefix("http://")
    host = host.split("/")[0].split(":")[0]
    return host.removeprefix("www.")


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "directory-submission-skill/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        return response.read().decode("utf-8", errors="replace")


def _detail_urls() -> list[str]:
    text = _get(SITEMAP)
    urls = re.findall(r"<loc>(https://whywontai.com/free-directories/[^<]+)</loc>", text)
    return urls


def _parse_detail(page: str, page_url: str) -> dict | None:
    desc = ""
    match = re.search(r'<meta name="description" content="([^"]*)"', page)
    if match:
        desc = html.unescape(match.group(1))
    parsed = META_RE.search(desc)
    if not parsed:
        return None
    name, domain, price, link, _dr, note = parsed.groups()
    submit = ""
    anchor = re.search(r'href="(https?://[^"]+)"[^>]*>\s*Go to the submit page', page)
    if anchor:
        submit = html.unescape(anchor.group(1))
    return {
        "name": name.strip(),
        "domain": _normalize_domain(domain),
        "price": price.strip().lower(),
        "link": link.strip().lower(),
        "note": note.strip(),
        "submit_url": submit,
        "source_url": page_url,
    }


def _host_matches(url: str, domain: str) -> bool:
    host = _normalize_domain(urlparse(url).netloc)
    return host == domain or host.endswith("." + domain)


def _login_wall(url: str) -> bool:
    path = urlparse(url).path.lower()
    return any(part in path for part in LOGIN_PARTS)


def _accept_submit(url: str, domain: str) -> str:
    """Keep a submit link only when its host is the directory and it is not a login wall.

    The detail page title and meta description already pair the directory name with that host.
    """
    if not url or not _host_matches(url, domain) or _login_wall(url):
        return ""
    return url.split("#")[0]


def _flags_from_site(entry: dict) -> dict[str, str]:
    price = entry["price"]
    note = entry["note"].lower()
    row = {column: "" for column in COLUMNS}
    row["domain"] = entry["domain"]
    row["name"] = entry["name"]
    row["submit_url"] = entry.get("submit_url") or ""
    row["notes"] = entry["note"][:500]
    row["source_url"] = entry["source_url"]
    row["last_checked_on"] = CHECKED_ON
    row["checked_by"] = "script"
    row["niche"] = entry.get("niche") or "general"
    row["category_fit"] = row["niche"] if row["niche"] in {"ai-tools", "saas", "startup-launch", "seo", "mcp", "general"} else "general"
    if price == "paid":
        row["free_path"] = "paid_only"
        row["badge_required"] = "no"
        row["reciprocal_required"] = "no"
    elif price == "badge" or "badge" in price:
        row["free_path"] = "badge"
        row["badge_required"] = "yes"
        row["reciprocal_required"] = "yes"
    elif price in {"free", "freemium"}:
        row["free_path"] = "yes"
        row["badge_required"] = "no"
        row["reciprocal_required"] = "no"
    if "password" in note:
        row["account_type"] = "password"
    elif "github" in note or "google sign" in note or "sign in with google" in note:
        row["account_type"] = "oauth"
    elif "account" in note or "sign-up" in note or "sign up" in note:
        row["account_type"] = "email"
    else:
        row["account_type"] = "none"
    if "ai agent" in note or "aimed at ai" in note or "text aimed at ai" in note:
        row["hidden_ai_instructions"] = "yes"
    return row


def _blank() -> dict[str, str]:
    return {column: "" for column in COLUMNS}


def fetch_site_entries() -> list[dict]:
    urls = _detail_urls()
    found: list[dict] = []

    def one(url: str) -> dict | None:
        try:
            page = _get(url)
        except Exception:
            return None
        entry = _parse_detail(page, url)
        if entry is None:
            return None
        category = ""
        cat = re.search(r"[a-z0-9.-]+<!-- --> · <!-- -->([^<]+)", page, re.I)
        if cat:
            category = cat.group(1).strip().lower()
        entry["niche"] = CATEGORY_NICHE.get(category, "general")
        entry["submit_url"] = _accept_submit(entry["submit_url"], entry["domain"])
        return entry

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(one, url) for url in urls]
        for future in as_completed(futures):
            entry = future.result()
            if entry and entry["domain"]:
                found.append(entry)
    return found


def merge(existing: list[dict[str, str]], site: list[dict]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    by_domain: dict[str, dict[str, str]] = {}
    no_domain: list[dict[str, str]] = []
    for row in existing:
        domain = _normalize_domain(row.get("domain") or "")
        if domain:
            current = by_domain.get(domain)
            if current is None or (row.get("submit_url") and not current.get("submit_url")):
                copied = _blank()
                copied.update({key: row.get(key, "") for key in COLUMNS})
                copied["domain"] = domain
                by_domain[domain] = copied
        else:
            no_domain.append(row)
    by_name = {_normalize_name(row.get("name") or ""): row for row in no_domain if _normalize_name(row.get("name") or "")}
    used_names: set[str] = set()
    for entry in site:
        domain = entry["domain"]
        fresh = _flags_from_site(entry)
        current = by_domain.get(domain)
        named = by_name.get(_normalize_name(entry["name"]))
        if current is None:
            current = fresh
            if named:
                for key in ("free_path", "badge_required", "reciprocal_required", "account_type", "captcha", "email_verification"):
                    if named.get(key):
                        current[key] = named[key]
                for key in ("dr", "dr_source", "dr_checked_on", "link_type_seen", "link_type_checked_on"):
                    if named.get(key) and not current.get(key):
                        current[key] = named[key]
                if named.get("hidden_ai_instructions") == "yes":
                    current["hidden_ai_instructions"] = "yes"
            by_domain[domain] = current
        else:
            if _login_wall(current.get("submit_url") or ""):
                current["submit_url"] = ""
            if not current.get("submit_url") and fresh.get("submit_url"):
                current["submit_url"] = fresh["submit_url"]
            if not current.get("niche"):
                current["niche"] = fresh["niche"]
            if not current.get("name"):
                current["name"] = fresh["name"]
            if named and named.get("hidden_ai_instructions") == "yes":
                current["hidden_ai_instructions"] = "yes"
            if named:
                for key in ("dr", "dr_source", "dr_checked_on", "link_type_seen", "link_type_checked_on"):
                    if named.get(key) and not current.get(key):
                        current[key] = named[key]
        if fresh.get("submit_url") and not by_domain[domain].get("submit_url"):
            by_domain[domain]["submit_url"] = fresh["submit_url"]
        if not by_domain[domain].get("source_url"):
            by_domain[domain]["source_url"] = entry["source_url"]
        used_names.add(_normalize_name(entry["name"]))
        if named:
            used_names.add(_normalize_name(named.get("name") or ""))
    unresolved = []
    for row in no_domain:
        key = _normalize_name(row.get("name") or "")
        if key and key in used_names:
            continue
        unresolved.append(
            {
                "name": row.get("name") or "",
                "reason": "no domain whose title or host matched this name",
            }
        )
    rows = sorted(by_domain.values(), key=lambda item: (item.get("name") or "").lower())
    seen_names: set[str] = set()
    for row in rows:
        name = row.get("name") or row["domain"]
        if name in seen_names:
            name = f"{name} ({row['domain']})"
        seen_names.add(name)
        row["name"] = name
    return rows, unresolved


def write_tables(rows: list[dict[str, str]], unresolved: list[dict[str, str]]) -> None:
    with CSV_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    with UNRESOLVED_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["name", "reason"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(unresolved)


def main() -> int:
    existing = list(csv.DictReader(CSV_PATH.open(encoding="utf-8", newline="")))
    before_domain = sum(1 for row in existing if (row.get("domain") or "").strip())
    before_submit = sum(1 for row in existing if (row.get("submit_url") or "").strip())
    site = fetch_site_entries()
    rows, unresolved = merge(existing, site)
    after_submit = sum(1 for row in rows if row.get("submit_url"))
    print(
        f"site={len(site)} before_rows={len(existing)} before_domain={before_domain} "
        f"before_submit={before_submit} after_rows={len(rows)} after_submit={after_submit} "
        f"unresolved={len(unresolved)}"
    )
    write_tables(rows, unresolved)
    return 0


if __name__ == "__main__":
    sys.exit(main())
