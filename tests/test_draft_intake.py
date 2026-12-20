import json
from pathlib import Path

import pytest
from draft_from_site import apply_model_suggestions, draft_intake, render_yaml
from runner import main

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "site"
HOME = "https://northwind.example/"


def _getter(url: str) -> str:
    name = "home.html"
    if url.rstrip("/").endswith("/about"):
        name = "about.html"
    elif url.rstrip("/").endswith("/pricing"):
        name = "pricing.html"
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_draft_uses_only_facts_from_the_fixture_pages():
    intake = draft_intake(HOME, _getter)
    assert intake["draft"] is True
    assert intake["product_name"] == "Northwind Notes"
    assert intake["website"] == HOME
    assert intake["one_line"].startswith("Shared notes for a small team")
    assert len(intake["one_line"]) <= 100
    assert len(intake["description_short"]) <= 160
    assert len(intake["description_long"]) <= 500
    assert "history" in intake["description_long"]
    assert intake["tags"] == ["notes", "team"]
    assert "invented-tag" not in intake["tags"]
    assert "$8 a month" in intake["pricing_summary"]
    assert intake["logo_url"] == "https://northwind.example/logo.png"
    assert intake["screenshot_urls"] == ["https://northwind.example/screen-home.png"]
    assert intake["social"]["x"] == "https://x.com/northwindnotes"
    assert "linkedin.com/company/northwind-notes" in intake["social"]["linkedin"]
    assert intake["contact_email"] == "hello@northwind.example"
    assert intake["maker_name"] == ""
    assert intake["category"] == ""
    text = render_yaml(intake)
    assert "draft: true" in text
    assert "# TODO maker name" in text
    assert "Invented" not in text


def test_draft_prefers_site_name_and_clips_one_line_on_a_sentence():
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Why Example Mention My Product? SEO on Autopilot</title>
  <meta name="description" content="See what Googlebot, Bingbot and 4 AI crawlers get from your site and what AI says about you. Then fix it with a 30-day plan, pull requests and Ask Why.">
  <meta property="og:title" content="Why Example Mention My Product?">
  <meta property="og:site_name" content="Why Example">
</head>
<body>
  <p>Why Example finds what stops assistants from naming a product, then writes the fixes.</p>
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://why.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://why.example", getter)
    assert intake["product_name"] == "Why Example"
    assert intake["one_line"] == "See what Googlebot, Bingbot and 4 AI crawlers get from your site and what AI says about you."
    assert not intake["one_line"].endswith("Then")
    assert len(intake["one_line"]) <= 100


def test_draft_keeps_a_short_complete_sentence_and_prefers_a_named_logo():
    html = """<!DOCTYPE html>
<html>
<head>
  <title>Example Tickets</title>
  <meta name="description" content="Same seats. Lower price. Example compares every major site so you always pay the cheapest price for the exact same seats.">
  <meta property="og:image" content="https://cdn.example/generated_image.png">
  <link rel="icon" href="https://cdn.example/generated_image.png">
</head>
<body>
  <div data-logo-src="https://cdn.example/brand-logo-transparent.png"></div>
  <img src="https://cdn.example/hero-desktop.png" alt="Product on a laptop">
</body>
</html>
"""

    def getter(url: str) -> str:
        if url.rstrip("/") == "https://tickets.example":
            return html
        raise FileNotFoundError(url)

    intake = draft_intake("https://tickets.example", getter)
    assert intake["one_line"] == "Same seats. Lower price."
    assert "cheapest" not in intake["one_line"]
    assert intake["logo_url"] == "https://cdn.example/brand-logo-transparent.png"
    assert "generated_image.png" not in intake["logo_url"]
    assert "https://cdn.example/generated_image.png" in intake["screenshot_urls"]


def test_a_model_fact_that_is_not_on_the_page_is_dropped():
    intake = draft_intake(HOME, _getter)

    def model(_corpus: str) -> dict:
        return {
            "product_name": "Invented App",
            "one_line": "Shared notes for a small team, with a page history.",
            "tags": ["notes", "not-on-the-page"],
        }

    merged = apply_model_suggestions(intake, model(""), "Shared notes for a small team, with a page history. notes team")
    assert merged["product_name"] == "Northwind Notes"
    assert merged["one_line"].startswith("Shared notes")
    assert merged["tags"] == ["notes"]
    assert merged["draft"] is True


def test_live_run_refuses_a_draft_intake(tmp_path: Path):
    intake = tmp_path / "intake.yml"
    intake.write_text(
        "draft: true\nproduct_name: Northwind Notes\nwebsite: https://northwind.example\n",
        encoding="utf-8",
    )
    out = tmp_path / "runs" / "northwind"
    with pytest.raises(SystemExit) as caught:
        main(["--intake", str(intake), "--batch", "1", "--out", str(out), "--live"])
    assert "draft" in str(caught.value).lower()
    assert not (out / "log.csv").exists()


def test_dry_run_still_lists_a_draft_intake(tmp_path: Path, capsys):
    intake = tmp_path / "intake.yml"
    intake.write_text("draft: true\nproduct_name: Northwind Notes\nwebsite: https://northwind.example\n", encoding="utf-8")
    out = tmp_path / "runs" / "northwind"
    code = main(["--intake", str(intake), "--batch", "1", "--out", str(out)])
    assert code == 0
    assert "Dry run" in capsys.readouterr().out
