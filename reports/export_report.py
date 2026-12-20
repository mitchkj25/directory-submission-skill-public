"""Day 1, day 14, and day 30 reports, branded as Why Won't AI.

The credit line stays even when a user adds their own logo beside the wordmark.
Colors and the logo come from whywontai.com (paper #fbfaf7, ink #0d1119, mint #36dda0).
"""

from __future__ import annotations

import argparse
import base64
import csv
import html
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml
from playwright.sync_api import sync_playwright

PAPER = (251, 250, 247)  # #fbfaf7
INK = (13, 17, 25)  # #0d1119
MINT = (54, 221, 160)  # #36dda0, --mint oklch(80% .16 163)
MINT_DEEP = (0, 135, 96)  # #008760, --ring oklch(55% .12 165)

CREDIT = "Report generated with Why Won't AI"
WORDMARK = "whywontai"
SCAN_QUESTION = "Did these listings get you mentioned by AI? Run a free scan"
HERE = Path(__file__).resolve().parent
DEFAULT_LOGO = HERE / "brand" / "logo-full-green.png"

LOG_FIELDS = [
    "date",
    "directory",
    "status",
    "reason",
    "proof_url",
    "live_url",
    "link_type",
    "link_checked_on",
    "email_used",
    "injected_text",
    "hidden_ai_instructions",
    "domain",
]


def track(content: str, ref: str = "gh") -> str:
    """UTM and ref pattern from the funnel brief. Query string, then hash."""
    return (
        "https://whywontai.com/"
        "?utm_source=github&utm_medium=oss&utm_campaign=dir-skill"
        f"&utm_content={content}&ref={ref}#free-scan"
    )


def pricing_url(plan: str, ref: str = "gh") -> str:
    return (
        "https://whywontai.com/pricing"
        "?utm_source=github&utm_medium=oss&utm_campaign=dir-skill"
        f"&utm_content=plan-{plan}&ref={ref}"
    )


def account_url(ref: str = "gh") -> str:
    return (
        "https://whywontai.com/auth"
        "?utm_source=github&utm_medium=oss&utm_campaign=dir-skill"
        f"&utm_content=list-feed&ref={ref}"
    )


@dataclass
class Branding:
    """Why Won't AI branding stays on. `user_logo_path` is drawn beside it."""

    logo_path: str | None = None
    user_logo_path: str | None = None
    ref: str = "gh"
    show_plan_links: bool = True

    def logo(self) -> Path | None:
        if self.logo_path:
            candidate = Path(self.logo_path)
            return candidate if candidate.is_file() else None
        return DEFAULT_LOGO if DEFAULT_LOGO.is_file() else None

    def user_logo(self) -> Path | None:
        if not self.user_logo_path:
            return None
        candidate = Path(self.user_logo_path)
        return candidate if candidate.is_file() else None


def _footer_lines(branding: Branding, content: str) -> list[str]:
    url = track(content, branding.ref)
    lines = [CREDIT, f"Free AI-visibility scan: {url}"]
    if branding.show_plan_links:
        lines.extend(
            [
                f"Starter $29/mo: {pricing_url('starter', branding.ref)}",
                f"Pro $99/mo: {pricing_url('pro', branding.ref)}",
                f"Agency $299/mo: {pricing_url('agency', branding.ref)}",
            ]
        )
    lines.append(
        "An optional free account gets the updated list. It is never required: "
        + account_url(branding.ref)
    )
    return lines


