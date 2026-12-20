"""Regression tests for the 2026-12-19 review fixes."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "intake"))

import draft_from_site  # noqa: E402
import queue_cli  # noqa: E402


def test_copyright_name_drops_rights_reserved():
    html = "<html><body><footer>© 2026 Acme Inc. All rights reserved.</footer></body></html>"
    fields = draft_from_site._routine_fields("https://acme.test", {"https://acme.test": html})
    assert fields["company_name"] == "Acme Inc"


def test_copyright_name_drops_footer_links():
    assert draft_from_site._clean_copyright_name("Northwind Labs | Privacy | Terms") == "Northwind Labs"


def test_draft_yaml_has_baseline_score():
    text = draft_from_site.render_yaml({"draft": True})
    assert "baseline_score:" in text


def test_same_site_rows_are_dropped():
    rows = [
        {"name": "10words", "domain": "10words.io"},
        {"name": "10words.io", "domain": "app.10words.io"},
        {"name": "Other", "domain": "other.co.uk"},
        {"name": "Another", "domain": "another.co.uk"},
    ]
    kept, dropped = queue_cli.drop_same_site(rows)
    assert [row["name"] for row in kept] == ["10words", "Other", "Another"]
    assert dropped[0]["reason"] == "same site as 10words"


def test_list_filters_by_status_and_age(monkeypatch):
    monkeypatch.setattr(queue_cli, "today", lambda: "2026-12-30")
    queue = {
        "items": [
            {"name": "A", "status": "submitted", "recorded_on": "2026-12-01"},
            {"name": "B", "status": "submitted", "recorded_on": "2026-12-25"},
            {"name": "C", "status": "needs-human", "recorded_on": "2026-12-01"},
        ]
    }
    due = queue_cli.list_items(queue, statuses="submitted", older_than=14)
    assert [item["name"] for item in due] == ["A"]
    assert [item["name"] for item in queue_cli.list_items(queue, statuses="needs-human")] == ["C"]


def test_email_only_and_arithmetic_hints():
    batch = [
        {"name": "Mail Dir", "free_path": "email_only", "captcha": ""},
        {"name": "Sum Dir", "free_path": "yes", "captcha": "arithmetic"},
    ]
    text = queue_cli.format_next_text(batch, 0)
    assert "email only. Draft the email" in text
    assert "plain sum of two small numbers" in text


def test_sign_in_row_gets_handoff_hint():
    text = queue_cli.format_next_text([{"name": "Auth Dir", "account_type": "oauth", "captcha": "turnstile"}], 0)
    assert "bring the tab up for the user to sign in" in text
    assert "Record needs-human and continue" not in text


def test_real_dataset_has_one_row_per_site_after_dedupe():
    rows = queue_cli.load_directories(queue_cli.DEFAULT_DIRECTORIES)
    kept, _ = queue_cli.drop_same_site(rows)
    keys = [queue_cli.site_key(row) for row in kept]
    assert len(keys) == len(set(keys))


def test_social_matches_host_not_substring():
    html = (
        '<a href="https://www.netflix.com/title/1">Watch</a>'
        '<a href="https://x.com/acme">X</a>'
        '<a href="https://github.com/acme/app">Code</a>'
    )
    parsed = draft_from_site.parse_html(html)
    social = draft_from_site._social([parsed], "https://acme.test")
    assert social["x"] == "https://x.com/acme"
    assert social["github"] == "https://github.com/acme/app"


def test_report_caps_pending_rows():
    items = [{"name": f"D{i}", "status": "pending", "submit_url": "https://d.test"} for i in range(40)]
    text = queue_cli.render_report({"items": items, "logo_href": "x"})
    assert "15 more pending directories" in text


def test_export_updates_skips_pending_and_secrets(tmp_path):
    queue = {
        "items": [
            {"name": "A", "domain": "a.test", "status": "live", "live_url": "https://a.test/p", "email_used": "me@x.test", "recorded_on": "2026-12-19"},
            {"name": "B", "domain": "b.test", "status": "pending"},
        ]
    }
    path = queue_cli.export_updates(tmp_path, queue)
    text = path.read_text()
    assert "a.test" in text and "b.test" not in text
    assert "me@x.test" not in text


def test_next_shows_wait_and_ai_warning():
    text = queue_cli.format_next_text([{"name": "W", "typical_wait": "5 days", "hidden_ai_instructions": "yes"}], 0)
    assert "stated wait: 5 days" in text
    assert "text addressed to AI" in text


def test_doctor_catches_errors_and_passes_example():
    bad = {"draft": True, "one_line": "x" * 120, "do_not_say": ["fastest"], "description_short": "The fastest notes app"}
    errors, _ = queue_cli.doctor(bad)
    text = " ".join(errors)
    assert "draft is true" in text
    assert "one_line is 120 characters" in text
    assert "do_not_say claim" in text
    example = queue_cli.load_intake(ROOT / "intake" / "intake.example.md")
    errors, _ = queue_cli.doctor(example)
    assert errors == []


def test_link_type_rules():
    assert queue_cli.link_type_from_rels(["noopener noreferrer"]) == "dofollow"
    assert queue_cli.link_type_from_rels(["nofollow"]) == "nofollow"
    assert queue_cli.link_type_from_rels(["ugc", ""]) == "mixed"


def test_verify_reads_rel_on_product_link(monkeypatch):
    monkeypatch.setattr(queue_cli, "today", lambda: "2026-12-20")
    queue = {
        "website": "https://northwind.example",
        "items": [
            {"name": "A", "status": "live", "live_url": "https://dir.test/p/1"},
            {"name": "B", "status": "live", "live_url": "https://dir.test/p/2"},
            {"name": "C", "status": "submitted"},
        ],
    }
    pages = {
        "https://dir.test/p/1": '<a href="https://www.northwind.example/?ref=dir" rel="nofollow noopener">Visit</a>',
        "https://dir.test/p/2": '<a href="https://other.test">Other</a>',
    }
    results = queue_cli.verify_live(queue, pages.__getitem__)
    assert queue["items"][0]["link_type"] == "nofollow"
    assert queue["items"][0]["link_checked_on"] == "2026-12-20"
    assert "no link to the product site" in results[1]["result"]
    assert len(results) == 2


def test_directory_csv_passes_lint():
    sys.path.insert(0, str(ROOT / "directories"))
    import lint_directories

    rows = queue_cli.load_directories(queue_cli.DEFAULT_DIRECTORIES)
    errors, _ = lint_directories.lint(rows)
    assert errors == []


def test_rank_puts_ai_cited_directories_first():
    rows = [
        {"name": "Low", "domain": "low.test", "free_path": "yes", "ai_cited_prompts": "0", "dr": "80"},
        {"name": "High", "domain": "high.test", "free_path": "yes", "ai_cited_prompts": "12", "dr": "10"},
        {"name": "Blank", "domain": "blank.test", "free_path": "yes", "ai_cited_prompts": "", "dr": "90"},
    ]
    assert [row["name"] for row in queue_cli.rank_rows(rows)] == ["High", "Low", "Blank"]


def test_apply_ai_citations_sets_zero_and_blank():
    sys.path.insert(0, str(ROOT / "directories"))
    import apply_ai_citations

    rows = [{"domain": "g2.com"}, {"domain": "app.10words.io"}, {"domain": "business.google.com"}]
    apply_ai_citations.apply(rows, [{"root": "g2.com", "citations": 5, "prompts": 2, "engines": 1}], "test", "2026-12-20")
    assert rows[0]["ai_cited_prompts"] == "2"
    assert rows[1]["ai_cited_prompts"] == "0"
    assert rows[2]["ai_cited_prompts"] == ""


def test_recheck_records_status_without_network():
    sys.path.insert(0, str(ROOT / "directories"))
    import recheck_urls

    rows = [{"domain": "a.test", "submit_url": "https://a.test/s"}, {"domain": "b.test", "submit_url": ""}]
    summary = recheck_urls.recheck(rows, checker=lambda url: "404", today="2026-12-21")
    assert rows[0]["url_status"] == "404" and rows[0]["url_checked_on"] == "2026-12-21"
    assert "url_status" not in rows[1]
    assert summary == {"404": 1}


def test_next_warns_on_gone_submit_page():
    text = queue_cli.format_next_text([{"name": "Gone", "url_status": "404", "url_checked_on": "2026-12-21"}], 0)
    assert "answered 404 on 2026-12-21" in text


def test_init_skips_gone_submit_pages():
    row = {"domain": "gone.test", "name": "Gone", "submit_url": "https://gone.test/s", "url_status": "dns", "url_checked_on": "2026-12-20"}
    reason = queue_cli.skip_reason_for_init(row, intake={}, paid_mode=False, skip_badges=True, category="", skip_domains=set())
    assert reason == "submit page was gone at the 2026-12-20 check"
