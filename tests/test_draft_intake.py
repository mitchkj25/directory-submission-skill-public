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
