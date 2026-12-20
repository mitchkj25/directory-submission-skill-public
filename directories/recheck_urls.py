"""Weekly check: is each submit_url still answering?

Writes url_status (an HTTP status code, or timeout, dns, tls, or error) and
url_checked_on into directories.csv. It does not change free_path, pricing, or any
fact a person read. A 403 or 429 often means a bot wall, not a dead page, so only
404 and 410 count as gone. Run by .github/workflows/recheck.yml once a week.
"""

from __future__ import annotations

import argparse
import csv
import socket
import ssl
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
CSV_PATH = HERE / "directories.csv"
URL_COLUMNS = ["url_status", "url_checked_on"]
USER_AGENT = "directory-submission-skill/1.0 (+https://github.com/mitchkj25/directory-submission-skill-public)"
GONE = {"404", "410"}


def check(url: str, timeout: float = 15.0) -> str:
    if not url:
        return ""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read(1024)
            return str(response.status)
    except urllib.error.HTTPError as exc:
        return str(exc.code)
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, socket.timeout) or "timed out" in str(reason):
            return "timeout"
        if isinstance(reason, ssl.SSLError):
            return "tls"
        if isinstance(reason, socket.gaierror):
            return "dns"
        return "error"
    except (socket.timeout, TimeoutError):
        return "timeout"
    except Exception:  # one bad site must not stop the weekly run
        return "error"


def recheck(rows: list[dict[str, str]], checker=check, workers: int = 8, today: str = "") -> dict[str, int]:
    stamp = today or date.today().isoformat()
    urls = [(row.get("submit_url") or "").strip() for row in rows]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(checker, urls))
    summary: dict[str, int] = {}
    for row, url, status in zip(rows, urls, results):
        if not url:
            continue
        row["url_status"] = status
        row["url_checked_on"] = stamp
        summary[status] = summary.get(status, 0) + 1
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that each submit_url still answers.")
    parser.add_argument("--csv", default=str(CSV_PATH))
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)
    path = Path(args.csv)
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    for column in URL_COLUMNS:
        if column not in fields:
            fields.append(column)
    summary = recheck(rows, workers=args.workers)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    gone = [row["domain"] for row in rows if row.get("url_status") in GONE]
    print("status counts: " + ", ".join(f"{key}={value}" for key, value in sorted(summary.items())))
    if gone:
        print("submit page gone (404 or 410): " + ", ".join(gone))
    return 0


if __name__ == "__main__":
    sys.exit(main())