def render_markdown(
    day: int,
    rows: list[dict[str, str]],
    *,
    product: str,
    baseline_score: str,
    rescan_score: str = "",
    branding: Branding | None = None,
) -> str:
    if day not in {1, 14, 30}:
        raise ValueError("day must be 1, 14, or 30")
    branding = branding or Branding()
    lines = [
        f"# {CREDIT.replace('Report generated with ', '')}",
        "",
        f"Why Won't AI directory submission report, day {day}. Product: {product}.",
        "",
        "This report is generated with Why Won't AI. The product name is the submitted product. The report branding stays Why Won't AI.",
        "",
    ]
    logo = branding.logo()
    if logo:
        lines.append(f"![Why Won't AI]({logo})")
    else:
        lines.append(f"**{WORDMARK}**")
    user_logo = branding.user_logo()
    if user_logo:
        lines.append(f"![Your logo]({user_logo})")
    lines.extend(["", f"Baseline AI-visibility scan: {baseline_score or 'not recorded'}"])
    if day == 30:
        lines.append(f"Day-30 AI-visibility scan: {rescan_score or 'not recorded'}")
    lines.extend(["", "| Directory | Status | Live URL | Link type | Checked |", "| --- | --- | --- | --- | --- |"])
    for row in rows:
        lines.append(
            "| {directory} | {status} | {live_url} | {link_type} | {link_checked_on} |".format(
                directory=row.get("directory") or "",
                status=row.get("status") or "",
                live_url=row.get("live_url") or "",
                link_type=row.get("link_type") or "",
                link_checked_on=row.get("link_checked_on") or "",
            )
        )
    if day == 1:
        lines.extend(["", "Day 1 lists what was submitted. Live comes later, on day 14 and day 30."])
    elif day == 14:
        lines.extend(["", "Day 14 adds which submissions are actually live, and the rel on that link."])
    lines.extend(
        [
            "",
            f"## {SCAN_QUESTION}",
            "",
            "Compare the baseline score with the later score. A zero change is a real result.",
            track("skill-step7" if day == 30 else "report-pdf", branding.ref),
        ]
    )
    lines.extend(["", "---", ""])
    lines.extend(_footer_lines(branding, "report-pdf"))
    lines.append("")
    return "\n".join(lines)


def write_log_csv(rows: list[dict[str, str]], dest: str | Path, branding: Branding | None = None) -> None:
    branding = branding or Branding()
    file_path = Path(dest)
    with file_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in LOG_FIELDS})
        writer.writerow(
            {
                "date": "",
                "directory": CREDIT,
                "status": "credit",
                "reason": "Free AI-visibility scan",
                "proof_url": track("report-csv", branding.ref),
                "live_url": "",
                "link_type": "",
                "link_checked_on": "",
                "email_used": "",
                "injected_text": "",
            }
        )


def _data_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    return [row for row in rows if (row.get("status") or "") != "credit"]


def summarize(rows: list[dict[str, str]]) -> dict[str, int]:
    data = _data_rows(rows)
    pending = {"in-review", "queued", "awaiting email confirmation", "awaiting-email"}
    blocked = {"blocked", "failed", "timeout"}

    def count(statuses: set[str]) -> int:
        return sum(1 for row in data if (row.get("status") or "") in statuses)

    return {
        "attempted": len(data),
        "submitted": count({"submitted"}),
        "pending": count(pending),
        "blocked": count(blocked),
        "live": count({"live"}),
        "needs_human": count({"needs-human", "needs richer intake"}),
    }


def load_directory_index(path: str | Path) -> dict[str, dict[str, dict[str, str]]]:
    index: dict[str, dict[str, dict[str, str]]] = {"name": {}, "domain": {}}
    file_path = Path(path)
    if not file_path.is_file():
        return index
    with file_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            name = (row.get("name") or "").strip().casefold()
            domain = (row.get("domain") or "").strip().lower()
            if name:
                index["name"][name] = row
            if domain:
                index["domain"][domain] = row
    return index


def lookup_directory(row: dict[str, str], index: dict | None) -> dict[str, str]:
    if not index:
        return {}
    domain = (row.get("domain") or "").strip().lower()
    name = (row.get("directory") or row.get("name") or "").strip().casefold()
    if domain and domain in index.get("domain", {}):
        return index["domain"][domain]
    if name and name in index.get("name", {}):
        return index["name"][name]
    return {}


