"""Write AI citation counts into directories.csv.

Input is a JSON list of {"root", "citations", "prompts", "engines"} per site, as
counted from AI answers (see SCHEMA.md, ai_* columns). A site in the input file gets
its counts. A site that is not in the input file gets 0, because it was measured and
no answer cited it. A site in NOT_MEASURABLE stays blank: its domain hosts far more
than the directory, so a count would not describe the directory.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from queue_cli import site_key  # noqa: E402

CSV_PATH = HERE / "directories.csv"
AI_COLUMNS = ["ai_cited_prompts", "ai_citations", "ai_cited_engines", "ai_citations_source", "ai_citations_checked_on"]
NOT_MEASURABLE = {"google.com", "apple.com", "bing.com", "dodopayments.com"}


def apply(rows: list[dict[str, str]], counts: list[dict], source: str, checked_on: str) -> int:
    by_root = {str(item["root"]).lower(): item for item in counts}
    changed = 0
    for row in rows:
        root = site_key(row)
        if not root or root in NOT_MEASURABLE:
            for column in AI_COLUMNS:
                row[column] = ""
            continue
        item = by_root.get(root, {})
        row["ai_cited_prompts"] = str(int(item.get("prompts", 0)))
        row["ai_citations"] = str(int(item.get("citations", 0)))
        row["ai_cited_engines"] = str(int(item.get("engines", 0)))
        row["ai_citations_source"] = source
        row["ai_citations_checked_on"] = checked_on
        changed += 1
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write AI citation counts into directories.csv.")
    parser.add_argument("--json", required=True, help="JSON list of root, citations, prompts, engines")
    parser.add_argument("--source", required=True, help="Short label for where the counts came from")
    parser.add_argument("--checked-on", required=True, help="YYYY-MM-DD of the count")
    parser.add_argument("--csv", default=str(CSV_PATH))
    args = parser.parse_args(argv)
    path = Path(args.csv)
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    for column in AI_COLUMNS:
        if column not in fields:
            fields.append(column)
    counts = json.loads(Path(args.json).read_text(encoding="utf-8"))
    changed = apply(rows, counts, args.source, args.checked_on)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{changed} rows measured, {len(rows) - changed} left blank")
    return 0


if __name__ == "__main__":
    sys.exit(main())
