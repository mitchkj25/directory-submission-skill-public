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