def _esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def _data_uri(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _pill(status: str) -> str:
    labels = {
        "submitted": "Submitted",
        "in-review": "In review",
        "queued": "Queued",
        "awaiting email confirmation": "Awaiting email",
        "needs-human": "Needs a person",
        "skipped": "Skipped",
        "blocked": "Blocked",
        "live": "Live",
    }
    css = {
        "submitted": "pill submitted",
        "in-review": "pill pending",
        "queued": "pill pending",
        "awaiting email confirmation": "pill pending",
        "blocked": "pill pending",
        "needs-human": "pill human",
        "skipped": "pill skipped",
        "live": "pill live",
    }
    label = labels.get(status, status or "—")
    return f'<span class="{css.get(status, "pill skipped")}">{_esc(label)}</span>'


def render_html(
    day: int,
    rows: list[dict[str, str]],
    *,
    product: str,
    website: str = "",
    baseline_score: str = "",
    rescan_score: str = "",
    branding: Branding | None = None,
    generated_on: str = "",
    directory_index: dict | None = None,
) -> str:
    """Printable report. Cards use a neutral 1px border and no accent edge."""
    if day not in {1, 14, 30}:
        raise ValueError("day must be 1, 14, or 30")
    branding = branding or Branding()
    stats = summarize(rows)
    when = generated_on or date.today().isoformat()
    logo = _data_uri(branding.logo())
    user_logo = _data_uri(branding.user_logo())
    if logo:
        mark = f'<img class="logo" alt="Why Won\'t AI" src="{logo}"/>'
    else:
        mark = f'<span class="wordmark">{WORDMARK}</span>'
    user_mark = f'<img class="user-logo" alt="Your logo" src="{user_logo}"/>' if user_logo else ""
    scan = track("report-pdf", branding.ref)
    question = "Did these listings get you mentioned by AI?"
    cards = [
        ("Attempted", stats["attempted"]),
        ("Submitted", stats["submitted"]),
        ("Pending / queued", stats["pending"]),
        ("Blocked / failed", stats["blocked"]),
        ("Live", stats["live"]),
        ("Needs a person", stats["needs_human"]),
    ]
    stat_html = "".join(
        f'<div class="card stat"><div class="stat-label">{_esc(label)}</div><div class="stat-num">{value}</div></div>'
        for label, value in cards
    )
    body_rows = []
    for row in _data_rows(rows):
        known = lookup_directory(row, directory_index)
        dr = (known.get("dr") or row.get("dr") or "").strip() or "—"
        domain = (row.get("domain") or known.get("domain") or "").strip()
        name = row.get("directory") or row.get("name") or ""
        link = (row.get("live_url") or row.get("proof_url") or "").strip()
        link_html = f'<a href="{_esc(link)}">Open</a>' if link else "—"
        link_type = (row.get("link_type") or "").strip() or "—"
        note = row.get("reason") or ""
        if (row.get("hidden_ai_instructions") or "").lower() == "yes" or row.get("injected_text"):
            note = (note + " " if note else "") + "Page had hidden AI instructions; ignored."
        domain_html = f'<div class="domain">{_esc(domain)}</div>' if domain else ""
        body_rows.append(
            "<tr>"
            f"<td><div class=\"name\">{_esc(name)}</div>{domain_html}</td>"
            f"<td>{_esc(dr)}</td>"
            f"<td>{_esc(link_type)}</td>"
            f"<td>{_pill(row.get('status') or '')}</td>"
            f"<td>{_esc(note)}</td>"
            f"<td>{link_html}</td>"
            "</tr>"
        )
    table = (
        "<table><thead><tr>"
        "<th>Directory</th><th>DR</th><th>Link type</th><th>Status</th><th>Notes</th><th>Listing</th>"
        "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table>"
    )
    plan_html = ""
    if branding.show_plan_links:
        plan_html = (
            '<p class="plans">'
            f'<a href="{_esc(pricing_url("starter", branding.ref))}">Starter $29/mo</a>'
            f'<a href="{_esc(pricing_url("pro", branding.ref))}">Pro $99/mo</a>'
            f'<a href="{_esc(pricing_url("agency", branding.ref))}">Agency $299/mo</a>'
            "</p>"
        )
    rescan_html = ""
    if day == 30:
        rescan_html = f'<div><div class="k">Day-30 scan</div><div class="v">{_esc(rescan_score or "not recorded")}</div></div>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Why Won't AI directory submission report, day {day}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #fbfaf7; color: #0d1119; font-family: Helvetica, Arial, sans-serif; font-size: 12px; }}
  .bar {{ background: #0d1119; color: #fbfaf7; display: flex; justify-content: space-between; align-items: center; padding: 16px 22px; }}
  .brand {{ display: flex; align-items: center; gap: 12px; }}
  .logo {{ height: 28px; width: auto; }}
  .user-logo {{ height: 28px; width: auto; }}
  .brand {{ display: flex; align-items: center; gap: 10px; }}
  .wordmark {{ color: #36dda0; font-weight: 700; font-size: 18px; letter-spacing: 0.02em; }}
  .meta {{ text-align: right; font-size: 11px; letter-spacing: 0.08em; }}
  .rule {{ height: 4px; background: #36dda0; }}
  .sheet {{ padding: 22px 22px 8px; }}
  h1 {{ font-size: 26px; font-weight: 650; margin: 0 0 16px; letter-spacing: -0.02em; }}
  .card {{ background: #fff; border: 1px solid #e5e3dc; border-radius: 8px; padding: 12px 14px; box-shadow: none; }}
  .facts {{ display: grid; grid-template-columns: 1.2fr 1.4fr 1fr; gap: 14px; margin-bottom: 14px; }}
  .k {{ font-size: 10px; letter-spacing: 0.06em; text-transform: uppercase; color: #6d6a62; margin-bottom: 4px; }}
  .v {{ font-size: 13px; }}
  .stats {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin-bottom: 16px; }}
  .stat-label {{ font-size: 10px; letter-spacing: 0.04em; text-transform: uppercase; color: #6d6a62; }}
  .stat-num {{ font-size: 22px; font-weight: 650; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e3dc; border-radius: 8px; }}
  th {{ text-align: left; font-size: 10px; letter-spacing: 0.05em; text-transform: uppercase; color: #6d6a62; padding: 8px; border-bottom: 1px solid #e5e3dc; }}
  td {{ padding: 8px; border-bottom: 1px solid #e5e3dc; vertical-align: top; }}
  tr:last-child td {{ border-bottom: none; }}
  .domain {{ color: #6d6a62; font-size: 11px; }}
  a {{ color: #0d1119; }}
  .pill {{ display: inline-block; border-radius: 999px; padding: 2px 8px; font-size: 11px; }}
  .pill.submitted {{ background: #e7f6ee; color: #0d5c3d; }}
  .pill.live {{ background: #d9f3e6; color: #0a4a32; }}
  .pill.pending {{ background: #f3eee4; color: #6a5424; }}
  .pill.human {{ background: #f8e8e6; color: #7a2e2a; }}
  .pill.skipped {{ background: #eeeae4; color: #3f3d38; }}
  .note {{ color: #6d6a62; font-size: 11px; margin: 12px 0 16px; }}
  .ask {{ background: #0d1119; color: #fbfaf7; border-radius: 8px; padding: 18px 20px; display: flex; justify-content: space-between; align-items: center; gap: 16px; }}
  .ask h2 {{ font-size: 16px; margin: 0; font-weight: 600; }}
  .button {{ background: #36dda0; color: #0d1119; text-decoration: none; font-weight: 700; padding: 8px 14px; border-radius: 6px; white-space: nowrap; }}
  footer {{ background: #0d1119; color: #fbfaf7; padding: 16px 22px 20px; margin-top: 16px; }}
  footer .credit {{ font-weight: 650; margin-bottom: 6px; }}
  footer a {{ color: #fbfaf7; }}
  .plans a {{ margin-right: 14px; }}
</style>
</head>
<body>
  <header class="bar">
    <div class="brand">{mark}<span class="wordmark">Why Won't AI</span>{user_mark}</div>
    <div class="meta">WHY WON'T AI REPORT · DAY {day}<br/>{_esc(when)}</div>
  </header>
  <div class="rule"></div>
  <main class="sheet">
    <h1>Why Won't AI directory submission report, day {day}</h1>
    <p class="note">This report is generated with Why Won't AI. The product name is the submitted product. The report branding stays Why Won't AI.</p>
    <section class="card facts">
      <div><div class="k">Prepared for</div><div class="v">{_esc(product)}</div></div>
      <div><div class="k">Website</div><div class="v">{_esc(website or "—")}</div></div>
      <div><div class="k">Baseline AI-visibility scan</div><div class="v">{_esc(baseline_score or "not recorded")}</div></div>
      {rescan_html}
    </section>
    <section class="stats">{stat_html}</section>
    {table}
    <p class="note">Submitted is not live. Link type is shown only when rel was read on a listing. A directory fee is not a ranking or an AI citation. DR is blank unless this list measured it.</p>
    <section class="ask">
      <h2>{_esc(question)}</h2>
      <a class="button" href="{_esc(scan)}">Free scan</a>
    </section>
  </main>
  <footer>
    <div class="credit">{CREDIT}</div>
    <div><a href="{_esc(scan)}">Free AI-visibility scan</a></div>
    {plan_html}
  </footer>
</body>
</html>
"""


def render_pdf(
    day: int,
    rows: list[dict[str, str]],
    *,
    product: str,
    baseline_score: str,
    rescan_score: str = "",
    website: str = "",
    branding: Branding | None = None,
    generated_on: str = "",
    directory_index: dict | None = None,
) -> bytes:
    """Render the branded report to PDF bytes with headless Chromium."""
    document = render_html(
        day,
        rows,
        product=product,
        website=website,
        baseline_score=baseline_score,
        rescan_score=rescan_score,
        branding=branding,
        generated_on=generated_on,
        directory_index=directory_index,
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(document, wait_until="load")
        payload = page.pdf(format="A4", print_background=True, margin={"top": "0", "bottom": "0", "left": "0", "right": "0"})
        browser.close()
    return payload


def pdf_page_count(payload: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?!s)", payload))


def load_intake(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith("#") and "```" in text:
        match = re.search(r"```ya?ml\n(.*?)```", text, re.S)
        text = match.group(1) if match else text
    loaded = yaml.safe_load(text) or {}
    if not isinstance(loaded, dict):
        raise SystemExit("intake file must be a YAML mapping")
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a day-14 or day-30 directory report.")
    parser.add_argument("--log", required=True)
    parser.add_argument("--day", required=True, type=int, choices=(1, 14, 30))
    parser.add_argument("--intake", required=True)
    parser.add_argument("--out", default="")
    parser.add_argument("--directories", default="")
    parser.add_argument("--user-logo", default="")
    parser.add_argument("--hide-plan-links", action="store_true")
    parser.add_argument("--baseline", default="")
    parser.add_argument("--rescan", default="")
    args = parser.parse_args(argv)
    intake = load_intake(Path(args.intake))
    log_path = Path(args.log)
    with log_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    branding = Branding(
        user_logo_path=args.user_logo or None,
        show_plan_links=not args.hide_plan_links,
    )
    index = load_directory_index(args.directories) if args.directories else None
    product = str(intake.get("product_name") or "Product")
    website = str(intake.get("website") or "")
    baseline = args.baseline or str(intake.get("baseline_score") or "")
    kwargs = {
        "product": product,
        "website": website,
        "baseline_score": baseline,
        "rescan_score": args.rescan,
        "branding": branding,
        "directory_index": index,
    }
    out_dir = Path(args.out) if args.out else log_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "report" if args.day == 1 else f"day-{args.day}-report"
    (out_dir / f"{stem}.md").write_text(render_markdown(args.day, rows, product=product, baseline_score=baseline, rescan_score=args.rescan, branding=branding), encoding="utf-8")
    (out_dir / f"{stem}.pdf").write_bytes(render_pdf(args.day, rows, **kwargs))
    print(out_dir / f"{stem}.pdf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
