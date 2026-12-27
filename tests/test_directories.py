import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "directories" / "directories.csv"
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
EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PHONE = re.compile(
    r"(?<!\d)(?:\+?\d{1,3}[\s.-])?(?:\(?\d{3}\)?[\s.-])\d{3}[\s.-]\d{4}(?!\d)"
)
PRIVATE_NOTE = re.compile(
    r"(password\s*[:=]|api[_-]?key|secret\s*[:=]|verification code|vault id|"
    r"do not publish|private note|internal only|"
    r"personal (?:email|phone|name|note)|"
    r"our (?:account|inbox|login)|"
    r"submitted (?:for|as|with) )",
    re.I,
)


def private_detail_hits(text: str) -> list[str]:
    hits = []
    if EMAIL.search(text):
        hits.append("email")
    if PHONE.search(text):
        hits.append("phone")
    if PRIVATE_NOTE.search(text):
        hits.append("private-note")
    return hits


def rows():
    with CSV_PATH.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == COLUMNS
        return list(reader)


def test_directory_list_is_the_full_public_file_and_has_no_private_notes():
    data = rows()
    assert 350 <= len(data) <= 450
    domains = [row["domain"] for row in data]
    assert all(domains)
    assert len(domains) == len(set(domains))
    names = [row["name"] for row in data]
    assert len(names) == len(set(names))
    blob = CSV_PATH.read_text(encoding="utf-8")
    assert private_detail_hits(blob) == []
    measured = 0
    for row in data:
        assert private_detail_hits(row["notes"]) == []
        seen = row["link_type_seen"]
        checked = row["link_type_checked_on"]
        assert bool(seen) == bool(checked)
        if seen:
            measured += 1
            assert seen in {"dofollow", "nofollow", "mixed", "none", "unknown"}
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", checked)
        if row["dr"]:
            assert row["dr_source"]
            assert row["dr_checked_on"]
            float(row["dr"])
        else:
            assert row["dr_source"] == ""
            assert row["dr_checked_on"] == ""
        if row["last_checked_on"]:
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["last_checked_on"])
        if row["submit_url"]:
            assert row["submit_url"].startswith("https://")
            assert "whywontai" not in row["submit_url"]
    assert measured > 0
    oauth_only = {
        "produk.co",
        "bai.tools",
        "curateclick.com",
        "dirtool.com",
        "mcpmarket.com",
        "peerlist.io",
        "toolscout.ai",
    }
    by_domain = {row["domain"]: row for row in data}
    for domain in oauth_only:
        assert by_domain[domain]["account_type"] == "oauth"


def test_private_detail_check_catches_emails_phones_and_private_notes():
    assert private_detail_hits("Contact listings@example.com before publishing.") == ["email"]
    assert private_detail_hits("Call +1 555-010-0199 for the listing owner.") == ["phone"]
    assert private_detail_hits("Private note: do not publish this row.") == ["private-note"]
    assert private_detail_hits("Free path exists. No account required.") == []
