"""CAPTCHA scan, queue order, and batches. No network."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "directories"))

import queue_cli  # noqa: E402
import recheck_urls  # noqa: E402

KEY = "6LdAbCdEfGhIjKlMnOpQrStUvWxYz0123456789a"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ('<div class="cf-turnstile" data-sitekey="x"></div>', "turnstile"),
        ('<script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>', "turnstile"),
        ('<script src="https://js.hcaptcha.com/1/api.js"></script>', "hcaptcha"),
        ('<div class="g-recaptcha" data-sitekey="x"></div>', "recaptcha"),
        ('<script src="https://www.google.com/recaptcha/api.js?render=explicit"></script>', "recaptcha"),
        (f'<script src="https://www.google.com/recaptcha/api.js?render={KEY}"></script>', "recaptcha-v3"),
        ("<p>We use a captcha to stop spam.</p>", "not-seen"),
    ],
)
def test_find_captcha(html, expected):
    assert recheck_urls.find_captcha(html) == expected


def test_scan_keeps_the_read_value_and_the_last_scan():
    rows = [
        {"submit_url": "https://a.test", "captcha": "none"},
        {"submit_url": "https://b.test", "captcha_scan": "turnstile"},
    ]
    answers = {"https://a.test": ("200", "recaptcha"), "https://b.test": "403"}
    recheck_urls.recheck(rows, checker=answers.get, today="2026-12-27")
    assert rows[0]["captcha"] == "none" and rows[0]["captcha_scan"] == "recaptcha"
    assert rows[1]["url_status"] == "403" and rows[1]["captcha_scan"] == "turnstile"


def test_a_read_value_wins_over_the_scan():
    assert not queue_cli.needs_captcha({"captcha": "none", "captcha_scan": "turnstile"})
    assert queue_cli.needs_captcha({"captcha": "", "captcha_scan": "turnstile"})
    assert not queue_cli.needs_captcha({"captcha": "", "captcha_scan": "recaptcha-v3"})
    assert not queue_cli.needs_captcha({"captcha": "", "captcha_scan": "not-seen"})


def test_known_captcha_ranks_after_the_others_and_unknown_keeps_its_rank():
    rows = [
        {"name": "Wall", "free_path": "yes", "ai_cited_prompts": "20", "captcha": "turnstile"},
        {"name": "Clear", "free_path": "yes", "ai_cited_prompts": "1", "captcha": "none"},
        {"name": "Unknown", "free_path": "yes", "ai_cited_prompts": "9"},
    ]
    assert [row["name"] for row in queue_cli.rank_rows(rows)] == ["Unknown", "Clear", "Wall"]


def test_next_does_not_mix_groups_and_keeps_deferred_last():
    items = [
        {"name": "Wall 1", "captcha": "turnstile"},
        {"name": "Clear"},
        {"name": "Later", "deferred": "yes"},
        {"name": "Wall 2", "captcha_scan": "hcaptcha"},
    ]
    queue = {"items": items}
    seen = []
    while batch := queue_cli.next_batch(queue, 15):
        seen.append([item["name"] for item in batch])
        assert batch == queue_cli.next_batch(queue, 15)
        text = queue_cli.format_next_text(batch, 0)
        assert ("CAPTCHA batch" in text) == batch[0]["name"].startswith("Wall")
        for item in batch:
            item["status"] = "submitted"
    assert seen == [["Clear"], ["Wall 1", "Wall 2"], ["Later"]]
